"""
RawRepository(src/common/repositories/raw_repository.py) 최소 테스트 — mongomock으로 실제 Mongo
없이 검증한다. 역할/범위: (1) source_native_id 기준 dedup(중복 upsert 시 문서 하나만 남는지),
(2) RAW_ID_FIELDS에 등록된 필드로 native_id를 뽑는지, (3) 등록 안 된 소스는 해시 폴백을 쓰는지.
"""

import mongomock
import pytest

from src.common.repositories.raw_repository import RawRepository


@pytest.fixture
def db():
    return mongomock.MongoClient()["test_raw_repository"]


def test_upsert_one_uses_configured_id_field(db):
    repo = RawRepository(db, "linkareer")  # RAW_ID_FIELDS["linkareer"] == "activity_id"
    native_id = repo.upsert_one({"activity_id": 12345, "title": "t"})
    assert native_id == "12345"

    stored = repo.find_by_native_id("12345")
    assert stored["title"] == "t"


def test_upsert_one_is_idempotent(db):
    repo = RawRepository(db, "allcon")  # RAW_ID_FIELDS["allcon"] == "contest_id"
    repo.upsert_one({"contest_id": 1, "title": "first"})
    repo.upsert_one({"contest_id": 1, "title": "second"})

    items, total = repo.find_many()
    assert total == 1
    assert items[0]["title"] == "second"


def test_upsert_falls_back_to_hash_when_source_has_no_id_field(db):
    repo = RawRepository(db, "data_go_kr")  # RAW_ID_FIELDS["data_go_kr"] is None
    native_id = repo.upsert_one({"title": "공모전", "detail_url": "https://x.example/1"})
    assert len(native_id) == 16  # sha1 해시 앞 16자

    # 같은 title+detail_url이면 같은 폴백 id → upsert가 새 문서를 만들지 않음
    again = repo.upsert_one({"title": "공모전", "detail_url": "https://x.example/1"})
    assert again == native_id
    _, total = repo.find_many()
    assert total == 1


def test_upsert_many_returns_count(db):
    repo = RawRepository(db, "linkareer_activity")
    count = repo.upsert_many(
        [
            {"activity_id": 1, "title": "a"},
            {"activity_id": 2, "title": "b"},
        ]
    )
    assert count == 2


def test_unknown_source_still_works_via_hash_fallback(db):
    """RAW_ID_FIELDS에 아예 등록되지 않은 신규 source도 해시 폴백으로 동작해야 한다
    (신규 collector 추가 시 RAW_ID_FIELDS 등록을 깜빡해도 완전히 죽지는 않는다는 안전망)."""
    repo = RawRepository(db, "totally_new_source")
    native_id = repo.upsert_one({"title": "x", "detail_url": "https://y.example"})
    assert native_id
