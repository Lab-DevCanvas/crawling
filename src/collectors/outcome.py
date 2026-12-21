"""
수집 한 회차의 결과 모델과, 항목별 상세 수집을 추적하는 도구.

역할/범위: **항목은 상세까지 다 받았을 때만 저장한다.** 받지 못한 항목은 이번 회차에서 제외되고,
그 항목의 기존 문서는 그대로 남는다 — 지난 회차의 상세를 이어 붙이지 않는다. 그 규칙을 수집기마다
따로 구현하면 어느 하나만 어긋나므로, 항목별 시도·실패 기록·한도 중단을 `DetailTracker` 한 곳에 둔다.

상세에는 두 종류가 있고, **어느 쪽인지는 수집기가 선언한다**(`detail_completes_item`):

- **항목을 완성하는 상세** — 목록에 없는 필수 값(기간·분야)이 상세에만 있다. 못 받으면 그 항목을
  뺀다(반쪽 항목은 저장하지 않는다). `enrich()`를 쓴다.
- **항목에 덧붙이는 상세** — 목록만으로도 항목이 성립하고, 상세는 값을 더한다. 못 받으면 항목은
  남고 덧붙일 값만 없다. `enrich_optional()`을 쓴다.

둘을 가르는 이유: 덧붙이는 상세까지 "못 받으면 제외"로 다루면, **값을 하나 더 얻으려는 시도가
실패했다는 이유로 이미 가진 항목을 버린다.** 사람인 채용은 목록(달력)에만 그 날짜의 공고가 실려
있어, 한 회차에서 뺀 공고는 다음 날 달력에 없다 — 더 얻으려다 본체를 잃는다.

**두 종류 모두 실패를 기록한다.** 덧붙이는 상세의 실패도 `failed`에 남고 회차 상태에 반영된다 —
조용히 비는 것과 못 받은 것은 다르고, 그 차이를 지우면 "원문링크가 원래 없는 공고"와 "받다가
실패한 공고"를 가를 수 없다.

**연달아 실패하면 멈춘다.** 상대 서버가 우리를 거절하기 시작했을 때 남은 수백 건을 계속 부르면 거절이
길어지고 회차 시간만 쓴다. 남은 항목은 한도 소진과 같이 이연으로 센다.

상태 기준은 **이번 회차의 대상**이다. 한도 때문에 시도하지 못한 항목은 대상이 아니라 "이연"으로 따로
센다 — 전체를 기준으로 삼으면 한도가 있는 소스는 매일 부분수집이 되어 그 신호가 뜻을 잃는다.

| 상태 | 조건 |
|---|---|
| `SUCCESS` | 대상을 전부 받았다(대상이 0건인 경우 포함) |
| `PARTIAL` | 대상 일부를 받지 못했다 |
| `FAILED` | 대상이 있는데 하나도 받지 못했다 |
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial

from src.collectors.http import describe_error, request_policy
from src.shared.errors.collection import FailureKind, ItemDetailError, QuotaExhaustedError

STATUS_SUCCESS = "SUCCESS"
STATUS_PARTIAL = "PARTIAL"
STATUS_FAILED = "FAILED"

#: 상세 응답의 모양이 기대와 다를 때 파서에서 나는 예외. 구조 변경이므로 항목 실패로 분류한다.
_PARSE_ERRORS = (ValueError, KeyError, TypeError, AttributeError, IndexError)


#: 일시 오류가 이만큼 이어지면 그 회차의 상세 수집을 멈춘다. 항목 몇 건이 깨진 것과 서버가 거절하는 것을
#: 가르는 수이고, 요청마다 이미 여러 번 시도한 뒤의 실패만 센다.
CONSECUTIVE_FAILURE_LIMIT = 10


@dataclass(frozen=True)
class FailedItem:
    """이번 회차에 저장되지 못한 항목 하나."""

    native_id: str
    kind: FailureKind
    reason: str


@dataclass(frozen=True)
class CollectorContext:
    """수집 전에 저장소에서 읽어 수집기에 건네는 값. 수집기는 저장소를 모른다."""

    #: 원본 ID → 마지막으로 완전히 수집한 시각.
    last_collected: Mapping[str, datetime]
    #: 오늘(KST) 이미 이 소스의 호출 한도를 다 썼는가.
    quota_exhausted_today: bool


@dataclass
class CollectionOutcome:
    """수집 한 회차의 결과."""

    items: list[dict] = field(default_factory=list)
    failed: list[FailedItem] = field(default_factory=list)
    deferred: int = 0
    targets: int = 0
    quota_exhausted: bool = False
    #: 원천의 구조가 기대와 달라졌다는 신호(선언하지 않은 필드 등). 수집 상태와는 별개다.
    notes: list[str] = field(default_factory=list)

    @property
    def status(self) -> str:
        if not self.failed:
            return STATUS_SUCCESS
        return STATUS_PARTIAL if len(self.failed) < self.targets else STATUS_FAILED


class DetailTracker:
    """항목별 상세 수집을 추적한다. 수집 시도(attempt)마다 새로 만든다."""

    def __init__(self, source: str):
        self._source = source
        self._requested = False
        self._failures_in_a_row = 0
        self.failed: list[FailedItem] = []
        self.deferred = 0
        self.targets = 0
        self.quota_exhausted = False
        self.notes: list[str] = []

    def note(self, message: str) -> None:
        """원천의 구조가 기대와 다르다는 사실을 기록한다. 같은 내용은 한 번만 남긴다."""
        if message not in self.notes:
            self.notes.append(message)

    def fetch(self, native_id: str, fetch_detail: Callable[[], dict]) -> dict | None:
        """상세 하나를 받는다. 받지 못했으면 이유를 기록하고 `None`을 돌려준다.

        `SourceConfigError`는 잡지 않는다. 다른 항목도 같은 이유로 실패하므로 소스를 끝내야 한다.
        """
        if self.quota_exhausted or self._failures_in_a_row >= CONSECUTIVE_FAILURE_LIMIT:
            self.deferred += 1
            return None
        # 첫 요청 앞에서는 기다리지 않는다. 간격은 상대 서버의 레이트리밋을 지키기 위한 값이다.
        if self._requested:
            time.sleep(request_policy(self._source).interval_seconds)
        self._requested = True
        try:
            detail = fetch_detail()
        except QuotaExhaustedError:
            self.stop_for_quota()
            self.deferred += 1
            return None
        except ItemDetailError as e:
            self.record_failure(native_id, e.kind, e.reason)
            self._count_refusal(e.kind)
            return None
        except _PARSE_ERRORS as e:
            self.record_failure(native_id, FailureKind.PERMANENT, describe_error(e))
            self._count_refusal(FailureKind.PERMANENT)
            return None
        self._failures_in_a_row = 0
        self.targets += 1
        return detail

    def enrich(
        self,
        items: list[dict],
        native_id_of: Callable[[dict], str],
        fetch_detail: Callable[[dict], dict],
    ) -> list[dict]:
        """각 항목에 상세를 합치고, **상세까지 받은 항목만** 돌려준다."""
        complete: list[dict] = []
        for item in items:
            detail = self.fetch(native_id_of(item), partial(fetch_detail, item))
            if detail is not None:
                complete.append({**item, **detail})
        return complete

    def enrich_optional(
        self,
        items: list[dict],
        native_id_of: Callable[[dict], str],
        fetch_detail: Callable[[dict], dict],
    ) -> list[dict]:
        """각 항목에 상세를 합치되, **못 받은 항목도 그대로 돌려준다.**

        덧붙이는 상세(모듈 머리글의 둘째 종류)를 받는 경로다. 실패는 `enrich()`와 똑같이
        기록되므로 회차 상태에 드러난다 — 다만 항목을 버리지 않는다.
        """
        kept: list[dict] = []
        for item in items:
            detail = self.fetch(native_id_of(item), partial(fetch_detail, item))
            kept.append({**item, **detail} if detail is not None else item)
        return kept

    def record_failure(self, native_id: str, kind: FailureKind, reason: str) -> None:
        """이번 회차의 대상이었으나 받지 못한 항목을 기록한다."""
        self.targets += 1
        self.failed.append(FailedItem(native_id, kind, reason))
        print(f"  [{self._source}] WARN: 상세 수집 실패({native_id}, {kind.value}): {reason}")

    def _count_refusal(self, kind: FailureKind) -> None:
        """이어진 일시 오류를 센다. 서버가 답은 한 오류(없는 글, 바뀐 구조)는 거절이 아니다."""
        self._failures_in_a_row = (
            self._failures_in_a_row + 1 if kind is FailureKind.TRANSIENT else 0
        )
        if self._failures_in_a_row == CONSECUTIVE_FAILURE_LIMIT:
            self.note(
                f"상세 {CONSECUTIVE_FAILURE_LIMIT}건이 연달아 실패해 멈췄다 — "
                "사이트가 요청을 거절하는 것일 수 있다. 남은 항목은 다음 회차로 미룬다"
            )

    def stop_for_quota(self) -> None:
        """한도를 다 썼다. 이후 항목은 호출하지 않고 이연으로 센다."""
        if not self.quota_exhausted:
            print(f"  [{self._source}] 호출 한도 소진 — 남은 항목은 다음 회차로 미룬다")
        self.quota_exhausted = True
