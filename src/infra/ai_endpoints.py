"""AI 공급자에게 요청을 보내는 **공통 전송**.

역할/범위: 공급자 주소를 어떤 모양으로 조립하고, 요청을 어떻게 띄우며, 실패를 어떤 예외로
바꾸는가. 무엇을 보내는지(프롬프트·스키마·바디)와 **인증 헤더를 무엇으로 채우는지**는 호출부가
갖는다 — 공급자마다 인증 방식이 달라(한쪽은 API 키, 한쪽은 토큰) 여기서 하나로 정할 수 없다.
주소의 기본값도 갖지 않는다(아래 참고).

## 왜 모으는가

엔드포인트가 호출하는 자리마다 문자열로 박혀 있었다. 그러면 공급자를 바꾸거나 프록시를 끼울 때
고칠 자리를 **찾아다녀야 하고**, 하나를 빠뜨리면 그 경로만 옛 주소로 나간다. 모아 두면 고칠
자리가 하나이고, 주소가 설정에서 오므로 코드를 고치지 않고도 바꿀 수 있다.

## 왜 Port가 아닌가

이 모듈은 도메인이 쓰는 계약이 아니라 **구현끼리 공유하는 도구**다. 도메인은 `src/core/ports/`의
능력·역할 Port만 알고, 그 구현들이 요청을 실제로 띄울 때 이것을 쓴다. Port로 올리면 도메인이
"HTTP로 보낸다"는 사실을 알게 되어 분리의 뜻이 사라진다.

## 주소를 여기 두지 않는다

주소는 **반드시 인자로 받는다**. 기본값을 두면 호출부가 그것을 쓰는지 아닌지 보이지 않고, 설정을
갈아도 기본값을 쓰는 경로가 남아 조용히 옛 주소로 나간다. 기본값의 자리는 설정이다
(`src/shared/config/settings.py`) — 그러면 주소를 아는 곳이 한 군데이고, 설정 계층이 구현 계층을
모르는 방향도 지켜진다.
"""

from __future__ import annotations

import ssl
from functools import lru_cache
from typing import Any

import httpx

from src.shared.errors.ai_search import AIProviderError
from src.shared.observability import trail

#: 모델 이름에 허용하는 문자. 설정에서 온 값이 주소 경로로 들어가므로, 경로를 벗어나게 만드는
#: 문자가 섞이면 엉뚱한 엔드포인트로 요청이 나간다 — 보내기 전에 거절한다.
_MODEL_ALLOWED = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._")


def generative_url(base_url: str, model: str, operation: str) -> str:
    """생성·임베딩 요청 주소. 모델 이름이 경로에 들어가므로 먼저 검사한다."""
    if not model or any(character not in _MODEL_ALLOWED for character in model):
        raise AIProviderError("모델 설정이 올바르지 않습니다.")
    return f"{base_url}/models/{model}:{operation}"


def ranking_url(base_url: str, project: str) -> str:
    """재정렬 요청 주소. 프로젝트 식별자가 경로에 들어간다."""
    return (
        f"{base_url}/projects/{project}/locations/global/rankingConfigs/default_ranking_config:rank"
    )


@lru_cache(maxsize=1)
def _tls() -> ssl.SSLContext:
    """모든 호출이 함께 쓰는 TLS 설정.

    클라이언트를 만들 때마다 인증서 묶음을 다시 읽으면 그동안 이벤트 루프가 멈춰, 같은 프로세스의
    다른 요청까지 기다린다.
    """
    return httpx.create_ssl_context()


async def post_json(
    url: str,
    payload: dict[str, Any],
    *,
    headers: dict[str, str],
    timeout: float,
    transport: httpx.AsyncBaseTransport | None = None,
    provider: str,
) -> dict[str, Any]:
    """요청을 보내고 JSON 객체를 돌려준다. 실패는 모두 공급자 예외로 바꾼다.

    공급자가 돌려준 메시지를 예외에 담지 않는다 — 그 본문에 키나 내부 식별자가 섞여 나올 수
    있고, 그것이 로그를 타고 퍼진다. 상태코드만 전한다.
    """
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=transport, verify=_tls()) as client:
            with trail.timed("http", f"POST {provider}"):
                response = await client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            result = response.json()
            if not isinstance(result, dict):
                raise ValueError("object required")
            return result
    except httpx.HTTPStatusError as error:
        raise AIProviderError(
            f"{provider} HTTP {error.response.status_code} 요청에 실패했습니다.",
            status_code=error.response.status_code,
        ) from None
    except httpx.TimeoutException:
        raise AIProviderError(f"{provider} 응답 대기 시간이 초과되었습니다.") from None
    except (httpx.HTTPError, ValueError):
        raise AIProviderError(f"{provider} 요청에 실패했습니다.") from None
