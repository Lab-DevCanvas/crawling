"""요청별 실행 기록의 격리·중간 저장·실패 처리·보관 계약."""

import asyncio
from dataclasses import asdict

import mongomock
import pytest

from src.core.services.search_trace import SearchTrace, active_trace
from src.core.types.ai_search import SearchCommand
from src.infra.repositories.search_trace_repository import SearchTraceRepository
from src.shared.errors.ai_search import AIProviderError, AISearchUnavailableError
from tests.unit.test_ai_search import Backend, service


class Store:
    def __init__(self):
        self.rows = []

        self.calls = 0

    async def append(self, request_id, events, **links):
        self.calls += 1
        self.rows += [{"request_id": request_id, **asdict(event), **links} for event in events]


def test_request_records_interpretation_candidates_generation_and_links():
    store = Store()
    result = asyncio.run(
        service(Backend(), trace_store=store, trace_metadata={"model": "test"}).search(
            SearchCommand("추천", conversation_id="chat", message_id="message"), request_id="req"
        )
    )
    assert result.request_id == "req"
    assert all(r["request_id"] == "req" and r["message_id"] == "message" for r in store.rows)
    assert [r["sequence"] for r in store.rows] == list(range(len(store.rows)))
    complete = {r["stage"]: r for r in store.rows if r["status"] == "completed"}
    assert complete["interpreting"]["data"]["keywords"] == ["데이터"]
    assert complete["retrieval"]["data"]["left"] == ["a", "b"]
    assert complete["generating"]["data"]["claims"]
    assert store.rows[-1]["stage"] == "result"
    assert active_trace.get() is None


def test_a_search_writes_its_whole_record_in_one_call():
    """단계마다 쓰면 저장소까지의 왕복이 단계 수만큼 사용자의 대기 시간에 더해진다."""
    store = Store()
    asyncio.run(service(Backend(), trace_store=store).search(SearchCommand("추천")))
    assert len(store.rows) > 5
    assert store.calls == 1


def test_cancellation_while_saving_keeps_the_record():
    """답을 만든 뒤 저장하는 사이에 끊겨도 그 요청의 기록이 사라지지 않는다."""

    async def run():
        saving = asyncio.Event()

        class SlowOnce(Store):
            async def append(self, request_id, events, **links):
                if not saving.is_set():
                    saving.set()
                    await asyncio.Event().wait()
                await super().append(request_id, events, **links)

        store = SlowOnce()
        task = asyncio.create_task(
            service(Backend(), trace_store=store).search(SearchCommand("추천"))
        )
        await saving.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert [r["sequence"] for r in store.rows] == list(range(len(store.rows)))
        assert [r["status"] for r in store.rows[-2:]] == ["ok", "cancelled"]

    asyncio.run(run())


def test_clarification_is_recorded_as_early_result_not_missing_search():
    backend, store = Backend(), Store()
    backend.intent.unresolved_conditions = ["어떤 공고인가요?"]
    result = asyncio.run(service(backend, trace_store=store).search(SearchCommand("그것")))
    assert result.status == "needs_clarification"
    assert store.rows[-1]["status"] == "needs_clarification"
    assert not any(r["stage"] == "retrieval" for r in store.rows)


def test_failure_is_recorded_without_raw_exception_and_keeps_request_id():
    backend, store = Backend(), Store()

    async def broken(*args):
        raise AIProviderError("secret database password", status_code=429)

    backend.interpret = broken
    with pytest.raises(Exception) as error:
        asyncio.run(
            service(backend, trace_store=store).search(
                SearchCommand("질문"), request_id="failed-id"
            )
        )
    assert error.value.details["request_id"] == "failed-id"
    assert store.rows[-1]["stage"] == "interpreting"
    assert store.rows[-1]["data"]["provider_status"] == 429
    assert "password" not in str(store.rows)


def test_storage_failure_does_not_break_search_or_retry_every_stage():
    class Broken:
        calls = 0

        async def append(self, *args, **kwargs):
            self.calls += 1
            raise RuntimeError("secret")

    store = Broken()
    result = asyncio.run(service(Backend(), trace_store=store).search(SearchCommand("질문")))
    assert result.status == "ok"
    assert store.calls == 1


def test_concurrent_requests_and_cancellation_are_isolated():
    async def run():
        store = Store()
        backend = Backend()
        started = asyncio.Event()

        async def interpret(command, _):
            if command.message == "취소":
                started.set()
                await asyncio.Event().wait()
            return backend.intent

        backend.interpret = interpret
        search = service(backend, trace_store=store)
        cancelled = asyncio.create_task(search.search(SearchCommand("취소"), request_id="cancel"))
        await started.wait()
        await search.search(SearchCommand("완료"), request_id="done")
        cancelled.cancel()
        with pytest.raises(asyncio.CancelledError):
            await cancelled
        by_id = {
            key: [r for r in store.rows if r["request_id"] == key] for key in ["cancel", "done"]
        }
        assert by_id["cancel"][-1]["status"] == "cancelled"
        assert by_id["done"][-1]["status"] == "ok"
        assert search.admission.active == 0
        assert active_trace.get() is None

    asyncio.run(run())


def test_timeout_and_disabled_search_are_recorded():
    async def run():
        backend, store = Backend(), Store()

        async def wait(*args):
            await asyncio.Event().wait()

        backend.interpret = wait
        with pytest.raises(AISearchUnavailableError):
            await service(backend, trace_store=store, timeout=0.01).search(SearchCommand("질문"))
        assert store.rows[-1]["status"] == "failed"
        assert store.rows[-1]["data"]["error_type"] == "TimeoutError"
        search = service(Backend(), trace_store=store)
        search.enabled = False
        with pytest.raises(AISearchUnavailableError):
            await search.search(SearchCommand("질문"))
        assert store.rows[-1]["status"] == "failed"

    asyncio.run(run())


def test_repository_idempotence_ttl_and_message_lookup():
    db = mongomock.MongoClient().db
    repository = SearchTraceRepository(db, 30)

    async def run():
        trace = SearchTrace("r", repository, "c", "m")
        await trace.record("request", "started", {"message": "api_key=hidden"})
        await trace.flush()
        await repository.append("r", trace.events, conversation_id="c", message_id="m")

    asyncio.run(run())
    rows = repository.read(message_id="m")
    assert len(rows) == 1
    assert "hidden" not in str(rows)
    assert repository.read(request_id="r") == rows
    assert db.search_trace_events.index_information()["ttl_trace"]["expireAfterSeconds"] == 0
    with pytest.raises(ValueError):
        repository.read()


def test_inspect_cli_reads_only_and_masks_connection_errors(monkeypatch, capsys):
    from scripts import inspect_search_trace as cli

    monkeypatch.setattr(cli, "load_env_file", lambda: None)
    monkeypatch.setattr(cli, "get_trace_db", lambda: mongomock.MongoClient().db)
    monkeypatch.setattr("sys.argv", ["inspect_search_trace", "--request-id", "missing"])
    assert cli.main() == 0
    assert capsys.readouterr().out.strip() == "[]"

    def broken(*args, **kwargs):
        raise RuntimeError("mongodb://user:password@host")

    monkeypatch.setattr(cli.SearchTraceRepository, "read", broken)
    assert cli.main() == 1
    output = capsys.readouterr().out
    assert "RuntimeError" in output and "password" not in output


def test_trace_connection_has_independent_uri_and_short_limits(monkeypatch):
    from unittest.mock import Mock

    from src.infra import db
    from src.shared.config import Settings

    settings = Settings(
        _env_file=None, search_trace_mongodb_uri="mongodb://trace:27017", mongodb_db_name="trace_db"
    )
    monkeypatch.setattr(db, "get_settings", lambda: settings)
    client = Mock()
    client.__getitem__ = Mock(return_value="trace-db")
    factory = Mock(return_value=client)
    monkeypatch.setattr(db, "MongoClient", factory)
    db.get_trace_client.cache_clear()
    try:
        assert db.get_trace_db() == "trace-db"
        assert factory.call_args.args == ("mongodb://trace:27017",)
        assert factory.call_args.kwargs["socketTimeoutMS"] == 1500
    finally:
        db.get_trace_client.cache_clear()


def test_trace_repository_initialization_cannot_break_search(monkeypatch):
    from src.api.deps import get_search_trace_repository
    from src.infra import db

    def broken():
        raise ValueError("private connection value")

    monkeypatch.setattr(db, "get_trace_db", broken)
    get_search_trace_repository.cache_clear()
    try:
        assert get_search_trace_repository() is None
    finally:
        get_search_trace_repository.cache_clear()


def test_storage_cold_start_can_exceed_half_a_second():
    class WarmingStore(Store):
        async def append(self, request_id, events, **links):
            await asyncio.sleep(0.6)
            await super().append(request_id, events, **links)

    async def run():
        store = WarmingStore()
        trace = SearchTrace("cold", store)
        await trace.record("request", "started")
        await trace.record("result", "ok")
        await trace.flush()
        assert trace.storage_status == "stored"
        assert len(store.rows) == 2

    asyncio.run(run())


# ---------------------------------------------------------------------------
# 기록을 **끌 수 있는가**
#
# 이 기록은 요청마다 단계 수만큼 문서를 남긴다. 보존 기간이 있어도 쓰기 부하와 저장 비용이 늘고,
# 그 기계가 좁아졌을 때 "검색을 살리려면 기록을 먼저 끈다"는 선택지가 있어야 한다. 스위치가
# 아무것도 하지 않으면 그 선택지가 **있다고 믿는 상태**가 된다.
# ---------------------------------------------------------------------------
def test_the_switch_turns_the_trace_store_off(monkeypatch):
    from src.api.deps import get_search_trace_repository
    from src.shared.config import get_settings

    monkeypatch.setenv("AI_TRACE_ENABLED", "false")
    get_settings.cache_clear()

    store = get_search_trace_repository()

    get_settings.cache_clear()
    assert store is None, "꺼 두었는데 기록을 담는 자리가 만들어졌다"


# ---------------------------------------------------------------------------
# 평가 회차가 운영 기록과 **섞이지 않는가**
#
# 평가는 운영과 **같은 조립 자리**를 쓴다(평가가 따로 조립하면 평가가 잰 파이프라인과 운영이
# 도는 파이프라인이 갈린다). 그래서 구별하지 않으면 조합 × 질문 수로 곱해진 기록이 사람의
# 검색과 한 자리에 쌓이고, "실사용이 어땠나"를 묻는 집계가 전부 틀린다 — 그 틀림은 숫자가
# 그럴듯해서 드러나지 않는다.
# ---------------------------------------------------------------------------
def test_the_assembly_marks_where_the_request_came_from(monkeypatch, fake_db):
    import src.api.deps as deps

    captured: dict[str, object] = {}

    class _Service:
        def __init__(self, *args, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(deps, "AISearchService", _Service)
    monkeypatch.setattr(deps, "get_search_trace_repository", lambda: object())
    monkeypatch.setenv("AI_SEARCH_ENABLED", "true")
    from src.shared.config import get_settings

    get_settings.cache_clear()
    deps.build_ai_search_service(fake_db, "baseline", trace_source="evaluation")
    get_settings.cache_clear()

    assert captured["trace_metadata"]["source"] == "evaluation"


def test_the_assembly_defaults_to_operational(monkeypatch, fake_db):
    """부르는 쪽이 적지 않으면 운영이다 — 조립이 추측하면 평가가 운영으로 기록된다."""
    import src.api.deps as deps

    captured: dict[str, object] = {}

    class _Service:
        def __init__(self, *args, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(deps, "AISearchService", _Service)
    monkeypatch.setattr(deps, "get_search_trace_repository", lambda: object())
    from src.shared.config import get_settings

    get_settings.cache_clear()
    deps.build_ai_search_service(fake_db, "baseline")
    get_settings.cache_clear()

    assert captured["trace_metadata"]["source"] == "operational"


def test_retrieval_failure_records_cause_type_without_exception_text():
    class UndefinedColumn(Exception):
        pass

    class Embedding:
        async def embed(self, text):
            return [1.0, 0.0]

    class BrokenVector:
        async def search(self, vector, limit, within=None):
            try:
                raise UndefinedColumn("secret DSN")
            except UndefinedColumn as cause:
                raise AISearchUnavailableError("unavailable") from cause

    store = Store()
    backend = Backend()
    asyncio.run(
        service(backend, vector=BrokenVector(), embedding=Embedding(), trace_store=store).search(
            SearchCommand("추천")
        )
    )
    failed = next(r for r in store.rows if r["stage"] == "vector" and r["status"] == "failed")
    assert failed["data"]["cause_type"] == "UndefinedColumn"
    assert "secret DSN" not in str(store.rows)


# --- 공급자 호출 시간을 평가 회차로 내보내는 자리 -------------------------------
#
# 이 묶음이 고정하는 것: 그 시간은 **이미 재고 있었고** 비어 있던 것은 내보내는 자리뿐이었다.
# 그래서 계측을 새로 심지 않고 기존 기록에 자리를 붙였다.


def _trace_with_recorder():
    from src.core.services.evaluation.stage_capture import CallCollector

    collector = CallCollector()
    return SearchTrace("r1", None, call_recorder=collector), collector


def test_a_provider_call_is_attributed_to_the_stage_that_wrapped_it():
    """공급자 어댑터는 자기가 어느 단계에서 불렸는지 모른다 — 적는 쪽이 맥락을 붙인다."""
    trace, collector = _trace_with_recorder()

    asyncio.run(trace.record("generation", "started"))
    asyncio.run(trace.record("model_response", "received", {"model": "m"}, 812.5))

    calls = collector.calls("r1")
    assert [(call.stage, call.attempt, call.elapsed_ms) for call in calls] == [
        ("generation", 1, 812.5)
    ]


def test_a_stage_event_is_not_mistaken_for_a_provider_call():
    """단계 완료 시간을 호출 시간으로 세면 후보를 떨구는 자리의 체류가 호출로 읽힌다."""
    trace, collector = _trace_with_recorder()

    asyncio.run(trace.record("filter", "completed", {}, 3.0))

    assert collector.calls("r1") == ()


def test_a_call_without_a_measured_time_is_not_recorded():
    """없는 시간을 0으로 적으면 가장 빠른 호출이 된다."""
    trace, collector = _trace_with_recorder()

    asyncio.run(trace.record("interpretation", "started"))
    asyncio.run(trace.record("model_response", "received", {"model": "m"}, None))

    assert all(call.elapsed_ms > 0 for call in collector.calls("r1"))


def test_a_failing_recorder_does_not_break_the_search():
    """평가를 위해 둔 장치가 사용자의 검색을 깨뜨리면 쓸모와 대가가 맞지 않는다."""

    class Broken:
        def observe_call(self, **_kwargs):
            raise RuntimeError("기록 실패")

    trace = SearchTrace("r1", None, call_recorder=Broken())

    asyncio.run(trace.record("generation", "started"))
    asyncio.run(trace.record("model_response", "received", {"model": "m"}, 10.0))

    assert len(trace.events) == 2, "검색 쪽 기록은 그대로 남는다"


def test_no_recorder_means_no_collection():
    """운영 조립은 끼우지 않는다 — 끼우면 요청마다 메모리에 쌓인다."""
    trace = SearchTrace("r1", None)

    asyncio.run(trace.record("generation", "started"))
    asyncio.run(trace.record("model_response", "received", {"model": "m"}, 10.0))

    assert trace.call_recorder is None
