"""원장 outbox와 증분 워커의 재시도·버전 경합·비공개 제거 계약."""

import asyncio
import copy
from contextlib import contextmanager

import pytest

from src.core.services.chunking import CharChunker
from src.core.services.search_sync import sync_once
from src.infra.repositories.activity_repository import ActivityRepository
from src.infra.repositories.search_event_repository import SearchEventRepository
from src.shared.errors.ai_search import AISearchLimitError
from tests.unit.test_ai_search import candidate


@pytest.fixture
def transactional_db(fake_db, monkeypatch):
    class Session:
        def with_transaction(self, callback):
            snapshot = {n: list(fake_db[n].find()) for n in fake_db.list_collection_names()}
            try:
                return callback(None)
            except Exception:
                for n in fake_db.list_collection_names():
                    fake_db[n].delete_many({})
                    if snapshot.get(n):
                        fake_db[n].insert_many(snapshot[n])
                raise

    @contextmanager
    def session():
        yield Session()

    monkeypatch.setattr(fake_db.client, "start_session", session)
    monkeypatch.setenv("AI_INDEX_EVENTS_ENABLED", "true")
    return fake_db


def test_outbox_atomicity_dedup_raw_changes_hide_delete(transactional_db, monkeypatch):
    db = transactional_db
    events = SearchEventRepository(db)
    events.initialize()
    repo = ActivityRepository(db)
    data = candidate().document
    detail = repo.upsert_one(data)
    first = events.after(0, 100)
    assert len(first) == 1
    repo.upsert_one(data)  # last_seen_at 변화만 있으면 큐를 늘리지 않음
    assert events.after(0, 100) == first
    db.raw_campuspick.insert_one({"source_native_id": "a", "content_hash": "changed", "data": {}})
    repo.upsert_one(data)
    assert events.after(first[0]["revision"], 100)[0]["revision"] > first[0]["revision"]
    repo.set_publish_status(detail, publish_status="HIDDEN")
    hidden = events.after(0, 100)[0]
    assert repo.find_by_id(detail)["publish_status"] == "HIDDEN"
    before = copy.deepcopy(repo.find_by_id(detail))

    def fail(*args, **kwargs):
        raise RuntimeError("outbox failed")

    with monkeypatch.context() as m:
        m.setattr(SearchEventRepository, "emit", fail)
        with pytest.raises(RuntimeError):
            repo.upsert_one({**data, "title": "must rollback"})
    assert repo.find_by_id(detail) == before
    assert events.after(0, 100) == [hidden]
    assert repo.delete_by_id(detail)
    assert events.after(0, 100)[0]["fingerprint"] == "deleted"
    assert not repo.delete_by_id(detail)


class Store:
    def __init__(self):
        self.offset = 0
        self.jobs = {}
        self.cache = {}
        self.records = {}
        self.failed = []
        self.deferred = []

    def cursor(self):
        return self.offset

    def ingest(self, events):
        for e in events:
            self.jobs[e["detail_id"]] = e
            self.offset = max(self.offset, e["revision"])

    def indexed_pending(self, limit):
        return [job for key, job in self.jobs.items() if key in self.records][:limit]

    def pending(self, limit):
        return list(self.jobs.values())[:limit]

    def cached_embeddings(self, chunk_ids):
        return {key: value for key, value in self.cache.items() if key in chunk_ids}

    def checkpoint(self, key, vector):
        self.cache[key] = vector

    def skip_closed(self, job):
        del self.jobs[job["detail_id"]]

    def finish(self, job, records):
        self.records[job["detail_id"]] = records
        del self.jobs[job["detail_id"]]

    def fail(self, job, reason, stage):
        self.failed.append(reason)

    def defer(self, job):
        self.deferred.append(job)


class Events:
    def after(self, revision, limit):
        return [{"detail_id": "a", "revision": 1}] if revision == 0 else []


class Reader:
    document = candidate()

    async def reload(self, ids):
        return [self.document] if self.document else []


class Embed:
    fail = False

    async def embed(self, text, *, document=False):
        if self.fail:
            raise RuntimeError("provider failure")
        return [1.0, 0.0]


def test_worker_reuse_updates_deletion_and_retry():
    store, reader, embed = Store(), Reader(), Embed()
    result = asyncio.run(sync_once(Events(), store, reader, embed, CharChunker()))
    assert result["done"] == 1 and result["embedded"] == 1
    store.jobs["a"] = {"detail_id": "a", "revision": 2}
    embed.fail = True
    result = asyncio.run(sync_once(Events(), store, reader, embed, CharChunker()))
    assert result["reused"] == 1 and result["done"] == 1
    reader.document = copy.deepcopy(candidate())
    reader.document.evidence[0].original_quote = "changed"
    store.jobs["a"] = {"detail_id": "a", "revision": 3}
    original = store.records["a"]
    result = asyncio.run(sync_once(Events(), store, reader, embed, CharChunker()))
    assert result["failed"] == 1 and store.records["a"] == original
    embed.fail = False
    assert asyncio.run(sync_once(Events(), store, reader, embed, CharChunker()))["done"] == 1
    reader.document = None
    store.jobs["a"] = {"detail_id": "a", "revision": 4}
    assert asyncio.run(sync_once(Events(), store, reader, embed, CharChunker()))["done"] == 1
    assert store.records["a"] == []


def test_worker_rechecks_source_and_defers_budget():
    store = Store()

    class Changing:
        count = 0

        async def reload(self, ids):
            self.count += 1
            return [candidate()] if self.count == 1 else []

    result = asyncio.run(sync_once(Events(), store, Changing(), Embed(), CharChunker()))
    assert result["failed"] == 1 and not store.records

    class Budget:
        async def embed(self, *args, **kwargs):
            raise AISearchLimitError()

    store.cache = {}
    result = asyncio.run(sync_once(Events(), store, Reader(), Budget(), CharChunker()))
    assert result["failed"] == 0 and store.deferred and store.jobs


def test_refinement_merge_and_unmerge_emit_events(transactional_db):
    repo = ActivityRepository(transactional_db)
    events = SearchEventRepository(transactional_db)
    a = repo.upsert_one(candidate("a").document)
    b = repo.upsert_one(candidate("b").document)
    before = max(e["revision"] for e in events.after(0, 100))
    assert repo.apply_category("campuspick:a", category="activity", confidence=0.9)
    assert events.after(before, 100)[0]["detail_id"] == a
    assert not repo.apply_category("missing", category="activity", confidence=0.9)
    before = max(e["revision"] for e in events.after(0, 100))
    assert repo.merge_documents("campuspick:a", "campuspick:b", confidence=0.9)
    assert {e["detail_id"] for e in events.after(before, 100)} == {a, b}
    before = max(e["revision"] for e in events.after(0, 100))
    assert repo.unmerge_document("campuspick:b")
    assert {e["detail_id"] for e in events.after(before, 100)} == {a, b}


def test_cache_failure_is_a_retryable_job_and_preserves_old_index():
    from unittest.mock import MagicMock

    store = Store()
    store.records["a"] = ["old index"]
    store.cached_embeddings = MagicMock(side_effect=RuntimeError("secret connection"))
    store.fail = MagicMock()
    result = asyncio.run(sync_once(Events(), store, Reader(), Embed(), CharChunker()))
    assert result["failed"] == 1 and result["embedded"] == 0
    assert store.records["a"] == ["old index"]
    assert store.fail.call_args.args[1:] == ("RuntimeError", "cache_read")
    assert store.cached_embeddings.call_args.args[0]


def test_provider_status_is_preserved_without_error_body():
    from unittest.mock import MagicMock

    from src.shared.errors.ai_search import AIProviderError

    class Limited:
        async def embed(self, *args, **kwargs):
            raise AIProviderError("secret response", status_code=429)

    store = Store()
    store.fail = MagicMock()
    result = asyncio.run(sync_once(Events(), store, Reader(), Limited(), CharChunker()))
    assert result["failed"] == 1
    assert store.fail.call_args.args[1:] == ("AIProviderError:429", "embedding")


def test_the_summary_carries_every_key_the_orchestrator_reads():
    """회차 요약의 **열 이름**이 색인 배선이 읽는 것과 같아야 한다.

    배선은 이 함수가 돌려준 것을 그대로 출력한 글을 읽고(`scripts/run_search_sync.py`),
    목록에 없는 키는 통째로 버린다. 이름이 하나라도 갈리면 **색인 회차가 전부 실패하거나**
    그 수치만 조용히 0으로 읽힌다 — 실제로 `abandoned`가 그래서 한 번도 울리지 않았다.

    전에는 서비스 **소스에 그 글자가 있는지** 봤다. 주석에만 있어도 통과했고, 키를 상수에서
    만들면 멀쩡한 코드가 실패했다. 지금은 한 회차를 실제로 돌려 **돌아온 것**을 본다.
    """
    from scripts.orchestration.indexing import SUMMARY_KEYS

    result = asyncio.run(sync_once(Events(), Store(), Reader(), Embed(), CharChunker()))

    assert set(SUMMARY_KEYS) <= set(result), (
        f"배선이 읽는 열이 요약에 없다: {sorted(set(SUMMARY_KEYS) - set(result))}"
    )


class TestWhatTheSummarySaysAboutAFailure:
    """사유 표가 **단계·원인·포기 여부**를 싣는가 — 알림이 "실패함"에서 끝나지 않는 근거."""

    def _row(self, *, abandoned: bool) -> dict:
        from src.core.services.search_failures import FAILURE_KEY

        class Broken:
            async def embed(self, *args, **kwargs):
                raise RuntimeError("serviceKey=abcdefghijklmnopqrstuvwxyz 로 호출이 거절됐다")

        store = Store()
        store.fail = lambda job, reason, stage: abandoned
        result = asyncio.run(sync_once(Events(), store, Reader(), Broken(), CharChunker()))
        rows = result[FAILURE_KEY]
        assert isinstance(rows, list) and rows
        return rows[0]

    def test_the_message_rides_along_with_the_stage(self):
        row = self._row(abandoned=False)

        assert row["stage"] == "embedding"
        assert "거절됐다" in row["message"]

    def test_a_key_in_the_message_is_masked(self):
        """외부 키는 URL 쿼리에 실려 다녀 예외 문구에 그대로 들어 있다 — 나가는 길목에서 지운다."""
        row = self._row(abandoned=False)

        assert "abcdefghijklmnopqrstuvwxyz" not in row["message"]

    def test_the_abandoned_table_follows_what_the_store_reported(self):
        """포기 여부는 **저장소가 그 자리에서 돌려준 값**이다 — 나중에 덮어쓰지 않는다."""
        assert self._abandoned_rows(abandoned=True)
        assert self._abandoned_rows(abandoned=False) == []

    def _abandoned_rows(self, *, abandoned: bool) -> list:
        from src.core.services.search_failures import ABANDONED_KEY

        class Broken:
            async def embed(self, *args, **kwargs):
                raise RuntimeError("boom")

        store = Store()
        store.fail = lambda job, reason, stage: abandoned
        result = asyncio.run(sync_once(Events(), store, Reader(), Broken(), CharChunker()))
        rows = result[ABANDONED_KEY]
        assert isinstance(rows, list)
        return rows


def test_budget_does_not_block_event_pages_or_cached_documents():
    class Pages:
        def after(self, revision, limit):
            return [
                {"detail_id": str(i), "revision": i}
                for i in range(revision + 1, min(revision + limit, 501) + 1)
            ]

    class Budget:
        calls = 0

        async def embed(self, *args, **kwargs):
            self.calls += 1
            raise AISearchLimitError()

    class Documents:
        async def reload(self, ids):
            return [candidate(ids[0])]

    store = Store()
    store.records["501"] = []
    from src.core.services.search_indexing import prepare_chunks

    chunks = asyncio.run(prepare_chunks([candidate("501")], CharChunker()))
    store.cache = dict.fromkeys(chunks, [1.0, 0.0])
    budget = Budget()
    result = asyncio.run(sync_once(Pages(), store, Documents(), budget, CharChunker(), limit=1))
    assert result["received"] == store.cursor() == 501
    assert result["done"] == result["deferred"] == budget.calls == 1
    assert "501" not in store.jobs and "1" in store.jobs and result["reused"] > 0


def test_cache_counts_include_chunks_after_budget_stop():
    from src.core.services.search_indexing import prepare_chunks

    class Budget:
        async def embed(self, *args, **kwargs):
            raise AISearchLimitError()

    store, reader = Store(), Reader()
    reader.document = copy.deepcopy(candidate())
    reader.document.evidence[0].original_quote = "가" * 1800
    chunks = asyncio.run(prepare_chunks([reader.document], CharChunker()))
    store.cache[list(chunks)[-1]] = [1.0, 0.0]
    result = asyncio.run(sync_once(Events(), store, reader, Budget(), CharChunker()))
    assert result["cache_hits"] == result["cache_misses"] == 1
    assert result["reused"] == result["embedded"] == result["done"] == 0
    assert result["deferred"] == 1


def test_closed_keeps_history_without_spending_and_rechecks_visibility():
    class State:
        calls = 0

        async def reload(self, ids):
            self.calls += 1
            return [closed] if self.calls == 1 else current

    closed = candidate()
    closed.document["period_end"] = "2000-01-01"
    for current in ([closed], [], [candidate()]):
        store = Store()
        store.records["a"] = ["previous"]
        result = asyncio.run(sync_once(Events(), store, State(), Embed(), CharChunker()))
        assert result["embedded"] == result["cache_misses"] == 0
        assert result["skipped_closed"] == int(current == [closed])
        assert result["failed"] == int(current == [candidate()])
        assert store.records["a"] == (["previous"] if current else [])


@pytest.mark.parametrize("broken", [True, False])
def test_new_open_postings_precede_unknown_and_batch_failure_is_isolated(broken):
    class Batch:
        async def reload(self, ids):
            if len(ids) > 1 and broken:
                raise RuntimeError("batch")
            rows = [candidate(i) for i in ids]
            for item in rows:
                if item.detail_id == "a":
                    item.document["period_status"] = "unknown"
            return rows

    store = Store()
    store.jobs = {
        "a": {"detail_id": "a", "revision": 1},
        "b": {"detail_id": "b", "revision": 2},
    }
    result = asyncio.run(sync_once(Events(), store, Batch(), Embed(), CharChunker()))
    assert result["done"] == 2
    assert list(store.records) == (["a", "b"] if broken else ["b", "a"])


def test_deadline_day_remains_open_and_explicit_closure_wins():
    from datetime import date

    from src.core.services.search_policy import is_closed

    today = date(2026, 12, 22)
    doc = {"period_end": today.isoformat(), "period_status": "expired"}
    assert not is_closed(doc, today)
    assert is_closed(doc | {"status": "CANCELLED"}, today)
    assert is_closed({"period_status": "expired"}, today)
    assert not is_closed({"period_end": "unknown"}, today)


def test_batch_rechecks_closed_and_reopened_without_extra_embeddings():
    class Documents:
        calls = 0

        async def reload(self, ids):
            self.calls += 1
            rows = [candidate(i) for i in ids]
            for item in rows:
                if self.calls != 2 or item.detail_id != "a":
                    item.document["period_end"] = "2000-01-01"
            return rows

    reader = Documents()
    store = Store()
    store.jobs = {i: {"detail_id": i, "revision": 1} for i in "abcdefghijklmnopqrst"}
    result = asyncio.run(sync_once(Events(), store, reader, Embed(), CharChunker()))
    assert reader.calls == 2
    assert result["skipped_closed"] == 19
    assert result["failed"] == 1 and list(store.jobs) == ["a"]
    assert result["embedded"] == 0


def test_priority_crosses_batch_boundary():
    class Batch:
        async def reload(self, ids):
            rows = [candidate(i) for i in ids]
            for item in rows:
                item.document["category"] = {"20": "activity", "21": "contest"}.get(
                    item.detail_id, "job"
                )
            return rows

    store = Store()
    store.jobs = {str(i): {"detail_id": str(i), "revision": i + 1} for i in range(22)}
    asyncio.run(sync_once(Events(), store, Batch(), Embed(), CharChunker(), limit=22))
    assert list(store.records)[:3] == ["20", "21", "0"]
