"""
`src/api/presenters/raw_presenter.py`(원본 문서 목록 → `/raw` 응답 모델 변환) 단위 테스트.

presenter는 순수 함수라 FastAPI 앱이나 mongomock 없이 dict만으로 검증한다.
"""

from src.api.presenters.raw_presenter import to_raw_list_response, to_raw_version_list_response


def test_to_raw_list_response_wraps_items_and_total():
    items = [{"native_id": "1", "title": "가"}, {"native_id": "2", "title": "나"}]
    response = to_raw_list_response(items, total=42)
    assert response.total == 42
    assert [item["native_id"] for item in response.items] == ["1", "2"]


def test_to_raw_list_response_keeps_source_specific_fields_untouched():
    """raw 항목은 소스마다 필드가 달라 presenter가 내용을 손대지 않는다."""
    items = [{"native_id": "1", "only_in_this_source": {"nested": [1, 2]}}]
    response = to_raw_list_response(items, total=1)
    assert response.items[0]["only_in_this_source"] == {"nested": [1, 2]}


def test_to_raw_list_response_empty_page():
    response = to_raw_list_response([], total=0)
    assert response.total == 0
    assert response.items == []


def test_to_raw_version_list_response_carries_native_id_and_versions():
    versions = [{"version": 1}, {"version": 2}]
    response = to_raw_version_list_response("abc", versions)
    assert response.native_id == "abc"
    assert [v["version"] for v in response.versions] == [1, 2]


def test_to_raw_version_list_response_empty_history():
    response = to_raw_version_list_response("abc", [])
    assert response.native_id == "abc"
    assert response.versions == []
