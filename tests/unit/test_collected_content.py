"""수집 원문이 정제 여부와 관계없이 조회 모델까지 보존되는지 검증한다."""

from src.collectors.registry import SOURCE_REGISTRY
from src.core.services.collection.collected_content import SOURCE_CONTENT_FIELDS, collected_content
from src.core.services.collection.schema_mapping import normalize_item
from src.infra.repositories.activity_dto_mapper import to_dto


def test_all_registered_sources_have_explicit_content_mapping():
    assert set(SOURCE_CONTENT_FIELDS) == set(SOURCE_REGISTRY)


def test_job_conditions_remain_separate_from_ai_eligibility():
    result = normalize_item(
        "jobkorea",
        {
            "source_job_id": "123",
            "location": "서울 용산구",
            "experience": "신입·경력",
            "positions": [{"title": "팀장", "experience": "경력 8년 이상"}],
            "position_count": 2,
        },
    )
    assert result is not None
    dto = to_dto(result)
    assert dto.collected_content is not None
    assert dto.collected_content.facts[0].value == "서울 용산구"
    assert dto.collected_content.facts[-1].value == "전체 2개 · 상세 1개 수집"
    assert dto.eligibility_rule is None
    assert dto.regions == []


def test_public_fields_only_and_empty_content_backward_compatible():
    assert collected_content(
        "linkareer_activity", {"manager_phone": "private", "detail_text": "본문"}
    ) == {"description": "본문", "facts": []}
    assert collected_content("jobkorea", {}) is None
    assert to_dto({}).collected_content is None


def test_list_and_invalid_values_do_not_leak_raw_objects():
    content = collected_content(
        "bokjiro",
        {
            "apply_methods": ["온라인", " 방문 ", {"secret": "value"}],
            "target_detail": {"unexpected": "object"},
        },
    )
    assert content == {
        "description": None,
        "facts": [{"key": "apply_methods", "label": "신청방법", "value": "온라인 · 방문"}],
    }
