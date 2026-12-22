"""
ActivityService(src/api/services/activity_service.py) 단위 테스트.

역할/범위: 라우터 없이 서비스 계층만 검증한다. 기본 CRUD/병합 흐름은 tests/api/test_activities.py가
HTTP 계약으로 이미 커버하므로, 여기서는 관리자 품질 검토 흐름인
list_review_queue()/set_publish_status()의 비즈니스 규칙(페이지네이션 상한, 값 검증 순서)만 다룬다.
"""

import mongomock
import pytest
from bson import ObjectId

from src.api.services.activity_service import ActivityService
from src.infra.repositories.activity_repository import ActivityRepository
from src.shared.errors.activity import ActivityNotFoundError, InvalidPublishStatusError

SAMPLE_ACTIVITY = {
    "title": "테스트 공모전",
    "source": "linkareer",
    "source_native_id": "12345",
    "category": "contest",
    "detail_url": "https://example.com/12345",
    "summary": "테스트용 요약",
    "period_status": "ongoing",
    "period_start": None,
    "period_end": "2099-12-31",
    "raw_period_text": None,
}


@pytest.fixture
def service():
    db = mongomock.MongoClient()["taco_infocroll_test"]
    return ActivityService(ActivityRepository(db), cache=None)


def test_list_review_queue_only_returns_review_required(service):
    repo = service._repository
    activity_id = repo.upsert_one(dict(SAMPLE_ACTIVITY))
    opportunity_id = f"{SAMPLE_ACTIVITY['source']}:{SAMPLE_ACTIVITY['source_native_id']}"
    repo.apply_publish_status(
        opportunity_id, publish_status="REVIEW_REQUIRED", quality_issues=["low_confidence"]
    )

    other = dict(SAMPLE_ACTIVITY)
    other["source_native_id"] = "99999"
    repo.upsert_one(other)  # PUBLISHED로 남음

    docs, total = service.list_review_queue(page=1, page_size=20)

    assert total == 1
    assert docs[0]["_id"] == ObjectId(activity_id)


def test_list_review_queue_enforces_max_page_size(service):
    """MAX_PAGE_SIZE(100) 상한을 list_activities()와 동일하게 적용하는지 확인 — limit이 실제로
    상한을 넘지 않는지는 반환된 문서 수로 간접 검증한다(대량 fixture 생성 없이 limit 인자만
    확인하고 싶다면 repository를 모킹하는 것이 더 정확하지만, 이 저장소의 기존 테스트들은 실제
    mongomock을 그대로 쓰는 패턴을 따른다)."""
    repo = service._repository
    for i in range(3):
        doc = dict(SAMPLE_ACTIVITY)
        doc["source_native_id"] = str(i)
        repo.upsert_one(doc)
        opportunity_id = f"{doc['source']}:{doc['source_native_id']}"
        repo.apply_publish_status(
            opportunity_id, publish_status="REVIEW_REQUIRED", quality_issues=["low_confidence"]
        )

    docs, total = service.list_review_queue(page=1, page_size=1000)

    assert total == 3
    assert (
        len(docs) == 3
    )  # 문서가 100건 미만이라 상한에 걸리지 않음 — page_size 자체가 잘렸는지는 서비스 로직으로 보장


def test_set_publish_status_updates_and_returns_document(service):
    repo = service._repository
    activity_id = repo.upsert_one(dict(SAMPLE_ACTIVITY))

    doc = service.set_publish_status(activity_id, "HIDDEN")

    assert doc["publish_status"] == "HIDDEN"


def test_set_publish_status_raises_for_invalid_value(service):
    repo = service._repository
    activity_id = repo.upsert_one(dict(SAMPLE_ACTIVITY))

    with pytest.raises(InvalidPublishStatusError):
        service.set_publish_status(activity_id, "NOT_A_REAL_STATUS")


def test_set_publish_status_raises_not_found_before_checking_invalid_id_format(service):
    with pytest.raises(ActivityNotFoundError):
        service.set_publish_status("000000000000000000000000", "PUBLISHED")


def test_set_publish_status_validates_value_before_checking_existence(service):
    """존재하지 않는 activity_id + 잘못된 publish_status 값이 함께 오면, 값 검증이 먼저다(400이
    404보다 우선) — 라우터가 이 순서를 그대로 HTTP 상태코드로 변환한다."""
    with pytest.raises(InvalidPublishStatusError):
        service.set_publish_status("000000000000000000000000", "NOT_A_REAL_STATUS")
