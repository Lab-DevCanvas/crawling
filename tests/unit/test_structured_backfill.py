"""기존 문서 보충이 빈 값만 채우고, 다시 실행해도 같은 결과인지 검증한다."""

import mongomock

from src.core.services.collection.schema_mapping import normalize_item
from src.core.services.collection.structured_backfill import backfill_structured_fields
from src.infra.repositories.activity_repository import ActivityRepository
from src.infra.repositories.raw_repository import RawRepository

_NEW_FIELDS = (
    "organization",
    "application",
    "benefits",
    "regions",
    "tags",
    "eligibility_rule",
    "eligibility_confidence",
)


def _database(source: str, item: dict, **stored):
    """구조화 필드가 생기기 전에 저장된 문서를 만든다."""
    database = mongomock.MongoClient()["structured_backfill"]
    raw, activities = RawRepository(database, source), ActivityRepository(database)
    raw.upsert_one(item)
    activities.upsert_one(normalize_item(source, item))
    database.common_activities.update_one({}, {"$unset": dict.fromkeys(_NEW_FIELDS, "")})
    if stored:
        database.common_activities.update_one({}, {"$set": stored})
    return database, raw, activities


def _run(source, raw, activities, *, dry_run=False):
    return backfill_structured_fields(
        source,
        raw.detail_candidates(after="", limit=100),
        activities,
        dry_run=dry_run,
        report=lambda row: None,
    )


_APPLYHOME = {
    "source": "applyhome",
    "pblanc_no": "2026000498",
    "title": "천안 아이파크",
    "region": "충남",
    "constructor": "현대산업개발",
    "detail_url": None,
}


def test_preview_changes_nothing_and_apply_fills_only_empty_fields():
    database, raw, activities = _database("applyhome", _APPLYHOME, detail_url=None, tags=["기존"])
    before = database.common_activities.find_one()

    assert _run("applyhome", raw, activities, dry_run=True)["would_fill"] == 1
    assert database.common_activities.find_one() == before

    assert _run("applyhome", raw, activities)["filled"] == 1
    after = database.common_activities.find_one()
    assert after["organization"]["name"] == "현대산업개발"
    assert after["regions"] == ["CHUNGNAM"]
    assert after["detail_url"].endswith("pblancNo=2026000498")
    assert after["tags"] == ["기존"]
    assert after["last_seen_at"] == before["last_seen_at"]

    assert _run("applyhome", raw, activities)["unchanged"] == 1


def test_summary_holding_the_organization_name_is_replaced():
    item = {
        "source": "campuspick_activity",
        "activity_id": "1",
        "title": "서포터즈",
        "organization": "어떤 회사",
        "detail_text": None,
    }
    database, raw, activities = _database("campuspick_activity", item, summary="어떤 회사")
    _run("campuspick_activity", raw, activities)
    assert database.common_activities.find_one()["summary"] is None


def test_empty_summary_is_filled_after_the_body_is_recovered():
    item = {
        "source": "linkareer_activity",
        "activity_id": "1",
        "title": "서포터즈",
        "organization": "어떤 회사",
        "detail_text": "활동 안내 본문",
    }
    database, raw, activities = _database("linkareer_activity", item, summary=None)
    _run("linkareer_activity", raw, activities)
    assert database.common_activities.find_one()["summary"] == "활동 안내 본문"

    database.common_activities.update_one({}, {"$set": {"summary": "이미 있는 요약"}})
    _run("linkareer_activity", raw, activities)
    assert database.common_activities.find_one()["summary"] == "이미 있는 요약"


def test_missing_common_document_is_counted_not_created():
    database, raw, activities = _database("applyhome", _APPLYHOME)
    database.common_activities.delete_many({})
    assert _run("applyhome", raw, activities)["common_missing"] == 1
    assert database.common_activities.count_documents({}) == 0
