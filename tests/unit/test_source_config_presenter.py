"""
`src/api/presenters/source_config_presenter.py`(MongoDB 문서 → `/source-configs` 응답 모델 변환)
단위 테스트.

presenter는 순수 함수라 FastAPI 앱이나 mongomock 없이 dict만으로 검증한다.
"""

from datetime import UTC, datetime

from bson import ObjectId

from src.api.presenters.source_config_presenter import (
    to_source_config_list_response,
    to_source_config_read,
)


def _doc(**overrides) -> dict:
    now = datetime(2026, 9, 1, tzinfo=UTC)
    base = {
        "_id": ObjectId(),
        "source_id": "linkareer",
        "name": "링커리어",
        "collection_type": "STATIC_WEB",
        "base_url": "https://linkareer.com",
        "schedule": "0 3,9 * * *",
        "rate_limit": 1.0,
        "policy_status": "APPROVED",
        "enabled": True,
        "created_at": now,
        "updated_at": now,
    }
    base.update(overrides)
    return base


def test_to_source_config_read_maps_all_contract_fields():
    read = to_source_config_read(_doc())
    assert read.source_id == "linkareer"
    assert read.name == "링커리어"
    assert read.collection_type == "STATIC_WEB"
    assert read.policy_status == "APPROVED"
    assert read.enabled is True


def test_to_source_config_read_drops_fields_outside_the_response_contract():
    read = to_source_config_read(_doc(extra_internal_field="ignored"))
    assert not hasattr(read, "_id")
    assert not hasattr(read, "extra_internal_field")


def test_to_source_config_read_does_not_mutate_input_doc():
    doc = _doc()
    to_source_config_read(doc)
    assert "_id" in doc


def test_to_source_config_list_response_keeps_input_order():
    docs = [_doc(source_id="allcon"), _doc(source_id="bokjiro")]
    response = to_source_config_list_response(docs)
    assert [item.source_id for item in response.items] == ["allcon", "bokjiro"]


def test_to_source_config_list_response_empty():
    assert to_source_config_list_response([]).items == []
