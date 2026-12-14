"""
`src/api/presenters/raw_presenter.py`(원본 문서 → `/raw` 응답 모델 변환) 단위 테스트.

presenter는 순수 함수라 FastAPI 앱이나 mongomock 없이 dict만으로 검증한다. raw 항목은 `source`
값으로 갈라지는 판별 유니온으로 검증되므로, 여기 입력 dict도 실제 소스(dataclass)와 같은 모양이어야
한다 — 임의의 키를 담은 dict는 더 이상 응답으로 나갈 수 없다는 것 자체가 이 계층의 계약이다.
"""

import pytest
from pydantic import ValidationError

from src.api.presenters.raw_presenter import (
    to_raw_item_response,
    to_raw_list_response,
    to_raw_version_list_response,
)

SARAMIN_ITEM = {
    "source": "saramin",
    "application_url": "https://example.com/apply",
    "source_job_id": "1",
    "company": "테스트기업",
    "title": "백엔드 개발자",
    "start_date": None,
    "deadline": None,
    "detail_url": None,
    "location": None,
    "experience": None,
    # 사람인만 상세에서 기업 자체 주소를 받는다 — 그래서 두 소스의 필드셋이 갈렸다.
    "homepage_url": None,
    "employment_type": None,
    "job_category": [],
}
JOBKOREA_ITEM = {
    key: value
    for key, value in {**SARAMIN_ITEM, "source": "jobkorea"}.items()
    if key != "homepage_url"
}


def test_to_raw_item_response_picks_model_by_source():
    saramin = to_raw_item_response(SARAMIN_ITEM)
    jobkorea = to_raw_item_response(JOBKOREA_ITEM)

    assert type(saramin).__name__ == "SaraminRawItem"
    assert type(jobkorea).__name__ == "JobkoreaRawItem"


def test_to_raw_item_response_keeps_every_field_of_the_source():
    """타입만 붙을 뿐 필드가 더해지거나 빠지지 않는다(응답 JSON 불변)."""
    response = to_raw_item_response(SARAMIN_ITEM)

    assert response.model_dump() == SARAMIN_ITEM


def test_to_raw_item_response_rejects_unknown_source():
    with pytest.raises(ValidationError):
        to_raw_item_response({"source": "no-such-source", "title": "가"})


def test_to_raw_list_response_wraps_items_and_total():
    items = [SARAMIN_ITEM, {**SARAMIN_ITEM, "source_job_id": "2"}]
    response = to_raw_list_response(items, total=42)

    assert response.total == 42
    assert [item.source_job_id for item in response.items] == ["1", "2"]


def test_to_raw_list_response_keeps_source_specific_fields():
    """소스마다 다른 필드는 그 소스의 모델에 그대로 실린다."""
    response = to_raw_list_response([SARAMIN_ITEM], total=1)

    assert response.items[0].model_dump() == SARAMIN_ITEM


def test_to_raw_list_response_empty_page():
    response = to_raw_list_response([], total=0)
    assert response.total == 0
    assert response.items == []


def test_to_raw_version_list_response_carries_native_id_and_versions():
    """버전 이력은 저장 메타데이터·옛 필드까지 보존해야 해서 문서를 그대로 싣는다."""
    versions = [{"version": 1}, {"version": 2}]
    response = to_raw_version_list_response("abc", versions)
    assert response.native_id == "abc"
    assert [v["version"] for v in response.versions] == [1, 2]


def test_to_raw_version_list_response_empty_history():
    response = to_raw_version_list_response("abc", [])
    assert response.native_id == "abc"
    assert response.versions == []
