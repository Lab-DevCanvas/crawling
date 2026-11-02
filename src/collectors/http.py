"""
collector 계층의 공통 HTTP 지점 — 브라우저 헤더와 요청 정책(타임아웃·재시도·요청 간격)의 단일 출처.

역할/범위: 수집기 13종이 각자 `HEADERS = {...}`를 복사해 두고 `httpx.get(..., timeout=15)`처럼
타임아웃을 인라인 리터럴로 박아 두면, 운영에서 "전체 타임아웃을 늘려라" 같은 조정을 코드 수정 없이는
할 수 없다. 이 모듈이 그 두 가지를 모두 여기로 모은다:

1. **헤더**: `DEFAULT_HEADERS`(정적 HTML 사이트용), `CALENDAR_HTML_HEADERS`(채용 달력 HTML용),
   `CALENDAR_JSON_HEADERS`(채용 달력 JSON용). 사이트가 User-Agent에 따라 다른 응답을 주므로 UA
   문자열 자체는 두 종류를 유지하되, 정의는 이 파일 하나에만 둔다. 사이트별로 헤더를 더 얹어야
   하면 `{**DEFAULT_HEADERS, "X-Requested-With": ...}`처럼 조합한다.
2. **요청 정책**: `request_policy(source)`가 `Settings`에서 소스별 정책을 만들어 준다. 기본값은
   `Settings.collector_http_timeout_seconds` 등 공통 필드이고, 소스별로 값이 다른 경우
   (예: 온통청년은 응답이 느려 타임아웃 30초, 페이지 간 0.5초)만
   `Settings.collector_source_overrides`가 그 소스의 예외를 덮어쓴다 — 서로 다른 값을 하나로 뭉개지
   않으면서 "어느 소스가 왜 다른가"를 한 곳에서 읽을 수 있게 하기 위함이다.

`get()`/`post()`는 `httpx`를 얇게 감싸 타임아웃만 정책에서 채워 넣는다. 예외를 잡거나 재시도하지
않는다 — 실패를 어떻게 다룰지(무시하고 빈 값, 재시도, 그대로 전파)는 소스마다 다르므로 호출부의
몫이다(`docs/error-handling-and-logging.md` §1 원칙).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx

from src.shared.config import get_settings
from src.shared.errors.collection import (
    FailureKind,
    ItemDetailError,
    QuotaExhaustedError,
    SourceConfigError,
)
from src.shared.secret_scrub import scrub

# 정적 HTML/JSON을 그대로 내려주는 사이트용 최소 헤더. UA를 아예 보내지 않으면 차단하는 곳이 있어
# 데스크톱 브라우저 UA 하나만 붙인다.
BROWSER_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"

# 채용 달력(잡코리아·사람인)은 위의 축약 UA로는 응답이 달라져, 실제 브라우저와 같은 전체 UA를 쓴다.
CHROME_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Safari/537.36"
)

ACCEPT_LANGUAGE_KO = "ko-KR,ko;q=0.9"

DEFAULT_HEADERS: dict[str, str] = {"User-Agent": BROWSER_USER_AGENT}

CALENDAR_HTML_HEADERS: dict[str, str] = {
    "User-Agent": CHROME_USER_AGENT,
    "Accept-Language": ACCEPT_LANGUAGE_KO,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

CALENDAR_JSON_HEADERS: dict[str, str] = {
    "User-Agent": CHROME_USER_AGENT,
    "Accept-Language": ACCEPT_LANGUAGE_KO,
    "Accept": "application/json, text/plain, */*",
}


@dataclass(frozen=True)
class RequestPolicy:
    """소스 하나의 HTTP 요청 정책 — `request_policy()`가 `Settings`에서 조립한다."""

    timeout_seconds: float
    retry_count: int  # 요청 1건 단위 재시도 횟수(수집 전체 재시도는 BaseCollector.run()의 몫)
    retry_delay_seconds: float
    interval_seconds: float  # 연속 요청 사이 대기(레이트리밋 회피)


def request_policy(source: str) -> RequestPolicy:
    """`source`에 적용할 요청 정책을 반환한다. 소스별 예외는 `Settings.collector_source_overrides`."""
    settings = get_settings()
    override = settings.collector_source_overrides.get(source, {})

    def value(key: str, default: float) -> float:
        return float(override.get(key, default))

    return RequestPolicy(
        timeout_seconds=value("http_timeout_seconds", settings.collector_http_timeout_seconds),
        retry_count=int(value("request_retry_count", settings.collector_request_retry_count)),
        retry_delay_seconds=value(
            "request_retry_delay_seconds", settings.collector_request_retry_delay_seconds
        ),
        interval_seconds=value(
            "request_interval_seconds", settings.collector_request_interval_seconds
        ),
    )


def get(url: str, *, source: str, **kwargs: Any) -> httpx.Response:
    """`source`의 타임아웃 정책을 적용해 GET 요청을 보낸다. 나머지 인자는 httpx에 그대로 전달된다."""
    kwargs.setdefault("timeout", request_policy(source).timeout_seconds)
    return httpx.get(url, **kwargs)


def post(url: str, *, source: str, **kwargs: Any) -> httpx.Response:
    """`source`의 타임아웃 정책을 적용해 POST 요청을 보낸다. 나머지 인자는 httpx에 그대로 전달된다."""
    kwargs.setdefault("timeout", request_policy(source).timeout_seconds)
    return httpx.post(url, **kwargs)


def describe_error(error: BaseException) -> str:
    """예외를 출력·저장해도 되는 글로 바꾼다.

    HTTP 예외의 기본 문구에는 **쿼리가 포함된 URL 전체**가 들어 있고, 키를 쿼리로 보내는 API에서는 그
    안에 키가 있다. 그래서 상태 코드와 경로만 남기고, 나머지 예외도 비밀값을 지운 뒤 돌려준다.
    """
    if isinstance(error, httpx.HTTPStatusError):
        url = error.request.url
        return f"HTTP {error.response.status_code} ({url.host}{url.path})"
    return scrub(f"{type(error).__name__}: {error}")


def _retry_after_seconds(response: httpx.Response) -> float | None:
    """`Retry-After`의 초 값. 없거나 날짜 형식이면 `None`."""
    try:
        return max(float(response.headers["retry-after"]), 0.0)
    except (KeyError, ValueError):
        return None


def quota_spent(response: httpx.Response) -> bool:
    """이 응답으로 한도를 다 썼는가. 헤더가 없는 원천에서는 항상 거짓이다."""
    return response.headers.get("x-ratelimit-remaining", "").strip() == "0"


def get_detail(url: str, *, source: str, **kwargs: Any) -> httpx.Response:
    """항목 하나의 상세를 받는다 — 상세 요청의 재시도와 분류는 전부 여기 있다.

    | 응답 | 처리 |
    |---|---|
    | 2xx | 응답을 돌려준다 |
    | 네트워크 오류·타임아웃·5xx | 지수 백오프로 재시도, 다 쓰면 `ItemDetailError(TRANSIENT)` |
    | 429 + `Retry-After`(상한 이내) | 그만큼 기다렸다 재시도 |
    | 429 그 외 | `QuotaExhaustedError` — 일일 한도는 기다려도 풀리지 않는다 |
    | 404·410 | `ItemDetailError(PERMANENT)` — 없어진 항목이다 |
    | 그 밖의 4xx | `SourceConfigError` — 인증·권한 문제라 다른 항목도 같다 |
    """
    settings = get_settings()
    attempts = settings.collector_detail_max_attempts
    last: ItemDetailError | None = None
    for attempt in range(1, attempts + 1):
        wait = settings.collector_detail_backoff_seconds * 2 ** (attempt - 1)
        try:
            response = get(url, source=source, **kwargs)
        except httpx.TransportError as e:
            last = ItemDetailError(FailureKind.TRANSIENT, describe_error(e))
        else:
            status = response.status_code
            if status < 300:
                return response
            error = httpx.HTTPStatusError("", request=response.request, response=response)
            if status == 429:
                retry_after = _retry_after_seconds(response)
                if retry_after is None or retry_after > settings.collector_retry_after_max_seconds:
                    raise QuotaExhaustedError(describe_error(error))
                wait = retry_after
                last = ItemDetailError(FailureKind.TRANSIENT, describe_error(error))
            elif status >= 500:
                last = ItemDetailError(FailureKind.TRANSIENT, describe_error(error))
            elif status in (404, 410) or status < 400:
                raise ItemDetailError(FailureKind.PERMANENT, describe_error(error))
            else:
                raise SourceConfigError(describe_error(error))
        if attempt < attempts:
            time.sleep(wait)
    assert last is not None  # 시도 횟수 하한이 1이라 루프가 최소 1회는 돌아 항상 채워진다
    raise last
