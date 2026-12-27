"""공개 캐시의 응답 동일성, 교체 순서, 장애와 운영자 변경을 검증한다."""

from unittest.mock import Mock

import pytest
from redis.exceptions import ConnectionError

from scripts import refresh_activity_cache
from scripts.orchestration.containers import CommandResult, ContainerSpec
from scripts.orchestration.containers import refresh_activity_cache as run_refresh
from src.infra.activity_cache import ActivityCache, invalidate
from src.infra.repositories.activity_repository import ActivityRepository
from src.shared.config import get_settings
from tests.api.test_activities import SAMPLE_ACTIVITY


@pytest.fixture
def cache(monkeypatch, fake_db):
    values = {}
    redis = Mock()
    redis.get.side_effect = values.get
    redis.set.side_effect = lambda name, value, ex: values.update({name: value})
    redis.exists.side_effect = lambda *keys: sum(key in values for key in keys)
    monkeypatch.setattr(get_settings(), "activity_redis_url", "redis://test")
    monkeypatch.setattr("src.api.deps.redis_client", lambda url: redis)
    monkeypatch.setattr(refresh_activity_cache, "redis_client", lambda url: redis)
    monkeypatch.setattr(refresh_activity_cache, "get_batch_db", lambda: fake_db)
    return redis


def test_prepared_pages_match_api(client, cache, monkeypatch):
    client.put("/activities", json=SAMPLE_ACTIVITY).raise_for_status()
    paths = [
        "/activities/home",
        "/activities/calendar",
        "/activities/search?main_category=CONTEST",
        "/activities?main_category=CONTEST&page_size=100",
        "/activities/browse",
        "/activities/browse?main_category=CONTEST",
        "/activities?page=1&page_size=100",
        "/activities?page_size=1",
        "/activities?category=contest&page_size=25",
        "/categories",
        "/activities",
        "/activities?main_category=CONTEST",
    ]
    expected = [client.get(url).json() for url in paths]
    cache.reset_mock()
    refresh_activity_cache.refresh()
    assert cache.set.call_count == 36
    with monkeypatch.context() as patch:
        for method in ("category_counts", "find_many", "find_many_cursor", "card_page"):
            patch.setattr(ActivityRepository, method, Mock(side_effect=AssertionError))
        assert [client.get(url).json() for url in paths] == expected
    for params in ("page=2", "page_size=2", "period_status=ongoing", "source=other"):
        client.get("/activities?" + params).raise_for_status()
    assert cache.set.call_count == 40
    for params in ("include_unpublished=true", "include_merged=true"):
        client.get("/activities?" + params).raise_for_status()
    assert cache.set.call_count == 40


def test_hide_during_outage(client, cache):
    created = client.put("/activities", json=SAMPLE_ACTIVITY).json()
    assert client.get("/activities").json()["total"] == 1
    old = cache.get.side_effect
    cache.get.side_effect = ConnectionError()
    client.patch(
        f"/activities/{created['id']}/publish-status", json={"publish_status": "HIDDEN"}
    ).raise_for_status()
    assert client.get("/activities").json()["total"] == 0
    cache.get.side_effect = old
    assert client.get("/activities").json()["total"] == 0


def test_refresh_failure_and_concurrent_change(cache, fake_db):
    store = ActivityCache(fake_db, cache)
    refresh_activity_cache.refresh()
    old = store._version()
    cache.set.side_effect = ConnectionError()
    with pytest.raises(ConnectionError):
        refresh_activity_cache.refresh()
    assert store._version() == old
    assert store.read("other", 60, lambda: {"x": 1}) == {"x": 1}
    cache.set.side_effect = lambda *args, **kwargs: invalidate(fake_db)
    cache.exists.side_effect = lambda *keys: len(keys)
    with pytest.raises(RuntimeError, match="버전 변경"):
        refresh_activity_cache.refresh()


def test_refresh_command():
    runner = Mock(return_value=CommandResult(exit_code=1, stdout="", stderr=""))
    with pytest.raises(RuntimeError):
        run_refresh(ContainerSpec("api", "400m", ".env"), trace_id="index-123", runner=runner)
    command = runner.call_args.args[0]
    assert "taco-cache" in command
    assert any(part.endswith("=index-123") for part in command)
    assert command[-3:] == ["python", "-m", "scripts.refresh_activity_cache"]


def test_new_round_switches_pages_together(client, cache, fake_db):
    refresh_activity_cache.refresh()
    before = client.get("/categories").json()
    repo = ActivityRepository(fake_db)
    activity_id = repo.upsert_one(SAMPLE_ACTIVITY)
    assert client.get("/categories").json() == before
    assert client.get("/activities").json()["total"] == 0

    cache.exists.side_effect = lambda *keys: len(keys) - 1
    with pytest.raises(RuntimeError, match="검증 실패"):
        refresh_activity_cache.refresh()
    assert client.get("/activities").json()["total"] == 0

    cache.exists.side_effect = lambda *keys: len(keys)
    refresh_activity_cache.refresh()
    assert client.get("/categories").json() != before
    assert client.get("/activities").json()["total"] == 1
    client.delete(f"/activities/{activity_id}").raise_for_status()
    assert client.get("/activities").json()["total"] == 0
    assert client.get("/categories").json() == before


def test_subcategory_order_does_not_split_cache(client, cache):
    codes = ["CONTEST_DESIGN", "CONTEST_AI_SOFTWARE"]
    for group in (codes, codes[::-1], codes + codes):
        client.get("/activities", params={"sub_categories": group}).raise_for_status()
    assert cache.set.call_count == 1
    assert cache.set.call_args.kwargs["ex"] == 21600


def test_card_visibility_and_pages(client, fake_db, cache):
    from datetime import UTC, datetime

    for i in range(6):
        client.put(
            "/activities", json={**SAMPLE_ACTIVITY, "source_native_id": str(i)}
        ).raise_for_status()
    col = fake_db.common_activities
    col.update_many(
        {},
        {
            "$set": {
                "last_seen_at": datetime(2025, 1, 1, tzinfo=UTC),
                "main_category": "CONTEST",
                "sub_categories": ["CONTEST_DESIGN"],
            }
        },
    )
    for i, patch in enumerate(
        [
            {"publish_status": "HIDDEN"},
            {"source_unavailable": True},
            {"merged_into": "x"},
            {"period_end": "2020-01-01"},
        ]
    ):
        col.update_one({"source_native_id": str(i)}, {"$set": patch})
    path = "/activities/browse?main_category=CONTEST&sub_categories=CONTEST_DESIGN&page_size=1"
    pages = [client.get(path + f"&page={i}").json() for i in (1, 2, 3)]
    assert [p["total"] for p in pages] == [2, 2, 2]
    assert [p["items"][0]["source_native_id"] for p in pages[:2]] == ["5", "4"]
    assert pages[2]["items"] == []
    assert client.get(path + "&include_expired=true").json()["total"] == 3
    assert client.get("/activities/home").json()["latest"]["total"] == 3
    assert client.get("/activities/browse?page=0").status_code == 422


def test_home_day_rollover(client, fake_db, cache, monkeypatch):
    from datetime import UTC, date, datetime

    for i in range(2):
        client.put(
            "/activities", json={**SAMPLE_ACTIVITY, "source_native_id": str(i)}
        ).raise_for_status()
        fake_db.common_activities.update_one(
            {"source_native_id": str(i)},
            {"$set": {"first_collected_at": datetime(2026, 1, 1, 14 + i, tzinfo=UTC)}},
        )
    for i in range(2):
        monkeypatch.setattr(
            "src.api.services.activity_service.today_kst", lambda i=i: date(2026, 1, 1 + i)
        )
        home = client.get("/activities/home").json()
        assert home["today"]["total"] == 1
        assert home["today"]["items"][0]["source_native_id"] == str(i)
        assert (
            client.get("/activities/browse?today_only=true&include_expired=true").json()["items"]
            == home["today"]["items"]
        )


def test_member_scores_are_versioned_by_profile_and_account(client, fake_db, cache):
    import base64
    import json
    import zlib

    from src.api.services.activity_service import ActivityService

    item = client.put("/activities", json={**SAMPLE_ACTIVITY, "category": "contest"}).json()["id"]
    service = ActivityService(ActivityRepository(fake_db), ActivityCache(fake_db, cache))
    matrix = {
        "ids": [item],
        "scores": {item: {"개발": 0.8, "디자인": 0.6}},
        "presets": ["개발", "디자인"],
    }
    refresh_activity_cache.refresh(
        base64.urlsafe_b64encode(zlib.compress(json.dumps(matrix).encode())).decode()
    )
    cache.reset_mock()
    for owner, revision in [("a", "1"), ("a", "1"), ("b", "1"), ("a", "2")]:
        data = service.member_candidates(owner, revision, ["개발"])
        assert data["similarities"] == {item: {"개발": 0.8}}
    assert cache.set.call_count == 3
    assert service.member_candidates("a", "3", ["디자인"])["similarities"] == {
        item: {"디자인": 0.6}
    }
    assert not service.member_candidates("a", "4", [])["similarities"]
    invalidate(fake_db)
    assert not service.member_candidates("a", "1", ["개발"])["prepared"]


def test_score_task_transfers_only_matrix_and_refreshes_on_error():
    from scripts.orchestration.indexing import ComposeTarget, RemoteHost, refresh_home

    target = ComposeTarget("/app", "compose.yml", "demo", (), "sync-worker", "sync")
    host = RemoteHost("", "", "")
    spec = ContainerSpec("api", "400m", ".env")
    for valid in (True, False):
        runner = Mock(
            side_effect=[
                CommandResult(0, "HOME_MATRIX=abc=" if valid else "invalid", ""),
                CommandResult(0, "", ""),
            ]
        )
        if valid:
            refresh_home(host, target, spec=spec, trace_id="index-123", runner=runner)
            assert "--matrix=abc=" in runner.call_args.args[0]
        else:
            with pytest.raises(RuntimeError):
                refresh_home(host, target, spec=spec, trace_id="index-123", runner=runner)
        assert "scripts.refresh_activity_cache" in runner.call_args.args[0]


def test_search_cache_filters_and_private_bypass(client, cache):
    endpoint = "/activities/search"
    for main in ("JOB", "JOB", "CONTEST"):
        client.get(endpoint, params={"main_category": main, "limit": 10}).raise_for_status()
    assert cache.set.call_count == 2
    client.get(endpoint + "?include_unpublished=true").raise_for_status()
    assert cache.set.call_count == 2
    assert client.get(endpoint + "?cursor=bad").status_code == 400
    assert cache.set.call_count == 2


def test_keyword_cards_are_literal_versioned_and_public_only(client, cache, fake_db):
    for i in range(3):
        client.put(
            "/activities", json={**SAMPLE_ACTIVITY, "source_native_id": str(i)}
        ).raise_for_status()
    col = fake_db.common_activities
    col.update_many({}, {"$set": {"title": "a.b", "period_status": "ongoing"}})
    col.update_one({"source_native_id": "1"}, {"$set": {"publish_status": "HIDDEN"}})
    col.update_one({"source_native_id": "2"}, {"$set": {"title": "axb"}})
    url = "/activities/browse?keyword=a.b&include_expired=true"
    assert client.get(url).json()["total"] == 1
    assert client.get(url).json()["total"] == 1
    assert cache.set.call_count == 1 and cache.set.call_args.kwargs["ex"] == 900
    assert client.get(url.replace("a.b", "axb")).json()["total"] == 1
    assert cache.set.call_count == 2
    invalidate(fake_db)
    assert client.get(url).json()["total"] == 1
    assert cache.set.call_count == 3
