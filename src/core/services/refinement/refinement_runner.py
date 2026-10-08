"""
2단계 정제 배치 실행기 — 구조화 추출·정규화(`structured_extraction.py`에 포함)·카테고리 분류를
이미 저장된 raw+common 문서 전체에 적용한다. `scripts/run_refinement.py`가 이 함수를 호출하는
얇은 CLI 래퍼다(`scripts/run_collectors.py`와 동일한 원칙 — 재사용 가능한 로직은 `src/`에 두고
scripts/는 호출만 한다, `docs/directory-structure.md` "폴더별 역할" 표 참고).

저장소 접근은 Port로만 한다 — 공통 활동 문서는 `ActivityRefinementRepositoryPort`
(`src/core/ports/activity_refinement_repository.py`), 대응 raw 문서는 `RawDocumentReaderPort`
(`src/core/ports/raw_document_reader.py`). 이 모듈은 MongoDB도 구체 repository도 알지 않는다
(도메인 계층은 저장 기술을 모른다 — `scripts/check_layer_imports.py`가 강제). 구현체 조립은
`scripts/run_refinement.py`가 한다.

자격조건 구조화도 같은 배치 안에서 처리한다 — 구조화 추출이 뽑은 `eligibility_description`
(자연어 서술)을 그 자리에서 바로 `structure_eligibility()`에 넘긴다. 별도로 저장해뒀다가 다음
배치에서 다시 읽는 방식을 쓰지 않는 이유: `eligibility_description` 자체는 `CommonActivity`에
영구 저장되지 않으므로(정제 중간 산출물 — 저장하지 않는 이유는 `docs/limitations.md`), 한 문서를 처리하는
김에 그대로 이어서 구조화하는 편이 단순하다.

한 문서 처리가 실패해도(raw 문서 없음, AI 응답 파싱 실패, API 호출 자체 실패 등) 배치 전체를
멈추지 않는다 — `crawl_runner.run_all()`과 동일한 "부분 실패 허용" 원칙.

교차 출처 중복 제거는 위 per-document 루프가 전부 끝난 뒤 별도 단계로 돈다 — 다른 문서와
비교해야 하는 작업이라 한 문서씩 처리하는 위 루프 구조에 안 맞고, 방금 루프가 채운
`organization` 정보(병합 판정에 쓰임)를 최신 상태로 다시 읽어와야 하기 때문이다.

버전/변경 관리 — raw `content_hash`가 마지막 정제 시점과 같으면(재수집했지만 내용은 안 바뀐
흔한 경우, 하루 2회 수집 기준 대부분) 세 AI 호출(추출/분류/자격구조화)을 전부 건너뛴다
(`versioning.should_skip_refinement()`). 안 바뀌었으면 건너뛰고, 바뀌었으면 다시 돌린 뒤
`versioning.build_signature()`로 이전 상태와 비교해 "실제 값"이 하나라도 달라졌을 때만
`refinement_version`을 올린다 — evidence 문구나 confidence 숫자만 흔들린 건 새 버전으로 안 친다.

품질 게이트 — 구조화 추출이 성공(`skipped_reason is None`)했거나 원문이 없어서
(`skipped_reason == "no_text"`) 애초에 품질 판단이 가능한 경우에만
`quality_gate.evaluate_quality()`를 호출해 `publish_status`/`quality_issues`를 적용한다.
`parse_error`/`api_error`(일시적 실패)일 때는 품질 판단 자체를 하지 않고 기존 `publish_status`를
그대로 둔다(정보가 없는데 판단하면 안 됨 — 아래 `had_retryable_failure`와 같은 원칙).
**이 배치가 스스로 조회할 때는 항상 `include_unpublished=True`를 쓴다** — 안 그러면 한 번
`REVIEW_REQUIRED`로 표시된 문서가 기본 조회 필터에 걸려 다음 배치부터 영원히 안 보이는(그래서
재정제로 품질이 좋아져도 다시 PUBLISHED로 못 돌아오는) 회귀가 생긴다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from src.core.ports.activity_refinement_repository import ActivityRefinementRepositoryPort
from src.core.ports.opportunity_repository import OpportunityRepositoryPort
from src.core.ports.raw_document_reader import RawDocumentReaderPort
from src.core.ports.refinement_ai import StructuredExtractorPort
from src.core.services.refinement.categorization import classify_category
from src.core.services.refinement.dedup import find_duplicate_candidates
from src.core.services.refinement.eligibility import structure_eligibility
from src.core.services.refinement.opportunity_builder import build_opportunity
from src.core.services.refinement.quality_gate import PUBLISHED, evaluate_quality
from src.core.services.refinement.structured_extraction import extract_structured_fields
from src.core.services.refinement.versioning import build_signature, should_skip_refinement
from src.core.types.persistence.schema_versions import CURRENT_PROCESSING_VERSION
from src.shared.config import get_settings

# 현재 규모(약 1,200건, 2026-09 기준)에서는 페이지네이션 없이 한 번에 전부 처리해도 문제없다 —
# 규모가 커지면 이 상수를 낮추고 find_many_typed()의 skip/limit로 나눠 돌리는 방식으로 바꾼다.
_BATCH_FETCH_LIMIT = 10_000


@dataclass
class RefinementBatchSummary:
    processed: int = 0
    refined: int = 0  # 구조화 추출/정규화 결과가 실제로 반영된 문서 수
    categorized: int = 0  # 카테고리 분류 결과가 실제로 반영된 문서 수
    # 자격조건 구조화 결과가 실제로 반영된 문서 수(groups가 비어 있고 manual_checks만 있는
    # 경우도 "구조화 성공"으로 반영에 포함된다 — rule 자체가 None이면 반영하지 않는다)
    eligibility_structured: int = 0
    merged: int = 0  # 교차 출처 중복 제거로 실제 병합된 복제본 문서 수
    # 구조화 저장소에 기록한 기회 수. 접속 문자열이 없으면 그 경로가 꺼진 것이므로 항상 0이다
    # — 0이 고장을 뜻하지 않는다(docs/schema-redesign-plan.md).
    opportunities_written: int = 0
    skipped_no_raw: list[str] = field(
        default_factory=list
    )  # 대응 raw 문서를 못 찾은 opportunity_id
    skipped_no_text: list[str] = field(
        default_factory=list
    )  # 구조화 추출할 자유 서술 텍스트가 없던 opportunity_id
    skipped_parse_error: list[str] = field(
        default_factory=list
    )  # 구조화 추출의 AI 응답 파싱 실패(REVIEW_REQUIRED 대상)
    skipped_api_error: list[str] = field(
        default_factory=list
    )  # 구조화 추출의 AI API 호출 자체가 실패(레이트리밋 등) — 재시도 대상
    # 카테고리 분류 실패 사유 — 구조화 추출 실패 카운터와 별도 리스트로 둔다. 같은 이름의
    # skipped_reason을 재사용하지만 두 단계는 독립적으로 실패할 수 있어(예: 구조화 추출은
    # 성공했는데 카테고리 분류만 레이트리밋에 걸림) 합치면 운영 모니터링에 사각지대가 생긴다.
    category_skipped_no_text: list[str] = field(default_factory=list)
    category_skipped_parse_error: list[str] = field(default_factory=list)
    category_skipped_api_error: list[str] = field(default_factory=list)
    skipped_unchanged: list[str] = field(
        default_factory=list
    )  # raw content_hash가 마지막 정제와 같아 재추출 자체를 건너뜀
    version_bumped: list[str] = field(
        default_factory=list
    )  # 정제 결과가 "의미 있게" 바뀌어 refinement_version이 오른 opportunity_id
    published: int = 0  # 품질 게이트가 PUBLISHED로 판정해 반영한 문서 수
    review_required: int = 0  # 품질 게이트가 REVIEW_REQUIRED로 판정해 반영한 문서 수


def run_refinement_batch(
    activity_repo: ActivityRefinementRepositoryPort,
    raw_documents: RawDocumentReaderPort,
    *,
    sources: list[str] | None = None,
    extractor: StructuredExtractorPort,
    dedup_threshold: float | None = None,
    force: bool = False,
    opportunity_repo: OpportunityRepositoryPort | None = None,
) -> RefinementBatchSummary:
    """공통 활동 문서 전체(또는 `sources`로 지정한 소스만)를 순회하며 대응 raw 문서를 찾아
    구조화 추출·정규화·카테고리 분류·자격조건 구조화를 적용한 뒤, 마지막으로 교차 출처 중복
    제거를 돌린다. `extractor`는 조립 지점에서 받는다 — 도메인이 공급자를 직접 만들지 않는다. 모든 하위 호출이
    그 하나를 공유한다(테스트에서 모킹
    주입, 운영에서는 AI API 호출을 재사용해 세션 오버헤드를 줄이는 부수 효과도 있다).
    `dedup_threshold`를 안 넘기면 `Settings.dedup_similarity_threshold`를 쓴다.

    `force=True`면 스킵 판정을 통째로 건너뛰고 대상 문서를 전부 다시 정제한다 — 원문도 파이프라인
    버전도 그대로인데 결과만 다시 만들고 싶을 때(예: AI 응답이 부실해 다시 뽑고 싶을 때) 쓰는
    운영자 통로다. 정제 단계가 전부 AI 호출이라 건당 비용이 들므로 기본값은 꺼짐이다.

    `opportunity_repo`를 넘기면 정제가 끝난 문서를 canonical 구조로 옮겨 구조화 저장소에도
    기록한다. 안 넘기면 그 경로가 꺼진 것으로 보고 건너뛴다 — 접속 문자열이 없는 상태가 정상이고,
    그때 실패시키면 쓰지 않는 경로 때문에 정제 배치 전체가 멈춘다. 조립은 호출부가 한다
    (`scripts/run_refinement.py`)."""
    # include_unpublished=True — 이 배치 자신이 이미 REVIEW_REQUIRED로 표시한 문서도 다시
    # 정제 대상에 포함해야 한다(위 모듈 docstring "품질 게이트" 절 참고).
    activities, _ = activity_repo.find_many_typed(
        limit=_BATCH_FETCH_LIMIT, include_unpublished=True
    )
    # 품질 게이트 임계값을 하드코딩하지 않고 Settings의 기존 신뢰도 임계값을 그대로 재사용한다.
    confidence_threshold = get_settings().refinement_confidence_threshold

    summary = RefinementBatchSummary()
    # 구조화 저장소에 쓸 대상 — 일시적 실패가 없던 문서만 담는다. 실제 쓰기는 중복 제거가 끝난
    # 뒤에 한 번에 한다(병합 결과가 기회의 출처 목록에 들어가야 한다).
    fully_refined_ids: set[str] = set()
    content_hash_by_id: dict[str, str | None] = {}
    for activity in activities:
        if sources is not None and activity.source not in sources:
            continue
        summary.processed += 1

        raw_doc = raw_documents.find_raw_document(activity.source, activity.source_native_id)
        if raw_doc is None:
            summary.skipped_no_raw.append(activity.opportunity_id)
            continue

        raw_content_hash = raw_doc.get("content_hash")
        if not force and should_skip_refinement(
            refined_from_content_hash=activity.refined_from_content_hash,
            current_content_hash=raw_content_hash,
            refined_by_pipeline_version=activity.refined_by_pipeline_version,
            current_pipeline_version=CURRENT_PROCESSING_VERSION,
        ):
            summary.skipped_unchanged.append(activity.opportunity_id)
            continue

        # 이번 정제 전 상태를 먼저 서명해둔다. 아래에서 계산할 "새 상태"와 비교해 버전을 올릴지
        # 판단한다(둘 다 계산이 끝난 뒤 마지막에 한 번 비교).
        old_signature = build_signature(
            organization=activity.organization,
            application=activity.application,
            benefits=activity.benefits,
            regions=activity.regions,
            tags=activity.tags,
            status=activity.status,
            category=activity.category,
            eligibility_rule=activity.eligibility_rule,
        )
        # 이번 이터레이션에서 실제로 안 바뀐 값(예: 카테고리 분류만 API 에러로 실패)은 기존 값을
        # 그대로 유지한 채 서명을 만든다 — 아래 세 변수를 각 단계 결과로 갱신해나간다.
        new_organization, new_application, new_benefits = (
            activity.organization,
            activity.application,
            activity.benefits,
        )
        new_regions, new_tags, new_status = activity.regions, activity.tags, activity.status
        new_category, new_eligibility_rule = activity.category, activity.eligibility_rule
        # parse_error/api_error는 "다음에 다시 시도하면 성공할 수도 있는" 일시적 실패다(레이트리밋
        # 해소, 모델 응답 안정화 등). 이런 실패가 하나라도 있었으면 아래에서
        # refined_from_content_hash를 갱신하지 않는다 — 갱신해버리면 raw가 그대로인 한 다음
        # 배치의 should_skip_refinement()가 이 문서를 영원히 건너뛰어 실패가 고쳐질 기회 자체가
        # 사라진다. no_text는 다르다 — 원문 자체에 추출할 텍스트가 없다는 뜻이라 raw가 안 바뀌면
        # 재시도해도 결과가 같으므로, no_text만 있는 경우는 그대로 해시를 갱신해 불필요한 재시도를
        # 막는다.
        had_retryable_failure = False

        extraction = extract_structured_fields(activity.source, raw_doc, extractor=extractor)
        if extraction.skipped_reason == "no_text":
            summary.skipped_no_text.append(activity.opportunity_id)
            # 원문 자체가 없어도 품질 판단은 가능하다(오히려 이 경우 자체가 하나의 판단 대상):
            # confidence=None, no_text=True로 넘겨 REVIEW_REQUIRED로 표시한다.
            gate_result = evaluate_quality(
                confidence=None, threshold=confidence_threshold, no_text=True
            )
            activity_repo.apply_publish_status(
                activity.opportunity_id,
                publish_status=gate_result.publish_status,
                quality_issues=gate_result.quality_issues,
            )
            if gate_result.publish_status == PUBLISHED:
                summary.published += 1
            else:
                summary.review_required += 1
        elif extraction.skipped_reason == "parse_error":
            summary.skipped_parse_error.append(activity.opportunity_id)
            had_retryable_failure = True
        elif extraction.skipped_reason == "api_error":
            summary.skipped_api_error.append(activity.opportunity_id)
            had_retryable_failure = True
        else:
            activity_repo.apply_refinement(
                activity.opportunity_id,
                organization=extraction.organization,
                application=extraction.application,
                benefits=extraction.benefits,
                regions=extraction.regions,
                tags=extraction.tags,
                status=extraction.status,
                confidence=extraction.confidence,
            )
            summary.refined += 1
            new_organization, new_application, new_benefits = (
                extraction.organization,
                extraction.application,
                extraction.benefits,
            )
            new_regions, new_tags, new_status = (
                extraction.regions,
                extraction.tags,
                extraction.status,
            )

            # 구조화 추출이 성공했으니 그 신뢰도로 품질 게이트를 돌린다.
            gate_result = evaluate_quality(
                confidence=extraction.confidence, threshold=confidence_threshold, no_text=False
            )
            activity_repo.apply_publish_status(
                activity.opportunity_id,
                publish_status=gate_result.publish_status,
                quality_issues=gate_result.quality_issues,
            )
            if gate_result.publish_status == PUBLISHED:
                summary.published += 1
            else:
                summary.review_required += 1

            # 방금 뽑은 eligibility_description을 그 자리에서 구조화한다. 추출이 스킵된 경우
            # (no_text/parse_error/api_error)는 eligibility_description 자체가 없으므로 여기까지
            # 오지 않는다 — 굳이 시도해서 또 no_text로 낭비하지 않는다.
            eligibility_result = structure_eligibility(
                extraction.eligibility_description, extractor=extractor
            )
            if eligibility_result.skipped_reason is None:
                activity_repo.apply_eligibility_rule(
                    activity.opportunity_id,
                    rule=eligibility_result.rule,
                    confidence=eligibility_result.confidence,
                )
                summary.eligibility_structured += 1
                new_eligibility_rule = eligibility_result.rule
            elif eligibility_result.skipped_reason in ("parse_error", "api_error"):
                had_retryable_failure = True

        category_result = classify_category(activity.source, raw_doc, extractor=extractor)
        if category_result.category is not None:
            activity_repo.apply_category(
                activity.opportunity_id,
                category=category_result.category,
                confidence=category_result.confidence,
            )
            summary.categorized += 1
            new_category = category_result.category
        elif category_result.skipped_reason == "no_text":
            summary.category_skipped_no_text.append(activity.opportunity_id)
        elif category_result.skipped_reason == "parse_error":
            summary.category_skipped_parse_error.append(activity.opportunity_id)
            had_retryable_failure = True
        elif category_result.skipped_reason == "api_error":
            summary.category_skipped_api_error.append(activity.opportunity_id)
            had_retryable_failure = True

        # 새 상태를 서명해 이전과 비교. 값이 하나라도 달라졌으면 버전을 올리고, 그대로면 버전은
        # 유지한다. 버전 갱신은 실제로 반영된 값 기준으로 항상 최신 판단을 반영해야 하므로
        # had_retryable_failure와 무관하게 수행한다.
        new_signature = build_signature(
            organization=new_organization,
            application=new_application,
            benefits=new_benefits,
            regions=new_regions,
            tags=new_tags,
            status=new_status,
            category=new_category,
            eligibility_rule=new_eligibility_rule,
        )
        new_version = (
            activity.refinement_version + 1
            if new_signature != old_signature
            else activity.refinement_version
        )
        if new_version != activity.refinement_version:
            summary.version_bumped.append(activity.opportunity_id)

        # `refined_from_content_hash`는 had_retryable_failure가 없을 때만 최신 raw content_hash로
        # 갱신한다 — 일시적 실패(parse_error/api_error)가 하나라도 있었으면 해시를 그대로 두어,
        # raw가 안 바뀐 채로도 다음 배치에서 다시 시도되게 한다. 버전 자체는(위에서 계산한
        # new_version) 항상 함께 반영한다 — 성공한 하위 작업이 실제로 값을 바꿨다면 그 변경만큼은
        # 버전에 남아야 하기 때문이다.
        if not had_retryable_failure:
            activity_repo.apply_refinement_version(
                activity.opportunity_id,
                content_hash=raw_content_hash,
                version=new_version,
                pipeline_version=CURRENT_PROCESSING_VERSION,
            )
        elif new_version != activity.refinement_version:
            # 일시적 실패가 있었으면 파이프라인 버전도 갱신하지 않는다 — 갱신해버리면 "현재
            # 파이프라인으로 정제 완료"로 기록돼, 해시까지 같아지는 순간 실패한 문서가 스킵
            # 대상이 된다. 해시를 그대로 두는 것과 같은 이유다.
            activity_repo.apply_refinement_version(
                activity.opportunity_id,
                content_hash=activity.refined_from_content_hash,
                version=new_version,
                pipeline_version=activity.refined_by_pipeline_version,
            )

        # 구조화 저장소에 쓸 대상으로 표시해 둔다. 실제 쓰기는 중복 제거가 끝난 뒤에 한 번에
        # 한다(아래) — 병합 결과가 기회의 출처 목록에 들어가야 하기 때문이다. 루프 안에서 쓰면
        # 병합 전 상태가 먼저 저장되고, 병합 뒤에 다시 써야 한다.
        #
        # 일시적 실패가 있었던 문서는 대상에서 뺀다 — 반쯤 정제된 상태를 "정제 완료본"으로
        # 저장하면, 다음 배치가 성공해 덮어쓰기 전까지 그 값이 사용자에게 나간다. 문서 저장소
        # 쪽은 값을 덧칠하는 모델이라 부분 반영이 뜻을 갖지만, 이쪽은 "정제가 끝난 기회"만 담는다.
        if not had_retryable_failure:
            fully_refined_ids.add(activity.opportunity_id)
            content_hash_by_id[activity.opportunity_id] = raw_content_hash

    # 위 루프가 채운 organization 등 최신 상태를 다시 읽어와 교차 출처 중복을 찾는다.
    # `sources` 필터는 여기 적용하지 않는다 — dedup은 정의상 서로 다른 소스를 비교해야 하는
    # 작업이라, 위 루프에서 특정 소스만 재처리했더라도 병합 판단 자체는 항상 전체 문서를 대상으로
    # 해야 한다(그렇지 않으면 sources=["allcon"]처럼 좁혀 돌릴 때 다른 소스와의 중복을 영영 못 찾음).
    # find_many_typed()의 기본값(include_merged=False)을 그대로 쓴다 — 이미 병합된 문서는 어차피
    # dedup.find_duplicate_candidates()도 내부적으로 제외하므로 다시 읽어와도 비교 대상이 안 된다.
    # include_unpublished=True — REVIEW_REQUIRED로 표시된 문서도 중복 판정 대상에서 빠지면 안 된다
    # (공개 여부와 중복 판정은 서로 다른 축).
    threshold = (
        dedup_threshold
        if dedup_threshold is not None
        else get_settings().dedup_similarity_threshold
    )
    refreshed_activities, _ = activity_repo.find_many_typed(
        limit=_BATCH_FETCH_LIMIT, include_unpublished=True
    )
    for candidate in find_duplicate_candidates(refreshed_activities, threshold=threshold):
        merged = activity_repo.merge_documents(
            candidate.primary_opportunity_id,
            candidate.duplicate_opportunity_id,
            confidence=candidate.similarity,
        )
        if merged:
            summary.merged += 1

    # 구조화 저장소에 기록한다. 포트가 없으면 그 경로가 꺼진 것이므로 건너뛴다 — 접속 문자열이
    # 없는 상태가 정상이고, 그때 실패시키면 쓰지 않는 경로 때문에 정제 배치 전체가 멈춘다.
    #
    # 병합이 끝난 뒤에 쓰는 이유: 기회의 출처 목록에 병합 결과가 들어가야 한다. 루프 안에서 쓰면
    # 병합 전 상태를 먼저 저장하고 병합 뒤에 다시 써야 한다.
    if opportunity_repo is not None and fully_refined_ids:
        final_activities, _ = activity_repo.find_many_typed(
            limit=_BATCH_FETCH_LIMIT, include_unpublished=True
        )
        for activity in final_activities:
            if activity.opportunity_id not in fully_refined_ids:
                continue
            opportunity_repo.upsert(
                build_opportunity(
                    activity, content_hash=content_hash_by_id.get(activity.opportunity_id)
                )
            )
            summary.opportunities_written += 1

    return summary
