"""
run_refinement_batch()(src/core/services/refinement/refinement_runner.py) 테스트 — mongomock +
모킹된 RefinementAIClient로 raw+common 문서 전체 순회/부분 실패 허용을 검증한다.
"""

from unittest.mock import MagicMock

import mongomock
import pytest

from src.core.services.refinement import refinement_runner
from src.core.services.refinement.ai_client import StructuredExtractionResult
from src.core.services.refinement.refinement_runner import run_refinement_batch
from src.core.types.persistence.schema_versions import CURRENT_PROCESSING_VERSION
from src.infra.raw_document_reader import MongoRawDocumentReader
from src.infra.repositories.activity_repository import ActivityRepository
from src.infra.repositories.raw_repository import RawRepository
from src.shared.errors.refinement import RefinementAIError


@pytest.fixture
def db():
    return mongomock.MongoClient()["test_refinement_runner"]


def _seed_bokjiro_activity(
    db, *, service_id: str, title: str = "제목", target_detail: str | None = "만 12세 이하"
) -> str:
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


def _seed_allcon_activity(
    db, *, contest_id: str, title: str = "제목", host: str | None = "주최사"
) -> str:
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
        "structure_eligibility": eligibility_data
        or {"groups": [], "manual_checks": [], "confidence": 0.0},
    }

    def _extract_structured(*, tool_name, **_kwargs):
        return StructuredExtractionResult(
            data=responses_by_tool[tool_name],
            model="claude-haiku-4-5-20251001",
            stop_reason="tool_use",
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
    "groups": [
        {
            "conditions": [
                {
                    "field": "age",
                    "operator": "BETWEEN",
                    "value": [19, 39],
                    "negate": False,
                    "evidence": "만 19~39세",
                }
            ]
        }
    ],
    "manual_checks": [],
    "confidence": 0.9,
}


def test_happy_path_applies_refinement_and_category_to_matching_document(db):
    _seed_bokjiro_activity(db, service_id="1")
    client = _client_with_fixed_responses(
        extraction_data=_HAPPY_EXTRACTION, category_data=_HAPPY_CATEGORY
    )

    summary = run_refinement_batch(
        ActivityRepository(db), MongoRawDocumentReader(db), client=client
    )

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
    """통합 검증에서 발견한 회귀 — 구조화 추출은 실패 사유가 4종 카운터로 상세히
    추적되는데, 카테고리 분류는 실패해도 "categorized에 안 들어감"으로만 나타나고
    사유별 집계가 없었다. 구조화 추출은 성공하고 카테고리 분류만 API 에러로 실패하는 경우를
    재현해 각 실패 사유가 독립적으로 정확히 집계되는지 확인한다."""
    _seed_bokjiro_activity(db, service_id="1")

    def _extract_structured(*, tool_name, **_kwargs):
        if tool_name == "classify_category":
            raise RefinementAIError("simulated category API failure")
        return StructuredExtractionResult(data=_HAPPY_EXTRACTION, model="m", stop_reason="tool_use")

    client = MagicMock()
    client.extract_structured.side_effect = _extract_structured

    summary = run_refinement_batch(
        ActivityRepository(db), MongoRawDocumentReader(db), client=client
    )

    assert summary.refined == 1  # 구조화 추출은 성공
    assert summary.categorized == 0  # 카테고리 분류는 실패
    assert summary.category_skipped_api_error == ["bokjiro:1"]
    assert summary.category_skipped_no_text == []
    assert summary.category_skipped_parse_error == []


def test_eligibility_description_is_structured_and_applied_in_the_same_pass(db):
    """구조화 추출이 뽑은 eligibility_description을 같은 배치에서 바로 규칙 트리로 구조화해
    eligibility_rule에 반영해야 한다."""
    _seed_bokjiro_activity(db, service_id="1")
    client = _client_with_fixed_responses(
        extraction_data=_HAPPY_EXTRACTION_WITH_ELIGIBILITY,
        category_data=_HAPPY_CATEGORY,
        eligibility_data=_HAPPY_ELIGIBILITY,
    )

    summary = run_refinement_batch(
        ActivityRepository(db), MongoRawDocumentReader(db), client=client
    )

    assert summary.eligibility_structured == 1
    dto = ActivityRepository(db).find_many_typed()[0][0]
    assert dto.eligibility_rule is not None
    assert dto.eligibility_rule.groups[0].conditions[0].field == "age"
    assert dto.eligibility_confidence == 0.9


def test_no_eligibility_description_means_eligibility_rule_not_touched(db):
    """eligibility_description이 없으면(구조화 추출이 못 찾음) 자격 구조화를 시도하지 않고,
    eligibility_structured 카운트도 늘지 않아야 한다(불필요한 AI 호출 방지)."""
    _seed_bokjiro_activity(db, service_id="1")
    client = _client_with_fixed_responses(
        extraction_data=_HAPPY_EXTRACTION, category_data=_HAPPY_CATEGORY
    )

    summary = run_refinement_batch(
        ActivityRepository(db), MongoRawDocumentReader(db), client=client
    )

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

    summary = run_refinement_batch(
        ActivityRepository(db), MongoRawDocumentReader(db), client=client
    )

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
            return StructuredExtractionResult(
                data=_HAPPY_CATEGORY, model="m", stop_reason="tool_use"
            )
        if "깨지는 문서" in untrusted_document:
            return StructuredExtractionResult(data=None, model="m", stop_reason="tool_use")  # type: ignore[arg-type]
        return StructuredExtractionResult(data=_HAPPY_EXTRACTION, model="m", stop_reason="tool_use")

    client = MagicMock()
    client.extract_structured.side_effect = _extract_structured

    summary = run_refinement_batch(
        ActivityRepository(db), MongoRawDocumentReader(db), client=client
    )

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
    client = _client_with_fixed_responses(
        extraction_data=_HAPPY_EXTRACTION, category_data=_HAPPY_CATEGORY
    )

    summary = run_refinement_batch(
        ActivityRepository(db), MongoRawDocumentReader(db), sources=["allcon"], client=client
    )

    assert summary.processed == 1  # bokjiro 문서는 필터링돼 제외됨


def test_no_text_documents_are_skipped_and_recorded(db):
    _seed_bokjiro_activity(db, service_id="1", title=None, target_detail=None)
    client = _client_with_fixed_responses(
        extraction_data=_HAPPY_EXTRACTION, category_data=_HAPPY_CATEGORY
    )

    summary = run_refinement_batch(
        ActivityRepository(db), MongoRawDocumentReader(db), client=client
    )

    assert summary.skipped_no_text == ["bokjiro:1"]
    assert summary.refined == 0
    # 카테고리 분류도 같은 extract_raw_text()를 쓰므로 텍스트가 없으면 마찬가지로 호출 자체가 안 됨
    assert summary.categorized == 0


def test_real_api_failure_on_one_document_does_not_abort_the_whole_batch(db):
    """회귀 방지 — RefinementAIClient가 실제 API 호출 실패(레이트리밋 등)로 RefinementAIError를
    던져도, ~1,200건짜리 실제 배치가 일시적 장애 한 번으로 멈추면 안 된다. 그 문서만
    skipped_api_error로 건너뛰고 나머지는 계속 처리돼야 한다."""
    _seed_bokjiro_activity(db, service_id="1")
    client = MagicMock()
    client.extract_structured.side_effect = RefinementAIError("simulated rate limit")

    summary = run_refinement_batch(
        ActivityRepository(db), MongoRawDocumentReader(db), client=client
    )  # 여기서 예외가 밖으로 나오면 안 된다

    assert summary.processed == 1
    assert summary.skipped_api_error == ["bokjiro:1"]
    assert summary.refined == 0
    assert summary.categorized == 0


def test_duplicate_activities_across_sources_are_merged_after_extraction_phase(db):
    """서로 다른 소스에 같은 제목으로 올라온 활동은 정제 루프가 끝난 뒤 자동으로
    병합돼야 한다."""
    _seed_bokjiro_activity(db, service_id="1", title="2026 청년 창업 지원")
    _seed_allcon_activity(db, contest_id="9", title="2026 청년 창업 지원")
    client = _client_with_fixed_responses(
        extraction_data=_HAPPY_EXTRACTION, category_data=_HAPPY_CATEGORY
    )

    summary = run_refinement_batch(
        ActivityRepository(db), MongoRawDocumentReader(db), client=client, dedup_threshold=0.85
    )

    assert summary.merged == 1
    activity_repo = ActivityRepository(db)
    items, total = activity_repo.find_many_typed()  # 기본값(include_merged=False)
    assert total == 1  # 복제본 하나가 숨겨짐
    all_items, all_total = activity_repo.find_many_typed(include_merged=True)
    assert all_total == 2
    merged_doc = next(a for a in all_items if a.merged_into is not None)
    primary_doc = next(a for a in all_items if a.merged_into is None)
    assert merged_doc.opportunity_id in {
        ref.source + ":" + ref.source_native_id for ref in primary_doc.also_available_on
    }


def test_dedup_phase_ignores_sources_filter_and_still_compares_across_all_sources(db):
    """`sources`로 정제 루프를 특정 소스로 좁혀도, 교차 출처 병합 판단은 항상 전체 문서를
    대상으로 해야 한다 — 안 그러면 sources=["bokjiro"]처럼 좁혀 돌릴 때 다른 소스와의 중복을
    영영 못 찾는다."""
    _seed_bokjiro_activity(db, service_id="1", title="2026 청년 창업 지원")
    _seed_allcon_activity(db, contest_id="9", title="2026 청년 창업 지원")
    client = _client_with_fixed_responses(
        extraction_data=_HAPPY_EXTRACTION, category_data=_HAPPY_CATEGORY
    )

    summary = run_refinement_batch(
        ActivityRepository(db),
        MongoRawDocumentReader(db),
        sources=["bokjiro"],
        client=client,
        dedup_threshold=0.85,
    )

    assert summary.processed == 1  # allcon은 정제 루프 대상이 아님
    assert summary.merged == 1  # 그래도 dedup은 allcon까지 포함해 비교함


def test_no_merge_below_similarity_threshold(db):
    _seed_bokjiro_activity(db, service_id="1", title="청년 창업 지원금")
    _seed_allcon_activity(db, contest_id="9", title="대학생 해외 인턴십")
    client = _client_with_fixed_responses(
        extraction_data=_HAPPY_EXTRACTION, category_data=_HAPPY_CATEGORY
    )

    summary = run_refinement_batch(
        ActivityRepository(db), MongoRawDocumentReader(db), client=client, dedup_threshold=0.85
    )

    assert summary.merged == 0


# ── 버전/변경 관리(재추출 생략과 버전 증가) ───────────────────────────────


def test_force_reprocesses_even_when_nothing_changed(db):
    """`force=True`면 원문도 파이프라인 버전도 그대로여도 다시 정제한다 — AI 응답이 부실했을 때
    쓰는 운영자 통로다(scripts/run_refinement.py의 `--force`)."""
    _seed_bokjiro_activity(db, service_id="1")
    client = _client_with_fixed_responses(
        extraction_data=_HAPPY_EXTRACTION, category_data=_HAPPY_CATEGORY
    )

    run_refinement_batch(ActivityRepository(db), MongoRawDocumentReader(db), client=client)
    calls_after_first = client.extract_structured.call_count

    forced = run_refinement_batch(
        ActivityRepository(db), MongoRawDocumentReader(db), client=client, force=True
    )

    assert forced.skipped_unchanged == []
    assert forced.refined == 1
    assert client.extract_structured.call_count > calls_after_first


def test_pipeline_version_bump_reprocesses_unchanged_documents(db, monkeypatch):
    """처리 파이프라인 버전이 오르면 원문이 그대로여도 다시 정제한다.

    이것이 없으면 정제 결과에 새 필드를 추가해도 이미 정제된 문서에는 **영구히** 채워지지 않는다 —
    스킵 판정이 원문 해시만 보기 때문이다. 스키마 개편이 정제 필드를 건드리므로 그 전에 이 경로가
    열려 있어야 한다(docs/schema-redesign-plan.md의 준비 단계)."""
    _seed_bokjiro_activity(db, service_id="1")
    client = _client_with_fixed_responses(
        extraction_data=_HAPPY_EXTRACTION, category_data=_HAPPY_CATEGORY
    )

    run_refinement_batch(ActivityRepository(db), MongoRawDocumentReader(db), client=client)
    calls_after_first = client.extract_structured.call_count

    # 두 번째 실행은 그대로면 건너뛴다(위 회귀 테스트가 고정하는 동작).
    second = run_refinement_batch(ActivityRepository(db), MongoRawDocumentReader(db), client=client)
    assert second.skipped_unchanged == ["bokjiro:1"]

    # 파이프라인 버전을 올리면 같은 문서를 다시 정제한다.
    monkeypatch.setattr(
        refinement_runner, "CURRENT_PROCESSING_VERSION", CURRENT_PROCESSING_VERSION + 1
    )
    third = run_refinement_batch(ActivityRepository(db), MongoRawDocumentReader(db), client=client)

    assert third.skipped_unchanged == []
    assert third.refined == 1
    assert client.extract_structured.call_count > calls_after_first


def test_second_run_with_unchanged_raw_skips_ai_calls_entirely(db):
    """raw content_hash가 안 바뀌었으면 두 번째 배치 실행에서 AI 호출 자체를 안 해야 한다 —
    통합 검증에서 발견된 재처리 낭비 문제의 핵심 회귀 테스트."""
    _seed_bokjiro_activity(db, service_id="1")
    client = _client_with_fixed_responses(
        extraction_data=_HAPPY_EXTRACTION, category_data=_HAPPY_CATEGORY
    )

    first = run_refinement_batch(ActivityRepository(db), MongoRawDocumentReader(db), client=client)
    assert first.refined == 1
    assert first.skipped_unchanged == []
    call_count_after_first = client.extract_structured.call_count

    second = run_refinement_batch(ActivityRepository(db), MongoRawDocumentReader(db), client=client)

    assert second.skipped_unchanged == ["bokjiro:1"]
    assert second.refined == 0
    assert second.categorized == 0
    assert client.extract_structured.call_count == call_count_after_first  # 추가 호출 없음


def test_changed_raw_content_triggers_reextraction_even_after_first_run(db):
    """raw 내용이 실제로 바뀌면(재수집으로 content_hash가 달라지면) 다시 정제를 시도해야 한다."""
    _seed_bokjiro_activity(db, service_id="1", target_detail="만 12세 이하")
    client = _client_with_fixed_responses(
        extraction_data=_HAPPY_EXTRACTION, category_data=_HAPPY_CATEGORY
    )
    run_refinement_batch(ActivityRepository(db), MongoRawDocumentReader(db), client=client)

    # raw 내용이 바뀜(재수집 시나리오) — content_hash가 달라진다
    raw_repo = RawRepository(db, "bokjiro")
    raw_repo.upsert_one(
        {"service_id": "1", "title": "제목", "target_detail": "만 15세 이하로 변경됨"}
    )

    second = run_refinement_batch(ActivityRepository(db), MongoRawDocumentReader(db), client=client)

    assert second.skipped_unchanged == []
    assert second.refined == 1


def test_version_bumps_only_when_signature_actually_changes(db):
    """첫 정제(무→유)는 버전을 올리고, 같은 raw로 재실행하면(스킵되므로) 버전이 그대로고,
    raw가 바뀌었지만 정제 결과가 실질적으로 같으면(예: 다른 원문 표현이지만 같은 기관명) 버전을
    또 올리지 않아야 한다."""
    _seed_bokjiro_activity(db, service_id="1")
    happy_with_org = {
        **_HAPPY_EXTRACTION,
        "organization": {"name": "성평등가족부", "evidence": "e"},
    }
    client = _client_with_fixed_responses(
        extraction_data=happy_with_org, category_data=_HAPPY_CATEGORY
    )

    first = run_refinement_batch(ActivityRepository(db), MongoRawDocumentReader(db), client=client)
    version_after_first = ActivityRepository(db).find_many_typed()[0][0].refinement_version
    assert first.version_bumped == ["bokjiro:1"]  # 무 -> 유는 의미 있는 변경

    # raw가 바뀌었지만(재수집) 정제 결과는 실질적으로 동일(같은 기관명) — 버전이 또 오르면 안 됨
    raw_repo = RawRepository(db, "bokjiro")
    raw_repo.upsert_one(
        {"service_id": "1", "title": "제목", "target_detail": "표현만 다른 같은 내용"}
    )
    second = run_refinement_batch(ActivityRepository(db), MongoRawDocumentReader(db), client=client)

    assert second.skipped_unchanged == []  # raw는 바뀌어서 재시도는 함
    assert second.version_bumped == []  # 하지만 결과가 같아 버전은 안 오름
    version_after_second = ActivityRepository(db).find_many_typed()[0][0].refinement_version
    assert version_after_second == version_after_first


def test_retryable_failure_does_not_get_permanently_skipped_on_next_run(db):
    """회귀 방지 — parse_error/api_error 같은 일시적 실패가
    있어도 refined_from_content_hash를 최신으로 갱신해버리면, raw가 그대로인 한
    should_skip_refinement()가 이 문서를 영원히 건너뛰어 실패를 고칠 기회 자체가 사라졌다.
    이제는 raw가 안 바뀐 채로도 다음 배치에서 다시 시도돼야 한다."""
    _seed_bokjiro_activity(db, service_id="1")
    failing_client = MagicMock()
    failing_client.extract_structured.side_effect = RefinementAIError("simulated transient failure")

    first = run_refinement_batch(
        ActivityRepository(db), MongoRawDocumentReader(db), client=failing_client
    )
    assert first.skipped_api_error == ["bokjiro:1"]
    assert first.refined == 0

    # raw는 그대로 안 바뀜 — 하지만 이번엔 정상 응답하는 클라이언트로 재실행(레이트리밋이
    # 풀렸다고 가정)
    recovered_client = _client_with_fixed_responses(
        extraction_data=_HAPPY_EXTRACTION, category_data=_HAPPY_CATEGORY
    )

    second = run_refinement_batch(
        ActivityRepository(db), MongoRawDocumentReader(db), client=recovered_client
    )

    assert second.skipped_unchanged == []  # 영구 스킵되지 않고 다시 시도됨
    assert second.refined == 1


def test_category_only_retryable_failure_does_not_block_next_run(db):
    """구조화 추출은 성공하고 카테고리 분류만 API 에러로 실패한 경우도 다음 배치에서 카테고리
    분류가 다시 시도돼야 한다."""
    _seed_bokjiro_activity(db, service_id="1")

    def _extract_structured_failing_category(*, tool_name, **_kwargs):
        if tool_name == "classify_category":
            raise RefinementAIError("simulated category failure")
        return StructuredExtractionResult(data=_HAPPY_EXTRACTION, model="m", stop_reason="tool_use")

    failing_client = MagicMock()
    failing_client.extract_structured.side_effect = _extract_structured_failing_category

    first = run_refinement_batch(
        ActivityRepository(db), MongoRawDocumentReader(db), client=failing_client
    )
    assert first.refined == 1
    assert first.category_skipped_api_error == ["bokjiro:1"]

    recovered_client = _client_with_fixed_responses(
        extraction_data=_HAPPY_EXTRACTION, category_data=_HAPPY_CATEGORY
    )
    second = run_refinement_batch(
        ActivityRepository(db), MongoRawDocumentReader(db), client=recovered_client
    )

    assert second.skipped_unchanged == []  # extraction까지 통째로 다시 스킵되면 안 됨
    assert second.categorized == 1  # 카테고리 분류가 이번엔 성공함


def test_version_bumps_while_hash_stays_unset_when_a_retryable_failure_coexists_with_a_real_change(
    db,
):
    """같은 이터레이션 안에서 (1) 실제 값이
    바뀌어 refinement_version이 올라야 하는 하위 작업과 (2) api_error로 실패해 재시도가
    필요한 다른 하위 작업이 동시에 있을 때, 두 개념(버전 상승 vs 해시 갱신 보류)이 서로
    간섭하지 않고 독립적으로 정확히 적용되는지 확인한다."""
    _seed_bokjiro_activity(db, service_id="1")
    extraction_with_org_and_eligibility = {
        **_HAPPY_EXTRACTION,
        "organization": {"name": "성평등가족부", "evidence": "e"},  # None -> 값: 실제 변경
        "eligibility_description": "만 19~39세",  # structure_eligibility 호출을 유도
    }

    def _extract_structured(*, tool_name, **_kwargs):
        if tool_name == "structure_eligibility":
            raise RefinementAIError("simulated eligibility failure")  # 재시도 가능한 실패
        if tool_name == "classify_category":
            return StructuredExtractionResult(
                data=_HAPPY_CATEGORY, model="m", stop_reason="tool_use"
            )
        return StructuredExtractionResult(
            data=extraction_with_org_and_eligibility, model="m", stop_reason="tool_use"
        )

    client = MagicMock()
    client.extract_structured.side_effect = _extract_structured

    run_refinement_batch(ActivityRepository(db), MongoRawDocumentReader(db), client=client)

    dto = ActivityRepository(db).find_many_typed()[0][0]
    assert dto.refinement_version == 2  # organization이 None -> 값으로 바뀐 건 실제 변경
    assert (
        dto.refined_from_content_hash is None
    )  # eligibility가 재시도 가능한 실패라 해시는 안 남음
    assert (
        dto.organization is not None and dto.organization.name == "성평등가족부"
    )  # 성공한 부분은 정상 반영됨


def test_no_text_failure_still_updates_hash_to_avoid_pointless_retries(db):
    """no_text는 raw 자체에 추출할 텍스트가 없다는 뜻이라, raw가 안 바뀌면 재시도해도 결과가
    같다 — 이 경우까지 재시도 대상으로 남기면 매번 의미 없는 재호출을 반복하게 되므로, 기존
    동작(해시 갱신 → 다음엔 skipped_unchanged)을 유지해야 한다."""
    empty_doc = {"service_id": "1", "title": None, "target_detail": None}
    RawRepository(db, "bokjiro").upsert_one(empty_doc)
    ActivityRepository(db).upsert_one(
        {
            "title": None,
            "source": "bokjiro",
            "source_native_id": "1",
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

    first = run_refinement_batch(ActivityRepository(db), MongoRawDocumentReader(db), client=client)
    assert first.skipped_no_text == ["bokjiro:1"]

    second = run_refinement_batch(ActivityRepository(db), MongoRawDocumentReader(db), client=client)

    assert second.skipped_unchanged == ["bokjiro:1"]  # no_text는 그대로 영구 스킵(의도된 동작)


def test_empty_database_returns_zeroed_summary(db):
    client = MagicMock()

    summary = run_refinement_batch(
        ActivityRepository(db), MongoRawDocumentReader(db), client=client
    )

    assert summary.processed == 0
    assert summary.refined == 0
    assert summary.categorized == 0
    client.extract_structured.assert_not_called()


# ── 품질 게이트 통합 ─────────────────────────────────────────────────────


def test_successful_extraction_with_high_confidence_is_published(db):
    _seed_bokjiro_activity(db, service_id="1")
    high_confidence_extraction = {**_HAPPY_EXTRACTION, "confidence": 0.95}
    client = _client_with_fixed_responses(
        extraction_data=high_confidence_extraction, category_data=_HAPPY_CATEGORY
    )

    summary = run_refinement_batch(
        ActivityRepository(db), MongoRawDocumentReader(db), client=client
    )

    assert summary.published == 1
    assert summary.review_required == 0
    dto = ActivityRepository(db).find_many_typed(include_unpublished=True)[0][0]
    assert dto.publish_status == "PUBLISHED"
    assert dto.quality_issues == []


def test_successful_extraction_with_low_confidence_is_review_required(db):
    _seed_bokjiro_activity(db, service_id="1")
    low_confidence_extraction = {**_HAPPY_EXTRACTION, "confidence": 0.2}
    client = _client_with_fixed_responses(
        extraction_data=low_confidence_extraction, category_data=_HAPPY_CATEGORY
    )

    summary = run_refinement_batch(
        ActivityRepository(db), MongoRawDocumentReader(db), client=client
    )

    assert summary.published == 0
    assert summary.review_required == 1
    dto = ActivityRepository(db).find_many_typed(include_unpublished=True)[0][0]
    assert dto.publish_status == "REVIEW_REQUIRED"
    assert "low_confidence" in dto.quality_issues
    # REVIEW_REQUIRED로 표시된 문서는 기본 find_many_typed()에서는 숨겨진다
    assert ActivityRepository(db).find_many_typed()[1] == 0


def test_no_text_extraction_is_review_required(db):
    _seed_bokjiro_activity(db, service_id="1", title=None, target_detail=None)
    client = _client_with_fixed_responses(
        extraction_data=_HAPPY_EXTRACTION, category_data=_HAPPY_CATEGORY
    )

    summary = run_refinement_batch(
        ActivityRepository(db), MongoRawDocumentReader(db), client=client
    )

    assert summary.review_required == 1
    dto = ActivityRepository(db).find_many_typed(include_unpublished=True)[0][0]
    assert dto.publish_status == "REVIEW_REQUIRED"
    assert "no_text" in dto.quality_issues


def test_retryable_extraction_failure_leaves_publish_status_untouched(db):
    """parse_error/api_error(재시도 가능한 일시적 실패)일 때는 품질 판단 자체를 하지 않고 기존
    publish_status를 그대로 둬야 한다 — "재시도 가능한 실패는 판단을 보류한다" 원칙과
    동일하게 적용."""
    _seed_bokjiro_activity(db, service_id="1")
    client = MagicMock()
    client.extract_structured.side_effect = RefinementAIError("simulated rate limit")

    summary = run_refinement_batch(
        ActivityRepository(db), MongoRawDocumentReader(db), client=client
    )

    assert summary.published == 0
    assert summary.review_required == 0
    dto = ActivityRepository(db).find_many_typed()[0][0]
    assert dto.publish_status == "PUBLISHED"  # 기본값 그대로(품질 판단을 아예 안 함)
    assert dto.quality_issues == []


def test_parse_error_extraction_failure_leaves_publish_status_untouched(db):
    _seed_bokjiro_activity(db, service_id="broken", target_detail="깨지는 문서")

    def _extract_structured(*, tool_name, untrusted_document, **_kwargs):
        if tool_name == "classify_category":
            return StructuredExtractionResult(
                data=_HAPPY_CATEGORY, model="m", stop_reason="tool_use"
            )
        return StructuredExtractionResult(data=None, model="m", stop_reason="tool_use")  # type: ignore[arg-type]

    client = MagicMock()
    client.extract_structured.side_effect = _extract_structured

    summary = run_refinement_batch(
        ActivityRepository(db), MongoRawDocumentReader(db), client=client
    )

    assert summary.published == 0
    assert summary.review_required == 0
    dto = ActivityRepository(db).find_many_typed()[0][0]
    assert dto.publish_status == "PUBLISHED"


def test_review_required_document_is_reprocessed_on_next_batch_run(db):
    """한 번 REVIEW_REQUIRED로 표시된 문서도 다음 배치에서 다시 정제 대상에 포함돼야 한다 —
    include_unpublished=True로 조회하지 않으면 이 문서가 영원히 안 보여 재정제 기회가 사라지는
    회귀를 방지."""
    _seed_bokjiro_activity(db, service_id="1")
    low_confidence_extraction = {**_HAPPY_EXTRACTION, "confidence": 0.2}
    client = _client_with_fixed_responses(
        extraction_data=low_confidence_extraction, category_data=_HAPPY_CATEGORY
    )
    first = run_refinement_batch(ActivityRepository(db), MongoRawDocumentReader(db), client=client)
    assert first.review_required == 1

    # raw가 바뀌어(재수집) 재정제되고, 이번엔 신뢰도가 높게 나온 상황을 재현
    raw_repo = RawRepository(db, "bokjiro")
    raw_repo.upsert_one(
        {"service_id": "1", "title": "제목", "target_detail": "만 15세 이하로 변경됨"}
    )
    high_confidence_extraction = {**_HAPPY_EXTRACTION, "confidence": 0.95}
    recovered_client = _client_with_fixed_responses(
        extraction_data=high_confidence_extraction, category_data=_HAPPY_CATEGORY
    )

    second = run_refinement_batch(
        ActivityRepository(db), MongoRawDocumentReader(db), client=recovered_client
    )

    assert (
        second.processed == 1
    )  # 여전히 정제 대상에 포함됨(include_unpublished=True로 조회했기 때문)
    assert second.published == 1
    dto = ActivityRepository(db).find_many_typed()[0][0]
    assert dto.publish_status == "PUBLISHED"  # 다시 노출됨
