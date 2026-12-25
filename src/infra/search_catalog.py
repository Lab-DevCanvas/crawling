"""모집 중인 공고의 목차 — 검색이 후보를 고르기 **전에** 조건을 적용하는 자리.

역할/범위: 원장에서 모집 중인 공고의 가벼운 필드만 읽어 메모리에 두고, 조건에 맞는 공고 번호와
낱말 순위를 답한다. 본문·근거는 담지 않는다 — 고른 뒤에 원장에서 다시 읽는다.

## 왜 먼저 거르는가

상위 몇십 건을 뽑은 뒤 조건으로 거르면, 원장의 대부분인 지난 공고가 그 자리를 채운다. 그러면
맞는 공고가 있어도 결과가 비고, 결과만 봐서는 "없다"와 구별되지 않는다. 조건을 먼저 적용하면
뽑은 자리가 모두 쓸 수 있는 공고다.

## 낡은 목차가 틀린 답이 되지 않는 이유

목차는 **후보를 고르는 데만** 쓴다. 고른 공고는 원장에서 다시 읽어 같은 조건을 또 검사하므로,
그사이 마감·비공개된 공고는 거기서 빠진다. 새 공고가 최대 `REFRESH_SECONDS`만큼 늦게 보이는
것이 남는 대가다.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from src.core.services.lexical_index import LexicalIndex
from src.core.services.search_policy import may_match
from src.core.types.ai_search import SearchIntent

logger = logging.getLogger("taco_infocroll.api")

#: 목차를 다시 만드는 간격. 수집은 하루 몇 번이라 이보다 자주 읽어도 달라지는 것이 거의 없다.
REFRESH_SECONDS = 600
#: 다시 만들기에 실패했을 때 기다리는 시간. 그동안은 앞서 만든 목차로 답한다.
RETRY_SECONDS = 60


@dataclass(frozen=True)
class _Snapshot:
    ids: tuple[str, ...]
    documents: tuple[dict, ...]
    lexical: LexicalIndex


def _searchable(document: dict) -> list[tuple[str, int]]:
    """색인할 글과 비중. 제목이 유형과 주제를 가장 정확하게 말한다."""
    organization = document.get("organization") or {}
    return [
        (str(document.get("title") or ""), 4),
        (str(organization.get("name") or ""), 1),
        (str(document.get("summary") or ""), 1),
        (str(document.get("eligibility_description") or ""), 1),
    ]


class OpenPostingCatalog:
    """프로세스에 하나만 둔다. 여러 요청 스레드가 함께 쓴다."""

    def __init__(
        self, load: Callable[[], list[dict]], *, clock: Callable[[], float] = time.monotonic
    ):
        self._load = load
        self._clock = clock
        self._snapshot: _Snapshot | None = None
        self._due = 0.0
        self._building = threading.Lock()

    def _build(self) -> _Snapshot:
        started = time.monotonic()
        documents = self._load()
        snapshot = _Snapshot(
            tuple(str(d["_id"]) for d in documents),
            tuple(documents),
            LexicalIndex(_searchable(d) for d in documents),
        )
        logger.info(
            "search_catalog count=%d elapsed_ms=%.0f",
            len(documents),
            (time.monotonic() - started) * 1000,
        )
        return snapshot

    def refresh(self) -> _Snapshot:
        """지금 다시 만든다. 처음이면 실패를 올리고, 앞선 목차가 있으면 그것을 지킨다."""
        with self._building:
            if self._snapshot is not None and self._clock() < self._due:
                return self._snapshot
            try:
                self._snapshot = self._build()
                self._due = self._clock() + REFRESH_SECONDS
            except Exception as error:
                if self._snapshot is None:
                    raise
                self._due = self._clock() + RETRY_SECONDS
                logger.warning("검색 목차 갱신 실패: %s", type(error).__name__)
            return self._snapshot

    def _current(self) -> _Snapshot:
        if self._snapshot is None:
            return self.refresh()
        if self._clock() >= self._due and not self._building.locked():
            # 요청이 다시 만드는 시간을 기다리지 않는다. 겹쳐 시작해도 잠금 안에서 한 번만 만든다.
            threading.Thread(target=self.refresh, name="search-catalog", daemon=True).start()
        return self._snapshot

    def allowed(self, intent: SearchIntent, today: date) -> list[str]:
        """조건에 맞을 수 있는 공고 번호."""
        now = self._current()
        return [
            key
            for key, document in zip(now.ids, now.documents, strict=True)
            if may_match(document, intent, today)
        ]

    def rank(
        self, query: str, intent: SearchIntent, today: date, limit: int
    ) -> list[tuple[str, dict]]:
        """조건에 맞는 공고를 낱말 점수순으로. 낱말이 없으면 마감 조건은 이른 순, 그 밖은 새 순이다."""
        now = self._current()
        if query.strip():
            scores = now.lexical.scores(query)
            order = sorted(scores, key=lambda number: (-scores[number], now.ids[number]))
        elif intent.filters.deadline_before or intent.sort == "deadline":
            order = sorted(
                range(len(now.ids)),
                key=lambda number: str(now.documents[number].get("period_end") or "9999"),
            )
        else:
            order = sorted(range(len(now.ids)), key=lambda number: now.ids[number], reverse=True)
        result: list[tuple[str, dict]] = []
        for number in order:
            if may_match(now.documents[number], intent, today):
                result.append((now.ids[number], now.documents[number]))
                if len(result) == limit:
                    break
        return result
