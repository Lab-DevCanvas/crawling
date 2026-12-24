"""
수집 경로의 신뢰성 — 상세 요청 분류, 비밀값 제거, 저장소 연결 재시도, 회차 기록.

역할/범위: 실패를 주입해 "어떻게 다뤄지는가"를 본다. 저장소 연결은 진짜 드라이버 예외를 던지고, HTTP
오류는 진짜 `httpx` 예외로 만든다 — 키가 문구에 들어가는 경로가 실제와 같아야 의미가 있다.
"""

from __future__ import annotations

import json
import sys
from types import SimpleNamespace

import httpx
import mongomock
import pytest
from pymongo.errors import AutoReconnect, DuplicateKeyError, ServerSelectionTimeoutError

from src.collectors import http as collector_http
from src.collectors.outcome import DetailTracker
from src.core.services.collection import crawl_runner
from src.infra import db as db_module
from src.infra.crawl_storage import MongoCrawlStorage
from src.infra.repositories.collection_failure_repository import CollectionFailureRepository
from src.infra.repositories.crawl_job_repository import CrawlJobRepository
from src.infra.retry import StorageRetry
from src.shared.config import get_settings
from src.shared.errors.collection import (
    FailureKind,
    ItemDetailError,
    QuotaExhaustedError,
    SourceConfigError,
)
from src.shared.secret_scrub import scrub, scrubbed_output

FAKE_KEY = "fAkE+KeY/ValUe=="
URL = f"https://apis.data.go.kr/B554287/list?serviceKey={FAKE_KEY}&pageNo=1"


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    waits: list[float] = []
    monkeypatch.setattr("time.sleep", waits.append)
    return waits


def _response(status: int, headers: dict | None = None) -> httpx.Response:
    return httpx.Response(status, headers=headers or {}, request=httpx.Request("GET", URL))


def _stub_get(monkeypatch, *outcomes) -> list:
    queue = list(outcomes)
    calls: list = []

    def get(url, *, source, **kwargs):
        calls.append(url)
        outcome = queue.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(collector_http, "get", get)
    return calls


# ---------------------------------------------------------------------------
# 상세 요청 분류
# ---------------------------------------------------------------------------
def test_a_success_is_returned(monkeypatch):
    _stub_get(monkeypatch, _response(200))
    assert collector_http.get_detail(URL, source="x").status_code == 200


@pytest.mark.parametrize(
    "transient",
    [_response(500), _response(503), httpx.ConnectError("끊김"), httpx.ReadTimeout("느림")],
)
def test_transient_failures_get_three_attempts_with_backoff(monkeypatch, no_waiting, transient):
    calls = _stub_get(monkeypatch, transient, transient, transient)

    with pytest.raises(ItemDetailError) as raised:
        collector_http.get_detail(URL, source="x")

    assert raised.value.kind == FailureKind.TRANSIENT
    assert len(calls) == 3
    assert no_waiting == [2.0, 4.0], "지수 백오프"


def test_a_transient_failure_can_recover(monkeypatch):
    _stub_get(monkeypatch, _response(500), _response(200))
    assert collector_http.get_detail(URL, source="x").status_code == 200


@pytest.mark.parametrize("status", [404, 410])
def test_a_missing_item_is_permanent_and_not_retried(monkeypatch, status):
    calls = _stub_get(monkeypatch, _response(status))

    with pytest.raises(ItemDetailError) as raised:
        collector_http.get_detail(URL, source="x")

    assert raised.value.kind == FailureKind.PERMANENT
    assert len(calls) == 1


@pytest.mark.parametrize("status", [400, 401, 403])
def test_other_client_errors_are_configuration_problems(monkeypatch, status):
    calls = _stub_get(monkeypatch, _response(status))

    with pytest.raises(SourceConfigError):
        collector_http.get_detail(URL, source="x")
    assert len(calls) == 1


def test_429_without_retry_after_is_quota_and_not_retried(monkeypatch):
    calls = _stub_get(monkeypatch, _response(429))

    with pytest.raises(QuotaExhaustedError):
        collector_http.get_detail(URL, source="x")
    assert len(calls) == 1


def test_429_with_retry_after_waits_that_long_and_retries(monkeypatch, no_waiting):
    calls = _stub_get(monkeypatch, _response(429, {"retry-after": "7"}), _response(200))

    assert collector_http.get_detail(URL, source="x").status_code == 200
    assert len(calls) == 2
    assert no_waiting == [7.0]


def test_a_retry_after_beyond_the_bound_counts_as_quota(monkeypatch, no_waiting):
    _stub_get(monkeypatch, _response(429, {"retry-after": "86400"}))

    with pytest.raises(QuotaExhaustedError):
        collector_http.get_detail(URL, source="x")
    assert no_waiting == [], "하루를 기다리며 회차를 붙들지 않는다"


@pytest.mark.parametrize(
    ("headers", "expected"),
    [({"x-ratelimit-remaining": "0"}, True), ({"x-ratelimit-remaining": "3"}, False), ({}, False)],
)
def test_quota_spent_reads_the_header(headers, expected):
    assert collector_http.quota_spent(_response(200, headers)) is expected


# ---------------------------------------------------------------------------
# 비밀값 제거
# ---------------------------------------------------------------------------
def _real_status_error() -> httpx.HTTPStatusError:
    response = _response(429)
    with pytest.raises(httpx.HTTPStatusError) as raised:
        response.raise_for_status()
    assert FAKE_KEY in str(raised.value), "전제: 기본 문구에는 키가 들어 있다"
    return raised.value


def test_a_status_error_is_described_without_the_query():
    described = collector_http.describe_error(_real_status_error())

    assert FAKE_KEY not in described
    assert "serviceKey" not in described
    assert "429" in described


@pytest.mark.parametrize(
    "text",
    [
        f"GET {URL} 실패",
        f"apiKeyNm={FAKE_KEY} 응답 없음",
        f"http://x?ServiceKey={FAKE_KEY}",
    ],
)
def test_query_shaped_secrets_are_removed(text):
    assert FAKE_KEY not in scrub(text)


def test_connection_account_is_removed():
    cleaned = scrub("접속 실패 mongodb+srv://user:p4ssw0rd@cluster.example.net/db")
    assert "p4ssw0rd" not in cleaned
    assert "user" not in cleaned
    assert "cluster.example.net" in cleaned


def test_configured_secret_values_are_removed_wherever_they_appear(monkeypatch):
    settings = get_settings().model_copy(update={"youthcenter_api_key": FAKE_KEY})
    monkeypatch.setattr("src.shared.secret_scrub.get_settings", lambda: settings)

    assert FAKE_KEY not in scrub(f"본문 어딘가 {FAKE_KEY} 끝")
    assert "fAkE%2BKeY" not in scrub("인코딩된 fAkE%2BKeY%2FValUe%3D%3D 끝")


def test_the_output_streams_remove_secrets_even_from_tracebacks(capsys):
    with scrubbed_output():
        sys.stdout.write(f"출력 {URL}\n")
        sys.stderr.write(f"오류 {URL}\n")

    out, err = capsys.readouterr()
    assert FAKE_KEY not in out
    assert FAKE_KEY not in err
    assert "pageNo=1" in out, "나머지 글은 남는다"


def test_a_failure_record_holds_no_secret():
    db = mongomock.MongoClient()["test_scrub"]
    repository = CollectionFailureRepository(db)

    repository.store("x", [{"native_id": "a", "kind": "transient", "reason": f"요청 {URL}"}])

    assert FAKE_KEY not in db["collection_failures"].find_one()["reason"]


def test_a_tracker_warning_holds_no_secret(capsys):
    tracker = DetailTracker("x")

    def fetch():
        raise ValueError(f"응답 이상 {URL}")

    tracker.fetch("a", fetch)

    assert FAKE_KEY not in capsys.readouterr().out
    assert FAKE_KEY not in tracker.failed[0].reason


# ---------------------------------------------------------------------------
# 저장소 연결
# ---------------------------------------------------------------------------
def test_the_batch_connection_waits_longer_than_the_api(monkeypatch):
    # 이 시험만 `database_fails_fast`(conftest)의 짧은 제한을 **되돌린다** — 그 fixture는 닿지
    # 못하는 저장소를 기다리지 않기 위해 두 제한을 같은 값으로 줄이고, 이 시험이 보려는 것은
    # 바로 그 둘의 **차이**다. 선언이 정한 값을 보려면 환경 덮어쓰기를 걷어야 한다.
    monkeypatch.delenv("MONGODB_SERVER_SELECTION_TIMEOUT_MS", raising=False)
    monkeypatch.delenv("MONGODB_BATCH_SERVER_SELECTION_TIMEOUT_MS", raising=False)
    get_settings.cache_clear()
    seen: dict[str, int] = {}
    monkeypatch.setattr(
        db_module,
        "MongoClient",
        lambda uri, serverSelectionTimeoutMS, **_: seen.update(timeout=serverSelectionTimeoutMS),
    )
    db_module.get_client.cache_clear()
    db_module.get_batch_client.cache_clear()
    try:
        db_module.get_client()
        assert seen["timeout"] == 5000
        db_module.get_batch_client()
        assert seen["timeout"] == 30000
    finally:
        db_module.get_client.cache_clear()
        db_module.get_batch_client.cache_clear()


class _FlakyOperation:
    def __init__(self, failures: int, error: Exception | None = None):
        self.failures = failures
        self.error = error or AutoReconnect("끊김")
        self.calls = 0

    def __call__(self) -> str:
        self.calls += 1
        if self.calls <= self.failures:
            raise self.error
        return "ok"


def test_a_connection_error_is_retried_and_counted(no_waiting):
    retry = StorageRetry()
    operation = _FlakyOperation(failures=2, error=ServerSelectionTimeoutError("No primary"))

    assert retry.call(operation) == "ok"
    assert operation.calls == 3
    assert retry.retries == 2
    assert no_waiting == [5.0, 10.0]


def test_retries_are_bounded(no_waiting):
    retry = StorageRetry()
    operation = _FlakyOperation(failures=10)

    with pytest.raises(AutoReconnect):
        retry.call(operation)
    assert operation.calls == 3


def test_a_data_error_is_not_retried():
    retry = StorageRetry()
    operation = _FlakyOperation(failures=10, error=DuplicateKeyError("중복"))

    with pytest.raises(DuplicateKeyError):
        retry.call(operation)
    assert operation.calls == 1


class _Collector:
    source = "linkareer"
    uses_collection_context = False

    def __init__(self):
        self.runs = 0
        self.outcome = None

    def run(self, mode: str = "today") -> list[dict]:
        from src.collectors.outcome import CollectionOutcome

        self.runs += 1
        items = [
            {
                "source": "linkareer",
                "activity_id": "1",
                "title": "제목",
                "detail_url": "https://example.com/1",
                "period_status": "ongoing",
            }
        ]
        self.outcome = CollectionOutcome(items=items, targets=1)
        return items


class _FlakyRaw:
    """raw 적재의 첫 시도만 끊기게 하는 저장소 대역."""

    def __init__(self, storage: MongoCrawlStorage, failures: int):
        self._storage = storage
        self._failures = failures

    def __getattr__(self, name):
        return getattr(self._storage, name)


def test_a_retried_store_collects_once_and_stays_idempotent(monkeypatch):
    db = mongomock.MongoClient()["test_retry_store"]
    collector = _Collector()
    monkeypatch.setattr(crawl_runner, "build_collectors", lambda: {"linkareer": collector})

    from src.infra import crawl_storage

    original = crawl_storage.RawRepository
    failures = {"left": 1}

    def flaky_repository(*args, **kwargs):
        if failures["left"]:
            failures["left"] -= 1
            raise AutoReconnect("끊김")
        return original(*args, **kwargs)

    monkeypatch.setattr(crawl_storage, "RawRepository", flaky_repository)

    summary = crawl_runner.run_source(MongoCrawlStorage(db), "linkareer")

    assert collector.runs == 1, "수집은 다시 돌리지 않는다"
    assert summary["status"] == "SUCCESS"
    assert summary["storage_retries"] == 1
    assert summary["raw_count"] == 1
    assert db["raw_linkareer"].count_documents({}) == 1
    assert db["raw_linkareer"].find_one()["version"] == 1


def test_a_partly_applied_batch_can_be_sent_again():
    """연결이 묶음 중간에 끊기면 앞 항목은 이미 들어가 있다. 다시 보내도 중복·버전 증가가 없어야 한다."""
    db = mongomock.MongoClient()["test_idempotent"]
    storage = MongoCrawlStorage(db)
    items = [{"source": "linkareer", "activity_id": str(i), "title": "제목"} for i in range(3)]

    storage.store_raw_items("linkareer", items[:1])
    storage.store_raw_items("linkareer", items)

    assert db["raw_linkareer"].count_documents({}) == 3
    assert {doc["version"] for doc in db["raw_linkareer"].find()} == {1}
    assert db["raw_linkareer_versions"].count_documents({}) == 0


def test_an_exhausted_store_ends_as_failed_without_collecting_again(monkeypatch):
    db = mongomock.MongoClient()["test_exhausted"]
    collector = _Collector()
    monkeypatch.setattr(crawl_runner, "build_collectors", lambda: {"linkareer": collector})

    from src.infra import crawl_storage

    def always_down(*args, **kwargs):
        raise ServerSelectionTimeoutError(f"No primary {URL}")

    monkeypatch.setattr(crawl_storage, "RawRepository", always_down)

    summary = crawl_runner.run_source(MongoCrawlStorage(db), "linkareer")

    assert summary["status"] == "FAILED"
    assert collector.runs == 1
    assert summary["storage_retries"] == 2
    assert FAKE_KEY not in summary["error"]


def test_one_source_failing_to_store_does_not_stop_the_others(monkeypatch):
    db = mongomock.MongoClient()["test_isolation"]
    monkeypatch.setattr(
        crawl_runner,
        "build_collectors",
        lambda: {"linkareer": _Collector(), "allcon": _Collector()},
    )

    from src.infra import crawl_storage

    original = crawl_storage.RawRepository

    def down_for_linkareer(database, source, **kwargs):
        if source == "linkareer":
            raise AutoReconnect("끊김")
        return original(database, source, **kwargs)

    monkeypatch.setattr(crawl_storage, "RawRepository", down_for_linkareer)

    summary = crawl_runner.run_all(MongoCrawlStorage(db))

    assert "linkareer" in summary["failures"]
    assert "allcon" in summary["results"]


# ---------------------------------------------------------------------------
# 진입점 — 결과 줄과 종료 코드
# ---------------------------------------------------------------------------
@pytest.fixture
def cli(monkeypatch):
    import scripts.run_collectors as module

    # 이 시험이 보는 것은 결과 줄과 종료 코드다. 실제 실행이 환경에 하는 일 — 저장소 접속과
    # `.env` 올리기 — 는 전부 막는다. 특히 `.env`는 올리면 되돌려지지 않아서 뒤에 도는 다른
    # 시험이 자기가 세우지 않은 설정(운영 자격증명)을 보게 된다.
    monkeypatch.setattr(module, "load_env_file", lambda: None)
    monkeypatch.setattr(module, "get_batch_db", lambda: object())
    monkeypatch.setattr(module, "ensure_indexes", lambda db=None: None)
    monkeypatch.setattr(module, "MongoCrawlStorage", lambda db, retry=None: object())
    return module


def _result_line(out: str) -> dict:
    lines = [line for line in out.splitlines() if line.startswith("[run_collectors] result ")]
    return json.loads(lines[-1].removeprefix("[run_collectors] result "))


def _summary(**fields) -> dict:
    return {
        "raw_count": 3,
        "common_count": 3,
        "status": "SUCCESS",
        "targets": 3,
        "failed": 0,
        "deferred": 0,
        "storage_retries": 0,
        "quality_issues": [],
    } | fields


def test_the_result_line_carries_the_contract(cli, monkeypatch, capsys):
    monkeypatch.setattr(cli, "run_source", lambda s, n: _summary(deferred=361, storage_retries=1))

    assert cli.main(["bokjiro"]) == 0

    assert _result_line(capsys.readouterr().out) == {
        "source": "bokjiro",
        "raw": 3,
        "common": 3,
        "status": "SUCCESS",
        "targets": 3,
        "failed": 0,
        "deferred": 361,
        "storage_retries": 1,
        "quality_issues": [],
    }


def test_partial_is_a_success_with_a_warning(cli, monkeypatch, capsys):
    monkeypatch.setattr(cli, "run_source", lambda s, n: _summary(status="PARTIAL", failed=1))

    assert cli.main(["allcon"]) == 0
    captured = capsys.readouterr()
    assert _result_line(captured.out)["status"] == "PARTIAL"
    assert "부분수집" in captured.err


def test_failed_exits_with_one_and_still_prints_the_result_line(cli, monkeypatch, capsys):
    monkeypatch.setattr(
        cli,
        "run_source",
        lambda s, n: _summary(status="FAILED", raw_count=0, failed=3, error="끊김"),
    )

    assert cli.main(["allcon"]) == 1
    assert _result_line(capsys.readouterr().out)["status"] == "FAILED"


def test_index_creation_is_retried_at_startup(cli, monkeypatch):
    operation = {"left": 1}

    def flaky_indexes(db=None):
        if operation["left"]:
            operation["left"] -= 1
            raise ServerSelectionTimeoutError("No primary")

    monkeypatch.setattr(cli, "ensure_indexes", flaky_indexes)
    monkeypatch.setattr(cli, "run_source", lambda s, n: _summary())

    assert cli.main(["allcon"]) == 0
    assert operation["left"] == 0


def test_index_creation_that_stays_down_fails_the_source_not_the_process(cli, monkeypatch, capsys):
    def down(db=None):
        raise ServerSelectionTimeoutError(f"No primary {URL}")

    monkeypatch.setattr(cli, "ensure_indexes", down)

    assert cli.main(["allcon"]) == 1
    captured = capsys.readouterr()
    assert FAKE_KEY not in captured.err
    assert FAKE_KEY not in captured.out


def test_an_exception_with_a_key_never_reaches_the_output(cli, monkeypatch, capsys):
    def boom(storage, source):
        raise _real_status_error()

    monkeypatch.setattr(cli, "run_source", boom)

    assert cli.main(["bokjiro"]) == 1
    captured = capsys.readouterr()
    assert FAKE_KEY not in captured.out
    assert FAKE_KEY not in captured.err


# ---------------------------------------------------------------------------
# 회차 기록
# ---------------------------------------------------------------------------
@pytest.fixture
def jobs():
    return CrawlJobRepository(mongomock.MongoClient()["test_jobs"])


def test_recording_a_round_twice_keeps_one_record(jobs):
    first = jobs.record_round("allcon", "run-1", "completed", {"raw": 1}, None)
    second = jobs.record_round("allcon", "run-1", "partial", {"raw": 2}, None)

    assert first == second
    doc = jobs.find_by_id(first)
    assert doc["status"] == "partial"
    assert doc["result"] == {"raw": 2}


def test_rounds_and_sources_stay_separate(jobs):
    ids = {
        jobs.record_round("allcon", "run-1", "completed", {}, None),
        jobs.record_round("allcon", "run-2", "completed", {}, None),
        jobs.record_round("saramin", "run-1", "completed", {}, None),
    }
    assert len(ids) == 3


def test_manual_jobs_without_a_round_are_not_unique():
    db = mongomock.MongoClient()["test_manual"]
    repository = CrawlJobRepository(db)

    assert repository.create("allcon") != repository.create("allcon")


def test_the_pipeline_record_command_uses_the_round_id(monkeypatch):
    import scripts.record_pipeline_run as module

    db = mongomock.MongoClient()["test_record"]
    monkeypatch.setattr(module, "get_batch_db", lambda: db)
    summary = {
        "round_id": "scheduled__2026",
        "sources": [
            {"source": "allcon", "exit_code": 0, "status": "PARTIAL", "failed": 1, "deferred": 0},
            {"source": "saramin", "exit_code": 1, "status": "FAILED"},
            {"source": "bokjiro", "exit_code": 0, "status": "SUCCESS", "deferred": 361},
        ],
    }

    assert module.record(summary) == module.record(summary)

    docs = {doc["source"]: doc for doc in db["crawl_jobs"].find()}
    assert len(docs) == 3
    assert docs["allcon"]["status"] == "partial"
    assert docs["allcon"]["result"]["failed"] == 1
    assert docs["saramin"]["status"] == "failed"
    assert docs["bokjiro"]["status"] == "completed"
    assert docs["bokjiro"]["result"]["deferred"] == 361


def test_a_non_text_round_id_is_refused(monkeypatch):
    import scripts.record_pipeline_run as module

    monkeypatch.setattr(module, "get_batch_db", lambda: mongomock.MongoClient()["x"])

    with pytest.raises(module.MalformedSummary):
        module.record({"round_id": 7, "sources": [{"source": "a", "exit_code": 0}]})


def test_partial_without_a_round_is_recorded_as_partial(monkeypatch):
    import scripts.record_pipeline_run as module

    db = mongomock.MongoClient()["test_record_plain"]
    monkeypatch.setattr(module, "get_batch_db", lambda: db)

    module.record({"sources": [{"source": "allcon", "exit_code": 0, "status": "PARTIAL"}]})

    assert db["crawl_jobs"].find_one()["status"] == "partial"


# ---------------------------------------------------------------------------
# 운영 조회와 수동 작업 상태
# ---------------------------------------------------------------------------
def test_failures_can_be_read_newest_first_and_by_source():
    db = mongomock.MongoClient()["test_failures"]
    repository = CollectionFailureRepository(db)
    repository.store("allcon", [{"native_id": "1", "kind": "transient", "reason": "a"}])
    repository.store("saramin", [{"native_id": "2", "kind": "permanent", "reason": "b"}])

    assert len(repository.find_recent(source=None, limit=10)) == 2
    assert [d["native_id"] for d in repository.find_recent(source="allcon", limit=10)] == ["1"]


def test_failure_records_expire_after_the_retention_period():
    db = mongomock.MongoClient()["test_failures_ttl"]
    CollectionFailureRepository(db)

    index = db["collection_failures"].index_information()["ttl_occurred_at"]
    assert index["expireAfterSeconds"] == 30 * 86400


def test_the_failures_endpoint(client, fake_db):
    CollectionFailureRepository(fake_db).store(
        "allcon", [{"native_id": "1", "kind": "permanent", "reason": "구조 변경"}]
    )

    response = client.get("/crawl-jobs/failures", params={"source": "allcon"})

    assert response.status_code == 200
    item = response.json()["items"][0]
    assert item["native_id"] == "1"
    assert item["kind"] == "permanent"
    assert "id" in item


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        ({"status": "SUCCESS"}, "completed"),
        ({"status": "PARTIAL"}, "partial"),
        ({"status": "FAILED", "error": "끊김"}, "failed"),
        ({"results": {"a": {"status": "SUCCESS"}}, "failures": {}}, "completed"),
        ({"results": {"a": {"status": "PARTIAL"}}, "failures": {}}, "partial"),
        ({"results": {"a": {"status": "SUCCESS"}}, "failures": {"b": "x"}}, "partial"),
    ],
)
def test_manual_jobs_record_the_collection_status(result, expected):
    from src.api.services.crawl_job_service import CrawlJobService

    repository = CrawlJobRepository(mongomock.MongoClient()["test_service"])
    runner = SimpleNamespace(
        known_sources=lambda: {"allcon"},
        run_source=lambda source: result,
        run_all=lambda: result,
    )
    service = CrawlJobService(runner, repository)
    target = "all" if "results" in result else "allcon"
    job = service.create_job(target)

    service.execute_job(str(job["_id"]))

    assert repository.find_by_id(str(job["_id"]))["status"] == expected


def test_backfill_fills_only_empty_summaries(monkeypatch):
    import scripts.backfill_bokjiro_summary as module

    db = mongomock.MongoClient()["test_backfill"]
    # `.env` 올리기를 막는다 — 올리면 되돌려지지 않아 뒤에 도는 시험이 그 설정을 물려받는다.
    monkeypatch.setattr(module, "load_env_file", lambda: None)
    monkeypatch.setattr(module, "get_batch_db", lambda: db)
    db["raw_bokjiro"].insert_many(
        [
            {"source_native_id": "a", "summary": "A 요약"},
            {"source_native_id": "b", "summary": "B 요약"},
            {"source_native_id": "c", "summary": None},
        ]
    )
    base = {"source": "bokjiro", "title": "t"}
    db["common_activities"].insert_many(
        [
            {**base, "source_native_id": "a", "summary": None},
            {**base, "source_native_id": "b", "summary": "이미 있음"},
            {**base, "source_native_id": "c", "summary": None},
        ]
    )

    assert module.main(["--dry-run"]) == 0
    assert db["common_activities"].find_one({"source_native_id": "a"})["summary"] is None

    assert module.main([]) == 0
    assert module.main([]) == 0  # 다시 돌려도 같다

    summaries = {d["source_native_id"]: d["summary"] for d in db["common_activities"].find()}
    assert summaries == {"a": "A 요약", "b": "이미 있음", "c": None}
