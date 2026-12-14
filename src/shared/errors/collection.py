"""
수집 도중의 실패를 **어떻게 다룰지**로 나눈 예외들.

역할/범위: 수집기는 실패를 삼키지 않고 아래 중 하나로 던진다. 다음에 무엇을 할지는 예외의 종류가
정한다 — 항목 하나만 제외(`ItemDetailError`), 이 소스의 남은 항목을 다음으로 미룸
(`QuotaExhaustedError`), 이 소스를 즉시 종료(`SourceConfigError`).

이 예외들은 HTTP 응답으로 바뀌지 않지만 `AppError` 계층 안에 있다. 계층이 주는 것이 상태코드
하나가 아니기 때문이다 — 기계가 읽을 `code`도 거기서 온다. 자동 수정 루프는 터진 오류를 그
`code`로 가리므로, 코드가 없는 예외는 서로 다른 고장이 한 덩어리가 된다. 수집 실패는 루프가
가장 자주 보는 고장이라 그 구분이 특히 중요하다. `http_status`는 배치 안에서 아무도 읽지 않는
값으로 남는다 — 들고 있는 것이 해가 되지는 않는다.
"""

from enum import StrEnum

from src.shared.errors.base import AppError, ServiceUnavailableError


class FailureKind(StrEnum):
    """항목 하나가 저장되지 못한 이유의 종류."""

    #: 네트워크·타임아웃·5xx. 공통 재시도를 다 쓰고도 실패했다. 다음 회차에 나을 수 있다.
    TRANSIENT = "transient"
    #: 구조 변경으로 인한 파싱 실패, 없어진 항목(404/410). 다시 시도해도 같다.
    PERMANENT = "permanent"


class ItemDetailError(AppError):
    """항목 하나의 상세를 얻지 못했다. 그 항목만 이번 회차에서 제외한다."""

    code = "COLLECTION_ITEM_DETAIL"

    def __init__(self, kind: FailureKind, reason: str):
        self.kind = kind
        self.reason = reason
        # 종류를 `details`에도 넣는다 — 분류하는 쪽이 이 클래스를 import하지 않고도
        # 일시적 실패와 영구 실패를 가릴 수 있어야 한다.
        super().__init__(reason, details={"kind": str(kind)})


class QuotaExhaustedError(ServiceUnavailableError):
    """원천의 호출 한도를 다 썼다. 남은 항목은 실패가 아니라 다음 회차로 미룬다."""

    code = "COLLECTION_QUOTA_EXHAUSTED"


class SourceConfigError(AppError):
    """인증·권한 등 설정 문제다(401/403 등). 다시 시도해도 같으므로 소스를 즉시 종료한다."""

    code = "COLLECTION_SOURCE_CONFIG"
