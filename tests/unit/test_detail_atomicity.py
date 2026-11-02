"""
항목 단위 원자 저장 — 상세까지 받은 항목만 저장하고, 못 받은 항목은 기록만 남긴다.

역할/범위: 수집기마다 같은 규칙을 지키는지 **등록된 소스 전체**를 돌며 본다. 새 수집기는 `fetches_detail`을
선언해야 하고, 참으로 선언했으면 아래 표에 항목을 더해야 한다 — 그러지 않으면 이 테스트가 실패한다.
"""

from __future__ import annotations

import inspect
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import mongomock
import pytest

from src.collectors import http as collector_http
from src.collectors.base import BaseCollector
from src.collectors.factory import _builders
from src.collectors.government_policy.bokjiro.bokjiro import BokjiroCollector
from src.collectors.housing.lh_apply import client as lh_client
from src.collectors.housing.lh_apply import parser as lh_parser
from src.collectors.job.jobkorea import client as jobkorea_client
from src.collectors.job.jobkorea import parser as jobkorea_parser
from src.collectors.outcome import (
    STATUS_FAILED,
    STATUS_PARTIAL,
    STATUS_SUCCESS,
    CollectionOutcome,
    CollectorContext,
    DetailTracker,
    FailedItem,
)
from src.core.services.collection import crawl_runner
from src.infra.crawl_storage import MongoCrawlStorage
from src.shared.errors.collection import (
    FailureKind,
    ItemDetailError,
    QuotaExhaustedError,
    SourceConfigError,
)

GOOD, BAD = "good-1", "bad-1"


def _all_collectors() -> dict[str, BaseCollector]:
    settings = SimpleNamespace(data_go_kr_service_key_decoding="k", youthcenter_api_key="k")
    return {source: build(settings) for source, build in _builders().items()}  # type: ignore[misc,arg-type]


def _listing(key: str) -> list[dict]:
    return [{key: GOOD, "period_status": "ongoing"}, {key: BAD, "period_status": "ongoing"}]


def _stub_method_collector(collector, monkeypatch, key: str) -> None:
    """목록과 상세를 메서드로 나눈 수집기. 목록 함수의 이름과 인자가 조금씩 달라 넉넉히 받는다."""
    list_method = "_fetch_list_all" if hasattr(collector, "_fetch_list_all") else "_fetch_list"
    monkeypatch.setattr(collector, list_method, lambda *a, **k: _listing(key))

    def fetch_detail(item: dict) -> dict:
        if item[key] == BAD:
            raise ItemDetailError(FailureKind.PERMANENT, "구조가 바뀌었다")
        return {"detail": True, "period_status": "ongoing"}

    monkeypatch.setattr(collector, "_fetch_detail", fetch_detail)


def _stub_lh(collector, monkeypatch) -> None:
    from src.collectors.housing.lh_apply import collector as lh_collector

    listed = [
        {"pan_id": pan_id, "menu_id": "m", "detail_params": {"panId": pan_id}}
        for pan_id in (GOOD, BAD)
    ]
    pages = [listed, []]
    monkeypatch.setattr(lh_client, "MENUS", {"m": "메뉴"})
    monkeypatch.setattr(lh_client, "fetch_list_raw", lambda m, page: page)
    monkeypatch.setattr(lh_parser, "parse_list", lambda page, **k: pages[page - 1])
    monkeypatch.setattr(lh_client, "detail_url", lambda m, params: "https://example.com")

    def fetch_detail_raw(menu_id: str, params: dict) -> str:
        if params["panId"] == BAD:
            raise ItemDetailError(FailureKind.TRANSIENT, "HTTP 500")
        return ""

    monkeypatch.setattr(lh_client, "fetch_detail_raw", fetch_detail_raw)
    monkeypatch.setattr(
        lh_parser, "parse_detail", lambda html: {"house_types": [], "attachments": []}
    )
    monkeypatch.setattr(lh_collector, "_MAX_PAGES", 2)


def _stub_jobkorea(collector, monkeypatch) -> None:
    entries = [
        {"job_id": job_id, "detail_url": f"https://example.com/{job_id}", "company": "c"}
        for job_id in (GOOD, BAD)
    ]
    monkeypatch.setattr(jobkorea_client, "fetch_day_raw", lambda date: "")
    monkeypatch.setattr(jobkorea_parser, "parse_day", lambda raw, url: entries)
    monkeypatch.setattr(collector._classification, "as_dict", dict)

    def fetch_detail_raw(url: str) -> str:
        if url.endswith(BAD):
            raise ItemDetailError(FailureKind.TRANSIENT, "HTTP 500")
        return ""

    monkeypatch.setattr(jobkorea_client, "fetch_detail_raw", fetch_detail_raw)
    monkeypatch.setattr(jobkorea_parser, "parse_detail", lambda html, table: {"title": "제목"})


#: 상세를 조회하는 소스 전체. `fetches_detail = True`인데 여기 없으면 아래 테스트가 실패한다.
DETAIL_SOURCES = {
    "bokjiro": ("service_id", lambda c, m: _stub_method_collector(c, m, "service_id")),
    "linkareer": ("activity_id", lambda c, m: _stub_method_collector(c, m, "activity_id")),
    "allcon": ("contest_id", lambda c, m: _stub_method_collector(c, m, "contest_id")),
    "campuspick": ("contest_id", lambda c, m: _stub_method_collector(c, m, "contest_id")),
    "campuspick_activity": (
        "activity_id",
        lambda c, m: _stub_method_collector(c, m, "activity_id"),
    ),
    "allforyoung": ("post_id", lambda c, m: _stub_method_collector(c, m, "post_id")),
    "lh_apply": ("pan_id", _stub_lh),
    "jobkorea": ("source_job_id", _stub_jobkorea),
}


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda seconds: None)


def test_every_collector_declares_whether_it_fetches_details():
    for source, collector in _all_collectors().items():
        assert "fetches_detail" in type(collector).__dict__, f"{source}가 선언하지 않았다"


def test_every_detail_collector_is_covered_by_the_table():
    declared = {s for s, c in _all_collectors().items() if c.fetches_detail}
    assert declared == set(DETAIL_SOURCES) | {"linkareer_activity"}


def test_a_collector_with_detail_code_cannot_declare_otherwise():
    """선언만 거짓으로 두면 위 표를 피해 갈 수 있으므로 코드에서 한 번 더 본다."""
    for source, collector in _all_collectors().items():
        code = inspect.getsource(inspect.getmodule(type(collector)))
        if "get_detail(" in code or "fetch_detail" in code:
            assert collector.fetches_detail, f"{source}는 상세를 조회하는데 거짓으로 선언했다"


@pytest.mark.parametrize("source", sorted(DETAIL_SOURCES))
def test_an_item_without_its_detail_is_excluded_and_recorded(source, monkeypatch):
    key, stub = DETAIL_SOURCES[source]
    collector = _all_collectors()[source]
    stub(collector, monkeypatch)

    items = collector.run()

    assert [item[key] for item in items] == [GOOD]
    outcome = collector.outcome
    assert [f.native_id for f in outcome.failed] == [BAD]
    assert outcome.targets == 2
    assert outcome.status == STATUS_PARTIAL


def test_linkareer_activity_excludes_and_records_too(monkeypatch):
    collector = _all_collectors()["linkareer_activity"]
    _stub_method_collector(collector, monkeypatch, "activity_id")

    items = collector.run()

    # 하위 목록 셋이 같은 표본을 돌려준다.
    assert {item["activity_id"] for item in items} == {GOOD}
    assert {f.native_id for f in collector.outcome.failed} == {BAD}


def test_a_failed_sub_list_is_not_silent(monkeypatch):
    """목록 하나가 통째로 빠진 회차가 성공으로 보이면 안 된다."""
    collector = _all_collectors()["linkareer_activity"]

    def fail(*args, **kwargs):
        raise httpx.ConnectError("끊김")

    monkeypatch.setattr(collector, "_fetch_list", fail)

    assert collector.run() == []
    assert collector.outcome.status == STATUS_FAILED
    assert all(f.native_id.startswith("list:") for f in collector.outcome.failed)


# ---------------------------------------------------------------------------
# 상태 판정
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("targets", "failed", "deferred", "expected"),
    [
        (0, 0, 0, STATUS_SUCCESS),
        (0, 0, 461, STATUS_SUCCESS),  # 한도 소진으로 대상이 없는 회차는 정상이다
        (100, 0, 361, STATUS_SUCCESS),  # 이연은 실패가 아니다
        (100, 1, 0, STATUS_PARTIAL),
        (100, 100, 0, STATUS_FAILED),
    ],
)
def test_status_is_judged_against_this_rounds_targets(targets, failed, deferred, expected):
    outcome = CollectionOutcome(
        targets=targets,
        deferred=deferred,
        failed=[FailedItem(str(i), FailureKind.PERMANENT, "x") for i in range(failed)],
    )
    assert outcome.status == expected


def test_quota_stops_the_calls_and_defers_the_rest():
    tracker = DetailTracker("x")
    calls: list[str] = []

    def fetch(item: dict) -> dict:
        calls.append(item["id"])
        if item["id"] == "b":
            raise QuotaExhaustedError("한도")
        return {"ok": True}

    complete = tracker.enrich([{"id": "a"}, {"id": "b"}, {"id": "c"}], lambda i: i["id"], fetch)

    assert [i["id"] for i in complete] == ["a"]
    assert calls == ["a", "b"]
    assert tracker.deferred == 2
    assert tracker.targets == 1
    assert tracker.failed == []
    assert tracker.quota_exhausted


def test_a_parse_error_is_an_item_failure_not_a_crash():
    tracker = DetailTracker("x")

    def fetch(item: dict) -> dict:
        raise KeyError("data")

    assert tracker.enrich([{"id": "a"}], lambda i: i["id"], fetch) == []
    assert tracker.failed[0].kind == FailureKind.PERMANENT


def test_a_config_error_ends_the_source():
    tracker = DetailTracker("x")

    def fetch(item: dict) -> dict:
        raise SourceConfigError("HTTP 401")

    with pytest.raises(SourceConfigError):
        tracker.enrich([{"id": "a"}, {"id": "b"}], lambda i: i["id"], fetch)


class _Countdown(BaseCollector):
    source = "countdown"
    fetches_detail = True
    retry_count = 3
    retry_delay = 0

    def __init__(self, error: Exception):
        self.error = error
        self.calls = 0

    def fetch_today(self) -> list[dict]:
        self.calls += 1
        raise self.error

    def fetch_all(self) -> list[dict]:
        return self.fetch_today()


@pytest.mark.parametrize(
    "error",
    [
        SourceConfigError("키 오류"),
        httpx.HTTPStatusError(
            "거절",
            request=httpx.Request("GET", "https://example.com"),
            response=httpx.Response(401, request=httpx.Request("GET", "https://example.com")),
        ),
    ],
)
def test_a_config_error_is_not_retried(error):
    collector = _Countdown(error)
    with pytest.raises(type(error)):
        collector.run()
    assert collector.calls == 1


def test_a_transient_error_is_retried():
    collector = _Countdown(httpx.ConnectError("끊김"))
    with pytest.raises(httpx.ConnectError):
        collector.run()
    assert collector.calls == 4


def test_a_retry_starts_counting_from_zero():
    """앞 시도의 실패가 남으면 성공한 재시도가 부분수집으로 기록된다."""

    class Flaky(BaseCollector):
        source = "flaky"
        fetches_detail = True
        retry_count = 1
        retry_delay = 0
        attempts = 0

        def fetch_today(self) -> list[dict]:
            self.attempts += 1
            if self.attempts == 1:
                self.details.record_failure("a", FailureKind.TRANSIENT, "x")
                raise httpx.ConnectError("끊김")
            return self.details.enrich([{"id": "a"}], lambda i: i["id"], lambda i: {"ok": True})

        def fetch_all(self) -> list[dict]:
            return self.fetch_today()

    collector = Flaky()
    assert len(collector.run()) == 1
    assert collector.outcome.status == STATUS_SUCCESS
    assert collector.outcome.failed == []


# ---------------------------------------------------------------------------
# 복지로 — 한도
# ---------------------------------------------------------------------------
def _response(status: int = 200, text: str = "", headers: dict | None = None) -> httpx.Response:
    return httpx.Response(
        status,
        text=text,
        headers=headers or {},
        request=httpx.Request("GET", "https://apis.data.go.kr/x"),
    )


DETAIL_OK = "<wantedDtl><resultCode>0</resultCode><tgtrDtlCn>대상</tgtrDtlCn></wantedDtl>"
GATEWAY_22 = (
    "<OpenAPI_ServiceResponse><cmmMsgHeader><errMsg>LIMITED</errMsg>"
    "<returnReasonCode>22</returnReasonCode></cmmMsgHeader></OpenAPI_ServiceResponse>"
)


def _listed(*ids: str) -> list[dict]:
    return [{"service_id": i, "title": i, "summary": f"{i} 요약"} for i in ids]


def _bokjiro(monkeypatch, ids: list[str], responses: list[httpx.Response], context=None):
    collector = BokjiroCollector(service_key="k")
    if context is not None:
        collector.prepare(context)
    monkeypatch.setattr(collector, "_fetch_list_all", lambda: _listed(*ids))
    calls: list[str] = []
    queue = list(responses)

    def get(url, *, source, params=None, **kwargs):
        calls.append(params["servId"])
        return queue.pop(0)

    monkeypatch.setattr(collector_http, "get", get)
    return collector, calls


def test_bokjiro_stops_when_the_header_says_nothing_is_left(monkeypatch):
    collector, calls = _bokjiro(
        monkeypatch,
        ["a", "b", "c"],
        [
            _response(text=DETAIL_OK, headers={"x-ratelimit-remaining": "1"}),
            _response(text=DETAIL_OK, headers={"x-ratelimit-remaining": "0"}),
        ],
    )

    items = collector.run()

    assert calls == ["a", "b"], "남은 한도가 0이면 다음 요청을 보내지 않는다"
    assert [i["service_id"] for i in items] == ["a", "b"]
    assert collector.outcome.deferred == 1
    assert collector.outcome.status == STATUS_SUCCESS
    assert collector.outcome.quota_exhausted


@pytest.mark.parametrize(
    "over_quota",
    [
        _response(429, text=GATEWAY_22),
        _response(text=GATEWAY_22),  # 한도 초과가 200 본문으로 오는 경우
    ],
)
def test_bokjiro_defers_on_over_quota_responses(monkeypatch, over_quota):
    collector, calls = _bokjiro(monkeypatch, ["a", "b"], [over_quota])

    assert collector.run() == []
    assert calls == ["a"]
    assert collector.outcome.deferred == 2
    assert collector.outcome.failed == []
    assert collector.outcome.status == STATUS_SUCCESS


def test_bokjiro_collects_never_seen_first_then_oldest(monkeypatch):
    now = datetime(2026, 11, 1, tzinfo=UTC)
    context = CollectorContext(
        last_collected={"old": now - timedelta(days=5), "recent": now},
        quota_exhausted_today=False,
    )
    collector, calls = _bokjiro(
        monkeypatch,
        ["recent", "old", "new"],
        [_response(text=DETAIL_OK) for _ in range(3)],
        context,
    )

    collector.run()

    assert calls == ["new", "old", "recent"]


def test_bokjiro_makes_no_request_after_the_quota_is_spent_today(monkeypatch):
    context = CollectorContext(
        last_collected={"a": datetime(2026, 11, 1, tzinfo=UTC)}, quota_exhausted_today=True
    )
    collector = BokjiroCollector(service_key="k")
    collector.prepare(context)

    def forbidden(*args, **kwargs):
        pytest.fail("한도를 다 쓴 날에는 요청을 보내지 않는다")

    monkeypatch.setattr(collector_http, "get", forbidden)

    assert collector.run() == []
    assert collector.outcome.status == STATUS_SUCCESS
    assert collector.outcome.targets == 0
    assert collector.outcome.deferred == 1


def test_bokjiro_reports_key_problems_as_config_errors():
    bad_key = (
        "<OpenAPI_ServiceResponse><cmmMsgHeader><errMsg>NOT_REGISTERED</errMsg>"
        "<returnReasonCode>30</returnReasonCode></cmmMsgHeader></OpenAPI_ServiceResponse>"
    )
    with pytest.raises(SourceConfigError):
        BokjiroCollector._parse_detail(bad_key)


# ---------------------------------------------------------------------------
# 저장까지 — 실제 저장소 경로
# ---------------------------------------------------------------------------
@pytest.fixture
def db():
    return mongomock.MongoClient()["test_atomicity"]


def _run_bokjiro(db, monkeypatch, responses: list[httpx.Response], ids: list[str]) -> dict:
    collector = BokjiroCollector(service_key="k")
    monkeypatch.setattr(collector, "_fetch_list_all", lambda: _listed(*ids))
    queue = list(responses)
    monkeypatch.setattr(collector_http, "get", lambda url, **kwargs: queue.pop(0))
    monkeypatch.setattr(crawl_runner, "build_collectors", lambda: {"bokjiro": collector})
    return crawl_runner.run_source(MongoCrawlStorage(db), "bokjiro")


def test_an_item_that_loses_its_detail_keeps_its_document_untouched(db, monkeypatch):
    """예전에는 상세 실패 회차가 summary를 null로 덮고 버전을 올렸다."""
    first = _run_bokjiro(db, monkeypatch, [_response(text=DETAIL_OK)], ["a"])
    assert first["status"] == STATUS_SUCCESS
    raw_before = db["raw_bokjiro"].find_one({"service_id": "a"})
    common_before = db["common_activities"].find_one({"source_native_id": "a"})

    second = _run_bokjiro(db, monkeypatch, [_response(404, text="없음")], ["a"])

    assert second["status"] == STATUS_FAILED
    assert db["raw_bokjiro"].find_one({"service_id": "a"}) == raw_before
    assert db["common_activities"].find_one({"source_native_id": "a"}) == common_before
    assert db["raw_bokjiro_versions"].count_documents({}) == 0
    assert db["collection_failures"].count_documents({"native_id": "a"}) == 1


def test_recollecting_the_same_content_does_not_bump_the_version(db, monkeypatch):
    for _ in range(3):
        _run_bokjiro(db, monkeypatch, [_response(text=DETAIL_OK)], ["a"])

    assert db["raw_bokjiro"].find_one({"service_id": "a"})["version"] == 1
    assert db["raw_bokjiro_versions"].count_documents({}) == 0


def test_alternating_quota_exhaustion_cannot_flip_the_version(db, monkeypatch):
    """한 회차는 상세 포함, 다음 회차는 목록만 — 이 반복이 버전 8천 건을 만들었다."""
    for responses in (
        [_response(text=DETAIL_OK)],
        [_response(429, text=GATEWAY_22)],
        [_response(text=DETAIL_OK)],
        [_response(429, text=GATEWAY_22)],
    ):
        _run_bokjiro(db, monkeypatch, responses, ["a"])

    assert db["raw_bokjiro"].find_one({"service_id": "a"})["version"] == 1
    assert db["raw_bokjiro_versions"].count_documents({}) == 0
    assert db["common_activities"].find_one({"source_native_id": "a"})["summary"] == "a 요약"


def test_the_quota_marker_silences_the_next_round(db, monkeypatch):
    spent = _response(text=DETAIL_OK, headers={"x-ratelimit-remaining": "0"})
    _run_bokjiro(db, monkeypatch, [spent], ["a", "b"])

    def forbidden(*args, **kwargs):
        pytest.fail("한도를 다 쓴 날의 다음 회차는 요청을 보내지 않는다")

    collector = BokjiroCollector(service_key="k")
    monkeypatch.setattr(collector_http, "get", forbidden)
    monkeypatch.setattr(crawl_runner, "build_collectors", lambda: {"bokjiro": collector})

    second = crawl_runner.run_source(MongoCrawlStorage(db), "bokjiro")

    assert second["status"] == STATUS_SUCCESS
    assert second["targets"] == 0
    assert second["deferred"] == 1


def test_a_changed_item_loses_fields_it_no_longer_has(db):
    from src.infra.repositories.raw_repository import RawRepository

    repository = RawRepository(db, "bokjiro")
    repository.upsert_one({"service_id": "a", "title": "제목", "old_field": "옛값"})
    repository.upsert_one({"service_id": "a", "title": "제목"})

    current = db["raw_bokjiro"].find_one({"service_id": "a"})
    assert "old_field" not in current
    assert current["version"] == 2
    assert db["raw_bokjiro_versions"].find_one({"service_id": "a"})["old_field"] == "옛값"
