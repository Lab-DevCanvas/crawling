"""
`src/api/presenters/activity_presenter.py`(MongoDB 문서 → `/activities` 응답 모델 변환) 단위 테스트.

presenter는 순수 함수라 FastAPI 앱이나 mongomock 없이 dict만으로 검증한다. `src/api/responses/common.py`의
`problem_response()` 빌더 모양도 함께 확인한다.
"""

from datetime import UTC, datetime

from bson import ObjectId

from src.api.presenters.activity_presenter import (
    to_activity_list_response,
    to_activity_read,
    to_activity_search_response,
)
from src.api.responses.common import problem_response
from src.api.schemas.errors import ProblemDetail


def _doc(**overrides) -> dict:
    now = datetime(2026, 9, 1, tzinfo=UTC)
    base = {
        "_id": ObjectId(),
        "title": "2026 대학생 아이디어 공모전",
        "source": "linkareer",
        "source_native_id": "912345",
        "category": "contest",
        "period_status": "ongoing",
        "opportunity_id": "linkareer:912345",
        "first_collected_at": now,
        "last_seen_at": now,
    }
    base.update(overrides)
    return base


def test_to_activity_read_converts_object_id_to_string_id():
    doc = _doc()
    read = to_activity_read(doc)
    assert read.id == str(doc["_id"])
    assert read.title == doc["title"]
    assert read.opportunity_id == "linkareer:912345"


def test_to_activity_read_fills_missing_opportunity_id_from_source_and_native_id():
    doc = _doc()
    del doc["opportunity_id"]
    read = to_activity_read(doc)
    assert read.opportunity_id == "linkareer:912345"


def test_to_activity_read_keeps_stored_opportunity_id():
    read = to_activity_read(_doc(opportunity_id="linkareer:stored"))
    assert read.opportunity_id == "linkareer:stored"


def test_to_activity_read_does_not_mutate_input_doc():
    doc = _doc()
    del doc["opportunity_id"]
    to_activity_read(doc)
    assert "opportunity_id" not in doc
    assert "_id" in doc


def test_to_activity_list_response_wraps_items_and_total():
    docs = [_doc(source_native_id="1"), _doc(source_native_id="2")]
    response = to_activity_list_response(docs, total=42)
    assert response.total == 42
    assert [item.source_native_id for item in response.items] == ["1", "2"]


def test_to_activity_list_response_empty_page():
    response = to_activity_list_response([], total=0)
    assert response.total == 0
    assert response.items == []


def test_to_activity_search_response_passes_next_cursor_through():
    docs = [_doc()]
    response = to_activity_search_response(docs, next_cursor="abc")
    assert response.next_cursor == "abc"
    assert len(response.items) == 1


def test_to_activity_search_response_last_page_has_no_cursor():
    response = to_activity_search_response([], next_cursor=None)
    assert response.next_cursor is None
    assert response.items == []


def test_problem_response_documents_problem_detail_body():
    assert problem_response(404, "없음") == {404: {"model": ProblemDetail, "description": "없음"}}
