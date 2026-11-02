"""
수집 도중의 실패를 **어떻게 다룰지**로 나눈 예외들.

역할/범위: 수집기는 실패를 삼키지 않고 아래 중 하나로 던진다. 다음에 무엇을 할지는 예외의 종류가
정한다 — 항목 하나만 제외(`ItemDetailError`), 이 소스의 남은 항목을 다음으로 미룸
(`QuotaExhaustedError`), 이 소스를 즉시 종료(`SourceConfigError`).

HTTP 응답으로 바뀌지 않는 배치 내부 신호라 `AppError` 계층에 넣지 않는다.
"""

from enum import StrEnum


class FailureKind(StrEnum):
    """항목 하나가 저장되지 못한 이유의 종류."""

    #: 네트워크·타임아웃·5xx. 공통 재시도를 다 쓰고도 실패했다. 다음 회차에 나을 수 있다.
    TRANSIENT = "transient"
    #: 구조 변경으로 인한 파싱 실패, 없어진 항목(404/410). 다시 시도해도 같다.
    PERMANENT = "permanent"


class ItemDetailError(Exception):
    """항목 하나의 상세를 얻지 못했다. 그 항목만 이번 회차에서 제외한다."""

    def __init__(self, kind: FailureKind, reason: str):
        self.kind = kind
        self.reason = reason
        super().__init__(reason)


class QuotaExhaustedError(Exception):
    """원천의 호출 한도를 다 썼다. 남은 항목은 실패가 아니라 다음 회차로 미룬다."""


class SourceConfigError(Exception):
    """인증·권한 등 설정 문제다(401/403 등). 다시 시도해도 같으므로 소스를 즉시 종료한다."""
