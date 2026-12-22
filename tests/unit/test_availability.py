"""원문 판정·일시 오류·복구·관리자 상태 보존과 공개 조회를 검증한다."""

import mongomock
import pytest

from src.api.services.activity_service import ActivityService
from src.collectors.availability import classify, probe
from src.core.services.search_policy import document_version
from src.infra.repositories.activity_repository import ActivityRepository
from src.shared.errors.activity import ActivityNotFoundError


@pytest.mark.parametrize(
    "code,url,result",
    [
        (301, "/", "home"),
        (302, "https://linkareer.com/", "home"),
        (302, "/login", "unknown"),
        (301, "/activity/34", "unknown"),
        (302, "https://elsewhere.com/", "unknown"),
        (500, "", "unknown"),
        (403, "", "unknown"),
        (429, "", "unknown"),
        (404, "", "gone"),
        (410, "", "gone"),
    ],
)
def test_redirects(code, url, result):
    assert classify("linkareer", "12", code, url, "") == result


def test_html():
    assert (
        classify("allcon", "1", 200, "", "<title>오류안내</title>게시물이 존재하지 않습니다.")
        == "deleted"
    )
    assert classify("allcon", "1", 200, "", '<div id="contest_body"></div>') == "live"
    assert classify("linkareer", "1", 200, "", "blocked") == "unknown"
    assert probe("linkareer", "../") == "unknown"


def test_hide_restore():
    db = mongomock.MongoClient().test
    repo = ActivityRepository(db)
    svc = ActivityService(repo, cache=None)
    item = {
        "source": "linkareer",
        "source_native_id": "1",
        "title": "공모전",
        "period_end": "2026-12-25",
        "detail_url": "https://linkareer.com/activity/1",
    }
    key = repo.upsert_one(item)

    def read():
        return repo.find_by_id(key)

    first = read()
    assert repo.record_availability(first, "home", 1000) == "checked"
    assert document_version(first) == document_version(read())
    assert repo.record_availability(first, "home", 1700) == "stale"
    assert repo.record_availability(read(), "home", 1100) == "early"
    assert repo.record_availability(read(), "unknown", 1700) == "checked"
    assert repo.record_availability(read(), "home", 2300) == "checked"
    assert repo.record_availability(read(), "home", 2900) == "hidden"
    assert repo.find_many()[1] == 0
    assert repo.find_many_cursor(limit=5)[0] == []
    assert repo.find_many(include_unpublished=True)[1] == 1
    with pytest.raises(ActivityNotFoundError):
        svc.get_activity(key)
    assert repo.availability_candidates("linkareer", "2026-12-15", 4000)[0]["source_unavailable"]
    assert repo.record_availability(read(), "unknown", 3000) == "checked"
    assert repo.record_availability(read(), "live", 4000) == "restored"
    assert svc.get_activity(key)["period_end"] == "2026-12-25"
    repo.set_publish_status(key, publish_status="HIDDEN")
    repo.record_availability(read(), "home", 5000)
    repo.record_availability(read(), "home", 5700)
    repo.upsert_one(item)
    assert not read().get("source_unavailable")
    assert read()["publish_status"] == "HIDDEN"


def test_job_checks_after_success(monkeypatch):
    import time

    from scripts import run_collectors
    from src.collectors import availability

    db = mongomock.MongoClient().test
    repo = ActivityRepository(db)
    key = repo.upsert_one({"source": "allcon", "source_native_id": "5", "title": "test"})
    monkeypatch.setattr(run_collectors, "get_batch_db", lambda: db)
    monkeypatch.setattr(availability, "probe", lambda s, k: "deleted")
    monkeypatch.setattr(time, "sleep", lambda x: None)
    run_collectors._check_sources("allcon")
    assert repo.find_by_id(key)["source_check"]["signal"] == "deleted"


def test_probe(monkeypatch):
    from unittest.mock import Mock

    from src.collectors import availability

    response = Mock(status_code=301, headers={"location": "/"}, text="")
    call = Mock(return_value=response)
    monkeypatch.setattr(availability.http, "get", call)
    assert probe("linkareer_activity", "123") == "home"
    assert not call.call_args.kwargs["follow_redirects"]
    call.side_effect = TimeoutError()
    assert probe("linkareer", "123") == "unknown"


@pytest.mark.parametrize(
    "source,url",
    [
        ("saramin", "https://www.saramin.co.kr/zf_user/jobs/view?rec_idx=123"),
        ("campuspick", "https://www.campuspick.com/contest/view?id=123"),
        ("campuspick_activity", "https://www.campuspick.com/activity/view?id=123"),
        ("allforyoung", "https://www.allforyoung.com/posts/123"),
    ],
)
def test_canonical_identity(source, url):
    page = f'<link rel="canonical" href="{url}">'
    assert classify(source, "123", 200, "", page) == "live"
    assert classify(source, "12", 200, "", page) == "unknown"
    assert classify(source, "123", 302, "/recruit/inspection-view", "") == "unknown"
    assert classify(source, "123", 404, "", "") == "gone"


def test_job_identity():
    import json

    data = json.dumps({"queries": [{"queryKey": ["JOBS", 123], "state": {"data": {"id": 123}}}]})
    page = f"<script>self.__next_f.push([1,{json.dumps(data)}])</script>"
    assert classify("jobkorea", "123", 200, "", page) == "live"
    assert classify("jobkorea", "12", 200, "", page) == "unknown"
