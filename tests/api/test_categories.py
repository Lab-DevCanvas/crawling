"""탐색 분류의 수집·백필·공개 집계와 두 조회 경로의 필터를 검증한다."""

import pytest

from scripts import backfill_categories
from src.core.services.collection.schema_mapping import normalize_item
from src.core.services.collection.taxonomy import classify
from src.infra.repositories.activity_repository import ActivityRepository
from tests.api.test_activities import SAMPLE_ACTIVITY


@pytest.mark.parametrize(
    ("category", "title", "raw", "expected"),
    [
        ("activity", "개발 동아리", {"sub_category": "club"}, "ACTIVITY_CLUB"),
        ("activity", "데이터 부트캠프", {"sub_category": "education"}, "EDUCATION_TECH"),
        ("activity", "채용연계형 교육", {}, "JOB_TRAINING"),
        ("activity", "대학생 장학생 모집", {}, "POLICY_SCHOLARSHIP"),
        ("activity", "해커톤", {}, "CONTEST_AI_SOFTWARE"),
        ("activity", "교육 봉사단", {}, "ACTIVITY_VOLUNTEER"),
        ("job", "개발자 모집", {"experience": "경력 무관"}, "JOB_RECRUIT"),
        ("youth-policy", "청년 사업", {"category_medium": "금융지원"}, "POLICY_FINANCE"),
        ("youth-policy", "예비창업패키지", {}, "STARTUP_EARLY"),
        ("housing", "입주자 모집", {}, "POLICY_HOUSING"),
    ],
)
def test_rules(category, title, raw, expected):
    result = classify({"category": category, "title": title}, raw)
    assert expected in result["sub_categories"]
    assert result["main_category"] == expected.split("_")[0]


def test_public_categories(client, fake_db):
    for i, title in enumerate(["지역사회 AI 해커톤", "사진 공모전", "미정", "아이디어", "웹툰"]):
        client.put(
            "/activities", json={**SAMPLE_ACTIVITY, "source_native_id": str(i), "title": title}
        ).raise_for_status()
    col = fake_db.common_activities
    col.update_one({"source_native_id": "3"}, {"$set": {"publish_status": "HIDDEN"}})
    col.update_one({"source_native_id": "4"}, {"$set": {"merged_into": "other"}})
    groups = client.get("/categories").json()["items"]
    assert len(groups) == 6 and sum(len(g["sub_categories"]) for g in groups) == 45
    contest = next(g for g in groups if g["code"] == "CONTEST")
    assert contest["count"] == 3
    assert sum(s["count"] for s in contest["sub_categories"]) == 3
    for url in ("/activities", "/activities/search"):
        params = {
            "category": "contest",
            "main_category": "CONTEST",
            "sub_categories": ["CONTEST_DESIGN", "CONTEST_AI_SOFTWARE"],
        }
        rows = client.get(url, params=params).json()["items"]
        assert {r["source_native_id"] for r in rows} == {"0", "1"}
        assert client.get(url, params={**params, "main_category": "JOB"}).json()["items"] == []
        assert client.get(url, params={"sub_categories": "UNKNOWN"}).status_code == 422


def test_backfill(fake_db, monkeypatch):
    raw = {"activity_id": 123, "sub_category": "club", "title": "함께해요"}
    doc = normalize_item("linkareer_activity", raw)
    assert doc["sub_categories"] == ["ACTIVITY_CLUB"]
    repo = ActivityRepository(fake_db)
    repo.upsert_one(doc)
    fake_db.raw_linkareer_activity.insert_one({**raw, "source_native_id": "123"})
    col = fake_db.common_activities
    col.update_one({}, {"$unset": {"main_category": "", "sub_categories": ""}})
    before = col.find_one()
    monkeypatch.setattr(backfill_categories, "load_env_file", lambda: None)
    monkeypatch.setattr(backfill_categories, "get_batch_db", lambda: fake_db)
    assert backfill_categories.main([]) == 0
    assert col.find_one() == before
    assert backfill_categories.main(["--apply"]) == 0
    assert col.find_one() == {
        **before,
        "main_category": "ACTIVITY",
        "sub_categories": ["ACTIVITY_CLUB"],
    }
    assert not repo.backfill_categories(apply=True, limit=0).get("changed")
