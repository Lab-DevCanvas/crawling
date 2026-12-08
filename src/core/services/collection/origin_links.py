"""뒤늦게 **원문 주소**를 채운다 — 이미 저장된 공고를 하나씩 다시 열어 보는 회차.

역할/범위: 대상 목록을 받아 항목마다 주소를 받아 쓰고, 그 회차의 결과를 돌려준다. 어디서
받는지(`client`)와 어디에 쓰는지(`RawRepository`)는 호출부가 건네므로 이 모듈은 네트워크도
저장소도 모른다.

왜 수집기가 아니라 별도 회차인가: 수집기는 **그 날짜의 공고**만 본다(사람인 달력은 날짜 키로
공고를 싣는다). 이미 지나간 날의 공고는 어느 회차에도 다시 나타나지 않으므로, 한 번은 저장된
문서를 기준으로 훑어야 한다. 그 일을 수집기 안에 두면 매일 도는 회차가 과거 전체를 다시 여는
모양이 된다.

**받지 못한 것과 원래 없는 것을 구별해 센다.** 둘을 합치면 다시 돌려야 할 대상이 몇 건인지 알
수 없다 — 원래 주소가 없는 공고는 몇 번 돌려도 영원히 비고, 그것을 실패로 세면 이 회차는 언제나
'실패 있음'으로 끝난다.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import partial

from src.collectors.outcome import DetailTracker


@dataclass
class BackfillOutcome:
    """한 번의 보충 회차 결과."""

    #: 주소를 찾아 쓴 건수.
    filled: int = 0
    #: 상세는 받았으나 그 공고에 주소가 없던 건수 — 다시 돌려도 결과가 같다.
    absent: int = 0
    #: 상세를 받지 못한 건수. 다음 회차의 대상이다.
    failed: list[str] = field(default_factory=list)
    #: 한도 때문에 시도하지 못한 건수.
    deferred: int = 0

    @property
    def attempted(self) -> int:
        return self.filled + self.absent + len(self.failed)


def backfill_origin_links(
    native_ids: Iterable[str],
    *,
    fetch_origin_url: Callable[[str], str | None],
    write: Callable[[str, str], bool],
    tracker: DetailTracker,
    limit: int | None = None,
) -> BackfillOutcome:
    """대상마다 주소를 받아 쓴다.

    `tracker`가 요청 간격·실패 분류·한도 중단을 소유한다 — 수집기가 쓰는 것과 같은 것을 쓴다.
    같은 규칙을 여기서 다시 구현하면 한쪽만 고쳐지는 자리가 생긴다.

    `write`가 거짓을 돌려주면(그 사이 문서가 사라졌거나 이미 같은 값이면) 쓴 것으로 세지 않는다.
    """
    outcome = BackfillOutcome()
    for index, native_id in enumerate(native_ids):
        if limit is not None and index >= limit:
            break
        if tracker.quota_exhausted:
            outcome.deferred += 1
            continue
        found = tracker.fetch(native_id, partial(_one, fetch_origin_url, native_id))
        if found is None:
            if tracker.quota_exhausted:
                outcome.deferred += 1
            else:
                outcome.failed.append(native_id)
            continue
        url = found["url"]
        if url is None:
            outcome.absent += 1
        elif write(native_id, url):
            outcome.filled += 1
    return outcome


def _one(fetch_origin_url: Callable[[str], str | None], native_id: str) -> dict[str, str | None]:
    """한 건의 주소를 받는다 — `tracker.fetch()`가 인자 없는 호출을 기대하므로 묶어 둔다."""
    return {"url": fetch_origin_url(native_id)}
