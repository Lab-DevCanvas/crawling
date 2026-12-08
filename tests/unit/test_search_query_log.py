"""실사용 검색 질문 기록의 계약.

이 기록의 쓸모는 "사람이 쓴 평가 질문이 실사용과 얼마나 닮았나"를 대조하는 것이다. 그래서
남기는 것이 **질문 본문과 결과뿐**이어야 하고(쓸모 없는 개인 정보를 들고 있으면 지켜야 할
것만 늘어난다), 기록이 실패해도 검색이 실패해서는 안 된다. 근거는
docs/evaluation-platform.md 7절.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import mongomock

from src.infra.repositories.search_query_log_repository import (
    MAX_MESSAGE_LENGTH,
    SearchQueryLogRepository,
)


def _repository() -> SearchQueryLogRepository:
    return SearchQueryLogRepository(mongomock.MongoClient()["test_queries"])


def test_a_question_is_recorded_with_its_outcome():
    repository = _repository()

    repository.record(message="청년 주택 지원 정책 있어?", result_count=4, status="OK")

    recorded = repository.recent(limit=10)
    assert len(recorded) == 1
    assert recorded[0]["message"] == "청년 주택 지원 정책 있어?"
    assert recorded[0]["result_count"] == 4
    assert recorded[0]["status"] == "OK"


def test_nothing_but_the_question_and_its_outcome_is_kept():
    """프로필·필터·이력에는 사용자가 자기에 대해 적은 것이 들어 있다 — 쓸모가 없으면 두지 않는다."""
    repository = _repository()

    repository.record(message="질문", result_count=0, status="EMPTY")

    kept = set(repository.recent(limit=1)[0])
    assert kept == {"message", "result_count", "status", "asked_at"}


def test_an_empty_question_is_not_recorded():
    """대조에 쓸 것이 없는 기록은 남기지 않는다."""
    repository = _repository()

    repository.record(message="   ", result_count=0, status="EMPTY")

    assert repository.recent(limit=10) == []


def test_a_pasted_document_is_trimmed():
    """질문이 아니라 본문 전체를 붙여 넣은 요청이 들어오면 기록이 커진다."""
    repository = _repository()

    repository.record(message="가" * (MAX_MESSAGE_LENGTH + 50), result_count=1, status="OK")

    assert len(repository.recent(limit=1)[0]["message"]) == MAX_MESSAGE_LENGTH


def test_the_most_recent_question_comes_first():
    """대조는 '요즘 무엇을 묻는가'라서 최근 순이어야 한다."""
    repository = _repository()

    # 같은 순간에 들어온 두 기록은 시각이 같아 순서가 정해지지 않는다 — 시계를 주입해 고정한다.
    # **지금에서 거슬러** 잡는다. 날짜를 적어 두면 그 날이 보관 기간(TTL, 기본 30일)보다 오래
    # 지나는 날 저장소가 두 기록을 지우고, 이 시험이 코드가 바뀌지 않았는데도 그날 깨진다
    # — 실제로 적어 둔 날로부터 30일 뒤에 깨졌다.
    early = datetime.now(UTC) - timedelta(minutes=2)
    repository.record(message="첫째", result_count=1, status="OK", asked_at=early)
    repository.record(
        message="둘째", result_count=1, status="OK", asked_at=early + timedelta(minutes=1)
    )

    assert [row["message"] for row in repository.recent(limit=2)] == ["둘째", "첫째"]


class _Exploding:
    """기록이 터지는 저장소. 검색이 그것에 걸려 실패하는지 본다."""

    def __init__(self) -> None:
        self.calls = 0

    def record(self, **_: object) -> None:
        self.calls += 1
        raise RuntimeError("저장소가 흔들린다")


class _Collecting:
    def __init__(self) -> None:
        self.entries: list[dict] = []

    def record(self, **fields: object) -> None:
        self.entries.append(fields)


def _service(query_log: object | None):
    """실제 검색 서비스를, 기록 외의 모든 외부 동작을 막은 채 만든다."""
    from src.api.services.ai_search_service import AISearchService, SearchAdmission

    service = AISearchService.__new__(AISearchService)
    service.admission = SearchAdmission(per_minute=10, per_day=10, concurrency=2)
    service.enabled = True
    service.timeout = 5
    service.query_log = query_log
    return service


@dataclass
class _Result:
    """`_remember()`가 실제로 읽는 것만 가진 결과.

    진짜 `SearchResult`를 억지로 만들지 않는 이유: 이 시험이 고정하는 것은 **기록에 무엇이
    넘어가는가**이고, 그러려면 결과의 나머지 열은 아무 값이어도 된다. 억지로 만들면 그 모양이
    바뀔 때 뜻이 같은 시험이 깨진다.
    """

    status: str = "OK"
    results: list[object] = field(default_factory=lambda: [object(), object()])


def test_a_failing_log_does_not_break_the_search():
    """기록은 나중에 대조하려고 두는 것이고 검색의 전제가 아니다.

    여기서 예외를 올리면 저장소가 흔들릴 때 **사용자의 검색이 실패한다** — 쓸모와 대가가 맞지
    않는다.
    """
    from src.core.types.ai_search import SearchCommand

    exploding = _Exploding()
    service = _service(exploding)

    # 터져도 돌아온다.
    service._remember(SearchCommand(message="질문"), _Result())

    assert exploding.calls == 1


def test_what_the_search_hands_to_the_log():
    """본문·결과 개수·상태만 넘긴다 — 프로필과 필터는 넘기지 않는다."""
    from src.core.types.ai_search import SearchCommand

    collecting = _Collecting()
    service = _service(collecting)

    service._remember(SearchCommand(message="청년 정책"), _Result(status="EMPTY", results=[]))

    assert collecting.entries == [{"message": "청년 정책", "result_count": 0, "status": "EMPTY"}]


def test_without_a_log_the_search_records_nothing():
    """기록할 자리가 없는 환경(시험·배치)에서 검색이 깨지지 않는다."""
    from src.core.types.ai_search import SearchCommand

    _service(None)._remember(SearchCommand(message="질문"), _Result())
