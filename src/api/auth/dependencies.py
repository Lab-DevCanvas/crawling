"""
"이 요청은 누구인가"와 "그 일을 해도 되는가"를 판정하는 FastAPI 의존성.

역할/범위: 토큰을 검증하고 세션이 살아 있는지 확인해 호출자를 확정하고, 역할을 요구하는
엔드포인트에서 그 역할을 확인한다. 토큰이 **어디서 오는지**는 `transport.py`가, 서명 방식과
저장소는 구현이, 세션 수명과 역할 판정 규칙은 도메인이 갖는다.

## 두 의존성을 나눈 이유

| 의존성 | 언제 막는가 | 기능 스위치 |
|---|---|---|
| `require_caller` | 토큰이 없거나 세션이 끊겼으면 항상 | **무관하다** |
| `require_operator` | 역할이 운영자가 아니면 | 스위치가 켜졌을 때만 |

`require_caller`가 스위치를 보지 않는 이유: 그것이 붙는 엔드포인트는 "누구의 프로필인가"가
없으면 **애초에 동작할 수 없다.** 한 스위치로 묶으면 끈 상태에서 프로필이 익명으로 저장되거나,
아무 계정의 프로필이나 읽히게 된다 — 스위치를 끄는 목적은 기존 호출을 깨지 않는 것이고, 새
엔드포인트에는 깨질 기존 호출이 없다.

## 세션을 매 요청 확인하는 이유

토큰 서명만 보면 로그아웃해도 그 토큰이 만료까지 통한다. 토큰 안의 세션 식별자로 저장소를 한 번
보면 로그아웃과 다른 기기 로그인이 **즉시** 효력을 갖는다(`docs/accounts-and-auth.md`).

## 보호를 켰는데 확인할 수 없으면 통과시키지 않는다

역할은 계정 저장소에 산다. 그 저장소 설정이 없는 채로 스위치를 켜면 역할을 확인할 방법이
없는데, 그때 통과시키면 **보호를 켰다고 생각하는 동안 아무 보호도 없는** 상태가 된다. 그래서
거부한다(503) — 켠 사람이 바로 알아채는 쪽이 낫다.
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, Request

from src.api.auth.transport import extract_access_token
from src.api.deps import get_account_repository, get_session_store, get_token_codec
from src.core.ports.account_repository import AccountRepositoryPort
from src.core.ports.session_store import SessionStorePort
from src.core.ports.token_codec import TokenCodecPort, TokenKind
from src.core.types.account.enums import Role
from src.shared.config import get_settings
from src.shared.errors.account import AuthSetupMissingError, OperatorRequiredError
from src.shared.errors.base import UnauthenticatedError


@dataclass(frozen=True)
class AuthenticatedCaller:
    """확인된 호출자.

    역할을 담지 않는다 — 역할이 필요한 자리에서만 저장소를 보면, 권한을 뺏은 효과가 다음 요청에
    바로 나타난다. 여기에 담아 두면 그 값이 어디까지 퍼졌는지 알 수 없다.
    """

    account_id: str
    session_id: str


async def require_caller(
    request: Request,
    tokens: TokenCodecPort = Depends(get_token_codec),
    sessions: SessionStorePort = Depends(get_session_store),
) -> AuthenticatedCaller:
    """토큰과 세션을 확인해 호출자를 확정한다. 스위치와 무관하게 항상 요구한다."""
    token = extract_access_token(request)
    # 검증 실패를 여기서 잡아 바꾸지 않는다 — Port의 예외가 이미 401을 들고 있고 중앙 핸들러가
    # 변환한다(`src/core/ports/token_codec.py`). 여기서 한 번 더 바꾸면 같은 일을 두 곳에서
    # 하게 되어, 어느 쪽이 실제로 막고 있는지 한쪽을 지워 봐도 알 수 없다.
    claims = tokens.verify(token)
    if claims.kind is not TokenKind.ACCESS:
        # Refresh 토큰을 헤더에 실어도 통하면, 그 긴 수명 동안 모든 보호 경로가 열린다.
        raise UnauthenticatedError("인증이 필요합니다.")

    if not await sessions.is_active(claims.account_id, claims.session_id):
        raise UnauthenticatedError("인증이 필요합니다.")
    return AuthenticatedCaller(account_id=claims.account_id, session_id=claims.session_id)


async def require_operator(
    request: Request,
    sessions: SessionStorePort = Depends(get_session_store),
    accounts: AccountRepositoryPort | None = Depends(get_account_repository, scope="function"),
) -> AuthenticatedCaller | None:
    """운영자 역할을 요구한다 — **기능 스위치가 켜졌을 때만.**

    꺼져 있으면 아무것도 확인하지 않고 통과시킨다(지금의 의도된 상태). 그 사실은 기능 준비 상태
    보고에 드러난다.

    토큰 코덱을 `Depends`로 받지 않고 **스위치를 본 뒤에 만든다.** FastAPI가 하위 의존성을 먼저
    해석하기 때문에, 받아 두면 서명 비밀값이 없는 환경에서 그 provider가 먼저 503을 던진다 —
    스위치가 꺼져 있어 아무 검사도 하지 않을 요청까지 그렇게 거부된다. 스위치를 끈 목적이
    **깨질 기존 호출을 지키는 것**이므로 그것이 깨지면 스위치가 뜻을 잃는다(비밀값이 비어 있는
    배포와 CI에서 실제로 운영자용 엔드포인트 17개가 전부 503이 됐다).
    """
    if not get_settings().auth_enforcement_enabled:
        return None

    caller = await require_caller(request, get_token_codec(), sessions)
    return await require_statistics_operator(caller, accounts)


async def require_statistics_operator(
    caller: AuthenticatedCaller = Depends(require_caller),
    accounts: AccountRepositoryPort | None = Depends(get_account_repository, scope="function"),
) -> AuthenticatedCaller:
    """추천 집계는 기존 운영 경로의 호환 스위치와 관계없이 역할을 확인한다."""
    if accounts is None:
        raise AuthSetupMissingError(
            "운영자 보호가 켜져 있으나 계정 저장소가 설정되지 않아 역할을 확인할 수 없습니다. "
            "DATABASE_URL 설정을 넣어주세요."
        )

    account = await accounts.find_by_id(caller.account_id)
    if account is None or account.role is not Role.OPERATOR:
        # 계정이 사라진 경우도 403이다 — 세션은 살아 있으니 "다시 로그인하면 된다"가 아니다.
        raise OperatorRequiredError("이 작업은 운영자만 할 수 있습니다.")
    return caller
