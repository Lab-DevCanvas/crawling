"""목차에서 먼저 거르고 고르기 — 조건 적용 시점, 갱신, 실패했을 때의 동작."""

import asyncio
import threading
from datetime import date, timedelta

import pytest

from src.core.services.activity_period import today_kst
from src.core.types.ai_search import SearchFilters, SearchIntent
from src.infra.ai_retrieval import ActivityRetriever, CatalogRetriever
from src.infra.raw_document_reader import MongoRawDocumentReader
from src.infra.repositories.activity_repository import ActivityRepository
from src.infra.repositories.search_index_repository import SearchIndexRepository
from src.infra.search_catalog import REFRESH_SECONDS, RETRY_SECONDS, OpenPostingCatalog
from src.shared.errors.ai_search import AISearchUnavailableError

TODAY = date(2026, 12, 25)


def _posting(key: str, title: str, **fields) -> dict:
    return {"_id": key, "title": title, "category": "contest", "period_status": "ongoing", **fields}


def _catalog(*documents: dict, **kwargs) -> OpenPostingCatalog:
    return OpenPostingCatalog(lambda: list(documents), **kwargs)


def _ranked(catalog, query, intent=None, limit=10):
    return [key for key, _ in catalog.rank(query, intent or SearchIntent(query), TODAY, limit)]


def test_conditions_apply_before_the_limit():
    """상위 한 건만 뽑아도 조건에 맞는 공고가 나온다 — 나중에 거르면 자리가 비어 버린다."""
    catalog = _catalog(
        _posting("a", "해커톤 해커톤 해커톤", category="activity"),
        _posting("b", "대학생 해커톤 참가자 모집"),
    )
    intent = SearchIntent("해커톤", filters=SearchFilters(category="contest"))
    assert _ranked(catalog, "해커톤", intent, limit=1) == ["b"]
    assert catalog.allowed(intent, TODAY) == ["b"]


@pytest.mark.parametrize("asked", ["youth-policy", "government-policy"])
def test_policy_question_sees_every_policy_category(asked):
    catalog = _catalog(
        _posting("a", "월세 지원", category="youth-policy"),
        _posting("b", "월세 지원", category="government-policy"),
        _posting("c", "월세 주택", category="housing"),
        _posting("d", "월세 공모전"),
    )
    intent = SearchIntent("월세", filters=SearchFilters(category=asked))
    assert sorted(catalog.allowed(intent, TODAY)) == ["a", "b", "c"]


def test_unknown_region_and_amount_stay_for_the_ledger_check():
    catalog = _catalog(
        _posting("a", "가", regions=["BUSAN"]),
        _posting("b", "나", regions=["NATIONWIDE"]),
        _posting("c", "다"),
        _posting("d", "라", regions=["SEOUL"], benefits=[{"amount_krw": 10}]),
        _posting("e", "마", regions=["SEOUL"], benefits=[{"amount_krw": 1000}]),
    )
    intent = SearchIntent("", filters=SearchFilters(region="SEOUL", min_benefit=100))
    assert catalog.allowed(intent, TODAY) == ["b", "c", "e"]


def test_no_keywords_lists_newest_or_soonest_deadline():
    catalog = _catalog(
        _posting("a", "가", period_end="2027-01-30"),
        _posting("b", "나", period_end="2026-12-26"),
        _posting("c", "다"),
    )
    assert _ranked(catalog, "") == ["c", "b", "a"]
    assert _ranked(catalog, "", SearchIntent("", sort="deadline")) == ["b", "a", "c"]


def test_refresh_keeps_the_last_snapshot_when_the_ledger_fails():
    now = [0.0]
    loads = []

    def load():
        loads.append(now[0])
        if len(loads) == 2:
            raise RuntimeError("database down")
        return [_posting(str(len(loads)), "해커톤")]

    catalog = OpenPostingCatalog(load, clock=lambda: now[0])
    assert _ranked(catalog, "해커톤") == ["1"]
    catalog.refresh()
    assert len(loads) == 1, "아직 새것이면 다시 읽지 않는다"
    now[0] = REFRESH_SECONDS
    catalog.refresh()
    assert _ranked(catalog, "해커톤") == ["1"], "실패하면 앞선 목차로 답한다"
    now[0] += RETRY_SECONDS
    catalog.refresh()
    assert _ranked(catalog, "해커톤") == ["3"]


def test_first_load_failure_is_not_an_empty_answer():
    def load():
        raise RuntimeError("database down")

    retriever = CatalogRetriever(None, OpenPostingCatalog(load))
    with pytest.raises(AISearchUnavailableError):
        asyncio.run(retriever.retrieve(SearchIntent("월세", ["월세"]), 5))
    with pytest.raises(AISearchUnavailableError):
        asyncio.run(retriever.within(SearchIntent("월세")))


def test_ledger_reads_only_open_public_postings(fake_db):
    today = today_kst()
    past, future = (today - timedelta(days=1)).isoformat(), (today + timedelta(days=9)).isoformat()
    base = {"source": "campuspick", "category": "contest", "period_status": "ongoing"}
    fake_db["common_activities"].insert_many(
        [
            {
                **base,
                "source_native_id": "1",
                "title": "열림",
                "period_end": future,
                "raw": "긴 글",
            },
            {**base, "source_native_id": "2", "title": "오늘", "period_end": today.isoformat()},
            {**base, "source_native_id": "3", "title": "지남", "period_end": past},
            {**base, "source_native_id": "4", "title": "상시", "period_status": "always_open"},
            {**base, "source_native_id": "5", "title": "끝남", "period_status": "expired"},
            {**base, "source_native_id": "6", "title": "취소", "status": "CANCELLED"},
            {**base, "source_native_id": "7", "title": "검토", "publish_status": "REVIEW_REQUIRED"},
            {**base, "source_native_id": "8", "title": "합침", "merged_into": "x"},
        ]
    )
    rows = ActivityRepository(fake_db).open_postings(today)
    assert sorted(row["title"] for row in rows) == ["상시", "열림", "오늘"]
    assert all("raw" not in row for row in rows)


def test_retriever_returns_catalog_order_and_reloads_from_the_ledger(fake_db):
    base = {"source": "campuspick", "category": "contest", "period_status": "ongoing"}
    rows = [
        {**base, "source_native_id": "1", "title": "사진 공모전", "category": "contest"},
        {**base, "source_native_id": "2", "title": "해커톤을 엽니다", "category": "contest"},
    ]
    fake_db["common_activities"].insert_many(rows)
    repository = ActivityRepository(fake_db)
    ledger = ActivityRetriever(repository, MongoRawDocumentReader(fake_db))
    catalog = OpenPostingCatalog(lambda: repository.open_postings(today_kst()))
    retriever = CatalogRetriever(ledger, catalog)

    found = asyncio.run(retriever.retrieve(SearchIntent("해커톤", ["해커톤"]), 5))
    assert [c.document["title"] for c in found] == ["해커톤을 엽니다"]
    assert asyncio.run(retriever.reload([found[0].detail_id]))[0].evidence
    everything = SearchIntent("해커톤", ["해커톤"], filters=SearchFilters(include_expired=True))
    assert asyncio.run(retriever.within(everything)) is None


def test_scoped_vector_search_with_nothing_allowed_does_not_connect():
    repository = SearchIndexRepository("not a dsn", "test", "model", 2, "char-v1")
    assert asyncio.run(repository.search([1.0, 0.0], 5, [])) == []


def test_warming_uses_the_shared_catalog_and_survives_a_broken_ledger(fake_db, monkeypatch):
    from src.api import deps

    monkeypatch.setattr(deps, "_search_catalogs", {})
    calls = []

    def load(self, today):
        calls.append(today)
        if len(calls) == 1:
            raise RuntimeError("database down")
        return []

    monkeypatch.setattr(ActivityRepository, "open_postings", load)
    deps.warm_search_catalog(fake_db)
    deps.warm_search_catalog(fake_db)
    deps.warm_search_catalog(fake_db)
    assert len(calls) == 2, "실패한 뒤에는 다시 읽고, 만든 뒤에는 함께 쓴다"


def test_new_postings_appear_without_a_restart():
    documents, clock = [_posting("a", "해커톤")], [0.0]
    catalog = OpenPostingCatalog(lambda: list(documents), clock=lambda: clock[0])
    assert _ranked(catalog, "해커톤") == ["a"]
    documents.append(_posting("b", "해커톤"))
    clock[0] = REFRESH_SECONDS + 1
    _ranked(catalog, "해커톤")
    for thread in threading.enumerate():
        if thread.name == "search-catalog":
            thread.join(5)
    assert _ranked(catalog, "해커톤") == ["a", "b"]


class _Ledger:
    def __init__(self):
        self.asked = []

    async def retrieve(self, intent, limit):
        self.asked.append(intent)
        return []


def test_expired_postings_are_asked_from_the_ledger():
    ledger = _Ledger()
    retriever = CatalogRetriever(ledger, _catalog(_posting("a", "해커톤")))
    intent = SearchIntent("해커톤", ["해커톤"], filters=SearchFilters(include_expired=True))
    assert asyncio.run(retriever.retrieve(intent, 5)) == []
    assert asyncio.run(retriever.within(intent)) is None
    assert ledger.asked == [intent]


def test_scholarship_question_finds_titles_that_only_say_scholarship():
    titles = _posting("a", "푸른재단 장학생 선발", category="scholarship", period_end="2099-01-01")
    retriever = CatalogRetriever(_Ledger(), _catalog(titles))
    intent = SearchIntent("등록금", ["등록금"], filters=SearchFilters(category="scholarship"))
    assert [c.detail_id for c in asyncio.run(retriever.retrieve(intent, 5))] == ["a"]
