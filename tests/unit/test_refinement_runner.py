"""
run_refinement_batch()(src/common/refinement/refinement_runner.py) 테스트 — mongomock +
모킹된 RefinementAIClient로 raw+common 문서 전체 순회/부분 실패 허용을 검증한다.
"""

from unittest.mock import MagicMock

import mongomock
import pytest

from src.common.refinement.ai_client import RefinementAIError, StructuredExtractionResult
from src.common.refinement.refinement_runner import run_refinement_batch
from src.common.repositories.activity_repository import ActivityRepository
from src.common.repositories.raw_repository import RawRepository


@pytest.fixture
def db():
    return mongomock.MongoClient()["test_refinement_runner"]


def _seed_bokjiro_activity(db, *, service_id: str, title: str = "제목", target_detail: str | None = "만 12세 이하") -> str:
    raw_repo = RawRepository(db, "bokjiro")
    raw_repo.upsert_one({"service_id": service_id, "title": title, "target_detail": target_detail})

    activity_repo = ActivityRepository(db)
    return activity_repo.upsert_one(
        {
            "title": title,
            "source": "bokjiro",
            "source_native_id": service_id,
            "category": "youth-policy",
            "detail_url": None,
            "summary": None,
            "period_status": "ongoing",
            "period_start": None,
            "period_end": None,
            "raw_period_text": None,
        }
    )


def _seed_allcon_activity(db, *, contest_id: str, title: str = "제목", host: str | None = "주최사") -> str:
    raw_repo = RawRepository(db, "allcon")
    raw_repo.upsert_one({"contest_id": contest_id, "title": title, "host": host})

    activity_repo = ActivityRepository(db)
    return activity_repo.upsert_one(
        {
            "title": title,
            "source": "allcon",
            "source_native_id": contest_id,
            "category": "contest",
            "detail_url": None,
            "summary": None,
            "period_status": "ongoing",
            "period_start": None,
            "period_end": None,
            "raw_period_text": None,
        }
    )


def _client_with_fixed_responses(
    *, extraction_data: dict, category_data: dict, eligibility_data: dict | None = None
) -> MagicMock:
    client = MagicMock()
    responses_by_tool = {
        "extract_refined_fields": extraction_data,
        "classify_category": category_data,
        "structure_eligibility": eligibility_data or {"groups": [], "manual_checks": [], "confidence": 0.0},
    }

    def _extract_structured(*, tool_name, **_kwargs):
        return StructuredExtractionResult(
            data=responses_by_tool[tool_name], model="claude-haiku-4-5-20251001", stop_reason="tool_use"
        )

    client.extract_structured.side_effect = _extract_structured
    return client


_HAPPY_EXTRACTION = {
    "organization": None,
    "application": None,
    "eligibility_description": None,
    "benefits": [],
    "regions": [],
    "tags": [],
    "status": "OPEN",
    "confidence": 0.9,
}
_HAPPY_CATEGORY = {"category": "youth-policy", "confidence": 0.95}
_HAPPY_EXTRACTION_WITH_ELIGIBILITY = {**_HAPPY_EXTRACTION, "eligibility_description": "만 19~39세"}
_HAPPY_ELIGIBILITY = {
    "groups": [{"conditions": [{"field": "age", "operator": "BETWEEN", "value": [19, 39], "negate": False, "evidence": "만 19~39세"}]}],
    "manual_checks": [],
    "confidence": 0.9,
}


def test_happy_path_applies_refinement_and_category_to_matching_document(db):
    _seed_bokjiro_activity(db, service_id="1")
    client = _client_with_fixed_responses(extraction_data=_HAPPY_EXTRACTION, category_data=_HAPPY_CATEGORY)

    summary = run_refinement_batch(db, client=client)

    assert summary.processed == 1
    assert summary.refined == 1
    assert summary.categorized == 1
    assert summary.skipped_no_raw == []

    activity_repo = ActivityRepository(db)
    dto = activity_repo.find_many_typed()[0][0]
    assert dto.status == "OPEN"
    assert dto.category == "youth-policy"
    assert dto.category_confidence == 0.95


def test_category_classification_failures_are_tracked_independently_of_extraction(db):
    """통합 검증에서 발견한 회귀 — REQ-F-008(구조화 추출)은 실패 사유가 4종 카운터로 상세히
    추적되는데, REQ-F-010(카테고리 분류)은 실패해도 "categorized에 안 들어감"으로만 나타나고
    사유별 집계가 없었다. 구조화 추출은 성공하고 카테고리 분류만 API 에러로 실패하는 경우를
    재현해 각 실패 사유가 독립적으로 정확히 집계되는지 확인한다."""
    _seed_bokjiro_activity(db, service_id="1")

    def _extract_structured(*, tool_name, **_kwargs):
        if tool_name == "classify_category":
            raise RefinementAIError("simulated category API failure")
        return StructuredExtractionResult(data=_HAPPY_EXTRACTION, model="m", stop_reason="tool_use")

    client = MagicMock()
    client.extract_structured.side_effect = _extract_structured

    summary = run_refinement_batch(db, client=client)

    assert summary.refined == 1  # 구조화 추출은 성공
    assert summary.categorized == 0  # 카테고리 분류는 실패
    assert summary.category_skipped_api_error == ["bokjiro:1"]
    assert summary.category_skipped_no_text == []
    assert summary.category_skipped_parse_error == []


def test_eligibility_description_is_structured_and_applied_in_the_same_pass(db):
    """REQ-F-011 — REQ-F-008이 뽑은 eligibility_description을 같은 배치에서 바로 구조화해
    eligibility_rule에 반영해야 한다."""
    _seed_bokjiro_activity(db, service_id="1")
    client = _client_with_fixed_responses(
        extraction_data=_HAPPY_EXTRACTION_WITH_ELIGIBILITY,
        category_data=_HAPPY_CATEGORY,
        eligibility_data=_HAPPY_ELIGIBILITY,
    )

    summary = run_refinement_batch(db, client=client)

    assert summary.eligibility_structured == 1
    dto = ActivityRepository(db).find_many_typed()[0][0]
    assert dto.eligibility_rule is not None
    assert dto.eligibility_rule.groups[0].conditions[0].field == "age"
    assert dto.eligibility_confidence == 0.9


def test_no_eligibility_description_means_eligibility_rule_not_touched(db):
    """eligibility_description이 없으면(REQ-F-008이 못 찾음) 구조화 자체를 시도하지 않고,
    eligibility_structured 카운트도 늘지 않아야 한다(불필요한 AI 호출 방지)."""
    _seed_bokjiro_activity(db, service_id="1")
    client = _client_with_fixed_responses(extraction_data=_HAPPY_EXTRACTION, category_data=_HAPPY_CATEGORY)

    summary = run_refinement_batch(db, client=client)

    assert summary.eligibility_structured == 0
    dto = ActivityRepository(db).find_many_typed()[0][0]
    assert dto.eligibility_rule is None


def test_document_without_matching_raw_is_skipped_not_crashed(db):
    """common_activities엔 있지만 raw 문서가 없는 경우(예: raw가 나중에 지워진 경우)도 배치
    전체를 죽이지 않고 건너뛰어야 한다."""
    activity_repo = ActivityRepository(db)
    activity_repo.upsert_one(
        {
            "title": "고아 문서",
            "source": "bokjiro",
            "source_native_id": "orphan",
            "category": "youth-policy",
            "detail_url": None,
            "summary": None,
            "period_status": "ongoing",
            "period_start": None,
            "period_end": None,
            "raw_period_text": None,
        }
    )
    client = MagicMock()

    summary = run_refinement_batch(db, client=client)

    assert summary.processed == 1
    assert summary.skipped_no_raw == ["bokjiro:orphan"]
    assert summary.refined == 0
    client.extract_structured.assert_not_called()


def test_one_document_parse_error_does_not_stop_the_rest_of_the_batch(db):
    """한 문서의 AI 응답 파싱이 실패해도(REVIEW_REQUIRED 대상) 나머지 문서는 계속 처리돼야
    한다 — crawl_runner.run_all()과 동일한 부분 실패 허용 원칙."""
    _seed_bokjiro_activity(db, service_id="broken", target_detail="깨지는 문서")
    _seed_bokjiro_activity(db, service_id="ok", target_detail="정상 문서")

    def _extract_structured(*, tool_name, untrusted_document, **_kwargs):
        if tool_name == "classify_category":
            return StructuredExtractionResult(data=_HAPPY_CATEGORY, model="m", stop_reason="tool_use")
        if "깨지는 문서" in untrusted_document:
            return StructuredExtractionResult(data=None, model="m", stop_reason="tool_use")  # type: ignore[arg-type]
        return StructuredExtractionResult(data=_HAPPY_EXTRACTION, model="m", stop_reason="tool_use")

    client = MagicMock()
    client.extract_structured.side_effect = _extract_structured

    summary = run_refinement_batch(db, client=client)

    assert summary.processed == 2
    assert summary.categorized == 2  # 카테고리 분류는 두 문서 다 성공(고정 응답)
    assert summary.refined == 1  # "ok" 문서만 정상 반영
    assert summary.skipped_parse_error == ["bokjiro:broken"]


def test_sources_filter_limits_which_documents_are_processed(db):
    _seed_bokjiro_activity(db, service_id="1")
    raw_repo = RawRepository(db, "allcon")
    raw_repo.upsert_one({"contest_id": "9", "title": "공모전"})
    activity_repo = ActivityRepository(db)
    activity_repo.upsert_one(
        {
            "title": "공모전",
            "source": "allcon",
            "source_native_id": "9",
            "category": "contest",
            "detail_url": None,
            "summary": None,
            "period_status": "ongoing",
            "period_start": None,
            "period_end": None,
            "raw_period_text": None,
        }
    )
    client = _client_with_fixed_responses(extraction_data=_HAPPY_EXTRACTION, category_data=_HAPPY_CATEGORY)

    summary = run_refinement_batch(db, sources=["allcon"], client=client)

    assert summary.processed == 1  # bokjiro 문서는 필터링돼 제외됨


def test_no_text_documents_are_skipped_and_recorded(db):
    _seed_bokjiro_activity(db, service_id="1", title=None, target_detail=None)
    client = _client_with_fixed_responses(extraction_data=_HAPPY_EXTRACTION, category_data=_HAPPY_CATEGORY)

    summary = run_refinement_batch(db, client=client)

    assert summary.skipped_no_text == ["bokjiro:1"]
    assert summary.refined == 0
    # 카테고리 분류도 같은 extract_raw_text()를 쓰므로 텍스트가 없으면 마찬가지로 호출 자체가 안 됨
    assert summary.categorized == 0


def test_real_api_failure_on_one_document_does_not_abort_the_whole_batch(db):
    """서브에이전트 검수에서 실제로 재현한 회귀 — RefinementAIClient가 실제 API 호출 실패
    (레이트리밋 등)로 RefinementAIError를 던지면 예전엔 배치 전체가 죽었다. ~1,200건짜리 실제
    배치에서 일시적 장애 한 번으로 전체가 멈추면 안 되므로, 이제는 그 문서만
    skipped_api_error로 건너뛰고 나머지는 계속 처리돼야 한다."""
    _seed_bokjiro_activity(db, service_id="1")
    client = MagicMock()
    client.extract_structured.side_effect = RefinementAIError("simulated rate limit")

    summary = run_refinement_batch(db, client=client)  # 예전엔 여기서 예외가 터짐

    assert summary.processed == 1
    assert summary.skipped_api_error == ["bokjiro:1"]
    assert summary.refined == 0
    assert summary.categorized == 0


def test_duplicate_activities_across_sources_are_merged_after_extraction_phase(db):
    """REQ-F-012 — 서로 다른 소스에 같은 제목으로 올라온 활동은 정제 루프가 끝난 뒤 자동으로
    병합돼야 한다."""
    _seed_bokjiro_activity(db, service_id="1", title="2026 청년 창업 지원")
    _seed_allcon_activity(db, contest_id="9", title="2026 청년 창업 지원")
    client = _client_with_fixed_responses(extraction_data=_HAPPY_EXTRACTION, category_data=_HAPPY_CATEGORY)

    summary = run_refinement_batch(db, client=client, dedup_threshold=0.85)

    assert summary.merged == 1
    activity_repo = ActivityRepository(db)
    items, total = activity_repo.find_many_typed()  # 기본값(include_merged=False)
    assert total == 1  # 복제본 하나가 숨겨짐
    all_items, all_total = activity_repo.find_many_typed(include_merged=True)
    assert all_total == 2
    merged_doc = next(a for a in all_items if a.merged_into is not None)
    primary_doc = next(a for a in all_items if a.merged_into is None)
    assert merged_doc.opportunity_id in {ref.source + ":" + ref.source_native_id for ref in primary_doc.also_available_on}


def test_dedup_phase_ignores_sources_filter_and_still_compares_across_all_sources(db):
    """`sources`로 정제 루프를 특정 소스로 좁혀도, 병합 판단(REQ-F-012)은 항상 전체 문서를
    대상으로 해야 한다 — 안 그러면 sources=["bokjiro"]처럼 좁혀 돌릴 때 다른 소스와의 중복을
    영영 못 찾는다."""
    _seed_bokjiro_activity(db, service_id="1", title="2026 청년 창업 지원")
    _seed_allcon_activity(db, contest_id="9", title="2026 청년 창업 지원")
    client = _client_with_fixed_responses(extraction_data=_HAPPY_EXTRACTION, category_data=_HAPPY_CATEGORY)

    summary = run_refinement_batch(db, sources=["bokjiro"], client=client, dedup_threshold=0.85)

    assert summary.processed == 1  # allcon은 정제 루프 대상이 아님
    assert summary.merged == 1  # 그래도 dedup은 allcon까지 포함해 비교함


def test_no_merge_below_similarity_threshold(db):
    _seed_bokjiro_activity(db, service_id="1", title="청년 창업 지원금")
    _seed_allcon_activity(db, contest_id="9", title="대학생 해외 인턴십")
    client = _client_with_fixed_responses(extraction_data=_HAPPY_EXTRACTION, category_data=_HAPPY_CATEGORY)

    summary = run_refinement_batch(db, client=client, dedup_threshold=0.85)

    assert summary.merged == 0


def test_empty_database_returns_zeroed_summary(db):
    client = MagicMock()

    summary = run_refinement_batch(db, client=client)

    assert summary.processed == 0
    assert summary.refined == 0
    assert summary.categorized == 0
    client.extract_structured.assert_not_called()
