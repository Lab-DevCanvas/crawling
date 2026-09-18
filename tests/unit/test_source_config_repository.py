"""
SourceConfigRepository(src/infra/repositories/source_config_repository.py) 최소 테스트.

역할/범위: 등록/수정(upsert)의 기본값(policy_status=PENDING, enabled=False)과 정책승인/활성화
전용 메서드, 그리고 crawl_runner가 실제로 쓰는 is_enabled()의 "레코드 없으면 True" 안전 기본값
동작을 확인한다.
"""

import mongomock
import pytest

from src.core.types.persistence.source_config import SourceConfig
from src.infra.repositories.source_config_repository import SourceConfigRepository

SAMPLE_FIELDS = {
    "name": "서울청년정책",
    "collection_type": "API",
    "base_url": "https://example.go.kr",
    "schedule": "0 3,9 * * *",
    "rate_limit": 1.0,
}


@pytest.fixture
def db():
    return mongomock.MongoClient()["test_source_config_repository"]


def test_upsert_creates_with_pending_policy_and_disabled(db):
    repo = SourceConfigRepository(db)
    doc = repo.upsert("youthcenter", dict(SAMPLE_FIELDS))

    assert doc["source_id"] == "youthcenter"
    assert doc["policy_status"] == "PENDING"
    assert doc["enabled"] is False
    assert doc["created_at"] is not None


def test_upsert_twice_updates_fields_without_resetting_policy(db):
    repo = SourceConfigRepository(db)
    repo.upsert("youthcenter", dict(SAMPLE_FIELDS))
    repo.set_policy_status("youthcenter", "APPROVED")

    updated = repo.upsert("youthcenter", {**SAMPLE_FIELDS, "rate_limit": 2.0})

    assert updated["rate_limit"] == 2.0
    assert updated["policy_status"] == "APPROVED"  # upsert가 정책 상태를 건드리지 않음


def test_is_enabled_defaults_true_when_no_record(db):
    """레코드가 아예 없는 소스(운영자가 아직 관리 시작 안 함)는 True — 기존 11개 운영 소스가
    이 컬렉션 도입만으로 갑자기 멈추면 안 된다."""
    repo = SourceConfigRepository(db)
    assert repo.is_enabled("linkareer") is True


def test_is_enabled_reflects_explicit_flag(db):
    repo = SourceConfigRepository(db)
    repo.upsert("youthcenter", dict(SAMPLE_FIELDS))
    assert repo.is_enabled("youthcenter") is False  # 기본값 False

    repo.set_enabled("youthcenter", True)
    assert repo.is_enabled("youthcenter") is True

    repo.set_enabled("youthcenter", False)
    assert repo.is_enabled("youthcenter") is False


def test_find_by_id_typed_returns_source_config_dataclass(db):
    repo = SourceConfigRepository(db)
    repo.upsert("youthcenter", dict(SAMPLE_FIELDS))

    dto = repo.find_by_id_typed("youthcenter")
    assert isinstance(dto, SourceConfig)
    assert dto.collection_type == "API"


def test_find_by_id_typed_returns_none_for_missing(db):
    repo = SourceConfigRepository(db)
    assert repo.find_by_id_typed("no-such-source") is None
