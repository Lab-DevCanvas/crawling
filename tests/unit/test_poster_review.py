"""포스터 교차 판독의 근거, 동시 변경, 재실행과 비용 경계를 검증한다."""

from hashlib import sha256
from unittest.mock import Mock

import mongomock
import pytest

from scripts.audit_posters import audit
from src.core.services.collection.poster_review import correct_poster
from src.infra.repositories.activity_repository import ActivityRepository

BODY = "박무 캠페인\n" + "문화 체험 안내입니다. " * 10
CLEAN = BODY.replace("박무", "방문")


def test_two_votes_and_evidence():
    assert correct_poster(BODY, CLEAN, CLEAN, "문화") == CLEAN
    assert correct_poster(BODY, CLEAN, BODY, "문화") == BODY
    assert correct_poster("맞춤형", "맛춤형", "맛춤형", "문화") == "맞춤형"
    assert correct_poster("혁 신 교 류", "혁신교류", "혁신교류", "혁신교류") == "혁신교류"
    assert correct_poster("연신교류", "혁신교류", "혁신교류", "혁신교류") == "혁신교류"
    for line in ("박무 캠페인 5월", "마감 박무 캠페인", "지원금 박무 캠페인"):
        assert correct_poster(line, CLEAN, CLEAN, "문화") == line


@pytest.fixture
def db():
    db = mongomock.MongoClient().db
    db.poster_ocr.insert_one({"_id": sha256(b"image").hexdigest(), "text": BODY.strip()})
    db.raw_saramin.insert_one(dict(source_native_id="1", body_image_urls=["https://poster"]))
    db.common_activities.insert_one(
        dict(
            source="saramin",
            source_native_id="1",
            title="문화",
            collected_content={"description": BODY.strip()},
            summary=BODY.strip(),
        )
    )
    return db


def test_correct_and_replay(db):
    read = Mock(return_value=(CLEAN, CLEAN))
    assert audit(db, read, lambda _: b"image") == {"corrected": 1}
    assert audit(db, read, lambda _: b"image") == {}
    assert read.call_count == 1
    item = db.common_activities.find_one()
    assert item["summary"] == item["collected_content"]["description"] == CLEAN.strip()
    assert db.poster_ocr.find_one()["text"] == BODY.strip()
    assert db.poster_audits.find_one()["status"] == "corrected"


def test_not_same_image(db):
    read = Mock()
    assert audit(db, read, lambda _: b"new") == {"unavailable": 1}
    assert audit(db, read, lambda _: b"image") == {}
    read.assert_not_called()


def test_multiple_and_custom_summary(db):
    db.poster_ocr.insert_one({"_id": sha256(b"second").hexdigest(), "text": "그대로"})
    db.raw_saramin.update_one({}, {"$push": {"body_image_urls": "second"}})
    db.common_activities.update_one(
        {},
        {
            "$set": {
                "summary": "별도 요약",
                "collected_content.description": BODY.strip() + "\n그대로",
            }
        },
    )
    read = Mock(side_effect=[(CLEAN, CLEAN), ("그대로", "그대로")])
    assert audit(db, read, lambda url: b"second" if url == "second" else b"image") == {
        "corrected": 1
    }
    doc = db.common_activities.find_one()
    assert doc["summary"] == "별도 요약"
    assert doc["collected_content"]["description"] == CLEAN.strip() + "\n그대로"


def test_reject_concurrent_change(db):
    old = db.common_activities.find_one()
    db.common_activities.update_one({}, {"$set": {"summary": "신규 요약"}})
    assert not ActivityRepository(db).apply_poster_review(old, CLEAN)
    assert db.common_activities.find_one()["summary"] == "신규 요약"
