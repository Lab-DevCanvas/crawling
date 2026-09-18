"""
SourceConfigService(src/api/services/source_config_service.py) 최소 테스트.

역할/범위: 소스 운영 규칙(collection_type 검증, "policy_status가 APPROVED가 아니면
enabled=true로 못 바꾼다")이 서비스 계층에서 실제로 지켜지는지 확인한다.
"""

import mongomock
import pytest

from src.api.services.source_config_service import SourceConfigService
from src.infra.repositories.source_config_repository import SourceConfigRepository
from src.shared.errors.source_config import (
    InvalidCollectionTypeError,
    PolicyNotApprovedError,
    SourceConfigNotFoundError,
)

SAMPLE_FIELDS = {
    "name": "서울청년정책",
    "collection_type": "API",
    "base_url": "https://example.go.kr",
    "schedule": "0 3,9 * * *",
    "rate_limit": 1.0,
}


@pytest.fixture
def service():
    db = mongomock.MongoClient()["test_source_config_service"]
    return SourceConfigService(SourceConfigRepository(db))


def test_upsert_rejects_invalid_collection_type(service):
    with pytest.raises(InvalidCollectionTypeError):
        service.upsert_source("x", {**SAMPLE_FIELDS, "collection_type": "FTP"})


def test_activate_requires_approved_policy(service):
    service.upsert_source("youthcenter", dict(SAMPLE_FIELDS))

    with pytest.raises(PolicyNotApprovedError):
        service.activate("youthcenter")  # 아직 PENDING


def test_activate_succeeds_after_policy_approved(service):
    service.upsert_source("youthcenter", dict(SAMPLE_FIELDS))
    service.update_policy_status("youthcenter", "APPROVED")

    doc = service.activate("youthcenter")
    assert doc["enabled"] is True


def test_deactivate_does_not_require_approval(service):
    """정책 승인 여부와 무관하게 언제든 비활성화(안전한 방향)는 가능하다."""
    service.upsert_source("youthcenter", dict(SAMPLE_FIELDS))
    doc = service.deactivate("youthcenter")
    assert doc["enabled"] is False


def test_activate_missing_source_raises_not_found(service):
    with pytest.raises(SourceConfigNotFoundError):
        service.activate("no-such-source")
