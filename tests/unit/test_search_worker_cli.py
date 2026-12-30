"""증분 색인 워커의 한도 적용·단일 실행 잠금·한 번 실행 모드를 검증한다."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from scripts import run_search_sync
from src.shared.config import Settings
from src.shared.config.variants import CHUNK_STRATEGY_CHAR
from src.shared.errors.ai_search import AISearchLimitError


@pytest.mark.parametrize("locked,budget", [(True, True), (True, False), (False, True)])
def test_worker_lock_and_embedding_budget(monkeypatch, capsys, locked, budget):
    # 진짜 설정 객체로 만든다. 흉내만 낸 객체를 쓰면 스크립트가 새 설정을 하나 읽기 시작할
    # 때마다 "그 필드가 없다"로 깨지고, 그 실패는 이 테스트가 보려는 것(잠금·예산 경계)과
    # 아무 관계가 없다 — 실제로 그렇게 깨졌다.
    settings = Settings(
        _env_file=None,
        ai_index_events_enabled=True,
        ai_postgres_dsn="unused",
        search_index_generation="g",
        embedding_model="m",
        embedding_dimension=2,
        google_ai_studio_api_key="test",
        ai_query_model="q",
        ai_generation_model="a",
        ai_provider_timeout_seconds=1,
    )
    monkeypatch.setattr(run_search_sync, "get_settings", lambda: settings)
    store = MagicMock()
    # 잠금의 소유가 저장소로 옮겨졌다 — 키를 진입점마다 적으면 한 글자가 달라진 순간 서로를
    # 막지 못한다. 가짜도 그 자리를 모델링한다.
    store.generation_lock.return_value.__enter__.return_value = locked
    store.reserve.return_value = budget
    monkeypatch.setattr(run_search_sync, "SearchIndexRepository", lambda *args, **kwargs: store)
    monkeypatch.setattr(run_search_sync, "get_batch_db", lambda: object())
    for name in (
        "SearchEventRepository",
        "ActivityRepository",
        "MongoRawDocumentReader",
        "ActivityRetriever",
    ):
        monkeypatch.setattr(run_search_sync, name, lambda *args, **kwargs: object())
    repo = MagicMock()
    monkeypatch.setattr(run_search_sync, "ActivityRepository", lambda db: repo)
    google = MagicMock(embed=AsyncMock(return_value=[1, 0]))
    monkeypatch.setattr(run_search_sync, "GoogleAI", lambda *args, **kwargs: google)

    async def sync(events, passed_store, reader, embedding, chunker, *, limit):
        assert limit == 100
        assert passed_store is store
        # 전수 배치와 **같은 전략**이 워커에도 주입되는지 본다 — 다르면 워커가 다른 ID의 청크를
        # 살아 있는 세대에 써 넣고, 세대 행의 전략은 그대로라 아무것도 실패하지 않는다.
        assert chunker.name == CHUNK_STRATEGY_CHAR
        if budget:
            assert await embedding.embed("public source", document=True) == [1, 0]
        else:
            with pytest.raises(AISearchLimitError):
                await embedding.embed("public source", document=True)
        return {"done": 1}

    monkeypatch.setattr(run_search_sync, "sync_once", sync)
    if locked:
        asyncio.run(run_search_sync.run(True, 10, 5))
        assert '"done": 1' in capsys.readouterr().out
        repo.recover_missing_events.assert_called_once()
        assert store.reserve.call_args.args[1] == 5
        assert google.embed.await_count == int(budget)
    else:
        with pytest.raises(RuntimeError, match="already running"):
            asyncio.run(run_search_sync.run(True, 10, 5))
        google.embed.assert_not_awaited()


def test_recovery_cycles(monkeypatch):
    import mongomock

    from src.infra.repositories.activity_repository import ActivityRepository

    db = mongomock.MongoClient().db
    session = MagicMock()
    session.__enter__.return_value.with_transaction.side_effect = lambda cb: cb(None)
    monkeypatch.setattr(db.client, "start_session", lambda: session)
    repo = ActivityRepository(db)
    monkeypatch.setattr(
        repo,
        "_emit_search_event",
        lambda doc, session: db.search_sync_events.insert_one(
            {"_id": str(doc["_id"]), "fingerprint": "ok"}
        ),
    )
    db.common_activities.insert_many(
        [{"_id": i} for i in range(1, 28)]
        + [
            {"_id": 28, "period_end": "2020"},
            {"_id": 29, "merged_into": "x"},
            {"_id": 30, "source_unavailable": True},
        ]
    )
    assert [repo.recover_missing_events("2026-12-28") for _ in range(3)] == [25, 2, 0]
    assert repo._recover_event(1, {}, None) == 0


def test_coverage_keeps_unqueued_targets_in_denominator():
    repo, store = MagicMock(), MagicMock()
    repo.vector_targets.return_value = {str(i): "a" for i in range(5)}
    store.vector_states.return_value = (
        {"0": "indexed", "1": "pending", "2": "dead", "3": "done"},
        500,
    )
    run_search_sync.record_coverage(repo, store, 500)
    snapshot = repo.save_vector_coverage.call_args.args[0]
    assert snapshot["sources"] == [dict(source="a", indexed=1, pending=1, dead=1, missing=2)]
    assert snapshot["used"] == snapshot["limit"] == 500


def test_untracked_priority(monkeypatch):
    from datetime import date

    import mongomock
    from bson import ObjectId

    from src.infra.repositories.activity_repository import ActivityRepository

    db = mongomock.MongoClient().db
    monkeypatch.setattr(
        db.client,
        "topology_description",
        MagicMock(topology_type_name="ReplicaSetWithPrimary"),
        raising=False,
    )
    session = MagicMock()
    session.__enter__.return_value.with_transaction.side_effect = lambda cb: cb(None)
    monkeypatch.setattr(db.client, "start_session", lambda: session)
    repo = ActivityRepository(db)
    sent = []
    monkeypatch.setattr(
        repo, "_emit_search_event", lambda doc, session: sent.append(doc["category"])
    )
    docs = [
        {"_id": ObjectId(), "category": category}
        for category in ["activity", "contest"] + ["job"] * 30
    ]
    db.common_activities.insert_many(docs)
    assert repo.enqueue_untracked([str(x["_id"]) for x in docs], date(2026, 12, 30)) == 25
    assert sent[-2:] == ["activity", "contest"]
