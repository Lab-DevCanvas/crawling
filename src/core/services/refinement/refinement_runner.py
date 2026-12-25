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
그대로 둔다(정보가 없는데 판단하면 안 됨 — 아래 `_Refinement._stamp()`와 같은 원칙).
**이 배치가 스스로 조회할 때는 항상 `include_unpublished=True`를 쓴다** — 안 그러면 한 번
`REVIEW_REQUIRED`로 표시된 문서가 기본 조회 필터에 걸려 다음 배치부터 영원히 안 보이는(그래서
재정제로 품질이 좋아져도 다시 PUBLISHED로 못 돌아오는) 회귀가 생긴다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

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
from src.core.types.persistence.common_activity import CommonActivity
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
    settings = get_settings()
    summary = RefinementBatchSummary()
    # 구조화 저장소에 쓸 대상과 그 원문 해시. 일시적 실패가 없던 문서만 담는다 — 반쯤 정제된 상태를
    # "정제 완료본"으로 저장하면 다음 배치가 덮어쓰기 전까지 그 값이 사용자에게 나간다.
    refined_hashes: dict[str, str | None] = {}
    for activity in activities:
        if sources is not None and activity.source not in sources:
            continue
        summary.processed += 1
        raw_doc = raw_documents.find_raw_document(activity.source, activity.source_native_id)
        if raw_doc is None:
            summary.skipped_no_raw.append(activity.opportunity_id)
            continue
        content_hash = raw_doc.get("content_hash")
        if not force and should_skip_refinement(
            refined_from_content_hash=activity.refined_from_content_hash,
            current_content_hash=content_hash,
            refined_by_pipeline_version=activity.refined_by_pipeline_version,
            current_pipeline_version=CURRENT_PROCESSING_VERSION,
        ):
            summary.skipped_unchanged.append(activity.opportunity_id)
            continue
        refinement = _Refinement(
            activity_repo,
            extractor,
            summary,
            activity,
            raw_doc,
            # 품질 게이트 임계값은 Settings의 기존 신뢰도 임계값을 그대로 쓴다.
            confidence_threshold=settings.refinement_confidence_threshold,
        )
        if refinement.run():
            refined_hashes[activity.opportunity_id] = content_hash

    threshold = (
        dedup_threshold if dedup_threshold is not None else settings.dedup_similarity_threshold
    )
    _merge_duplicates(activity_repo, summary, threshold=threshold)
    # 접속 문자열이 없어 포트가 없는 상태는 정상이다. 그때 실패시키면 쓰지 않는 경로 때문에 정제
    # 배치 전체가 멈춘다.
    if opportunity_repo is not None and refined_hashes:
        _write_opportunities(activity_repo, opportunity_repo, summary, refined_hashes)
    return summary


class _Refinement:
    """문서 하나의 정제. 단계마다 성공한 만큼 반영하고, 끝에 버전을 한 번 정한다."""

    def __init__(
        self,
        repo: ActivityRefinementRepositoryPort,
        extractor: StructuredExtractorPort,
        summary: RefinementBatchSummary,
        activity: CommonActivity,
        raw_doc: dict,
        *,
        confidence_threshold: float,
    ) -> None:
        self._repo, self._extractor, self._summary = repo, extractor, summary
        self._activity, self._raw = activity, raw_doc
        self._id = activity.opportunity_id
        self._threshold = confidence_threshold
        #: 다시 하면 성공할 수도 있는 실패(응답 파싱·API 호출)가 있었는가. 원문에 글이 없는 것은
        #: 다시 해도 같으므로 여기 들지 않는다.
        self._retryable = False
        #: 지금 반영된 값. 단계가 성공할 때마다 바뀌고, 실패한 단계의 값은 앞선 것이 남는다.
        self._state: dict[str, Any] = {
            "organization": activity.organization,
            "application": activity.application,
            "benefits": activity.benefits,
            "regions": activity.regions,
            "tags": activity.tags,
            "status": activity.status,
            "category": activity.category,
            "eligibility_rule": activity.eligibility_rule,
        }

    def run(self) -> bool:
        """정제하고, 일시적 실패 없이 끝났는지 돌려준다."""
        before = build_signature(**self._state)
        self._extract()
        self._classify()
        self._stamp(changed=build_signature(**self._state) != before)
        return not self._retryable

    def _extract(self) -> None:
        extraction = extract_structured_fields(
            self._activity.source, self._raw, extractor=self._extractor
        )
        if extraction.skipped_reason == "no_text":
            self._summary.skipped_no_text.append(self._id)
            # 원문이 없어도 품질 판단은 가능하다. 오히려 그 사실 자체가 판단 대상이다.
            self._gate(confidence=None, no_text=True)
            return
        if extraction.skipped_reason == "parse_error":
            self._summary.skipped_parse_error.append(self._id)
            self._retryable = True
            return
        if extraction.skipped_reason == "api_error":
            self._summary.skipped_api_error.append(self._id)
            self._retryable = True
            return
        values: dict[str, Any] = {
            "organization": extraction.organization,
            "application": extraction.application,
            "benefits": extraction.benefits,
            "regions": extraction.regions,
            "tags": extraction.tags,
            "status": extraction.status,
        }
        self._repo.apply_refinement(self._id, **values, confidence=extraction.confidence)
        self._summary.refined += 1
        self._state.update(values)
        self._gate(confidence=extraction.confidence, no_text=False)
        self._structure_eligibility(extraction.eligibility_description)

    def _gate(self, *, confidence: float | None, no_text: bool) -> None:
        """공개해도 되는 품질인지 판정해 반영한다."""
        result = evaluate_quality(confidence=confidence, threshold=self._threshold, no_text=no_text)
        self._repo.apply_publish_status(
            self._id, publish_status=result.publish_status, quality_issues=result.quality_issues
        )
        if result.publish_status == PUBLISHED:
            self._summary.published += 1
        else:
            self._summary.review_required += 1

    def _structure_eligibility(self, description: str | None) -> None:
        """방금 뽑은 자격 설명을 구조로 바꾼다. 추출이 실패한 문서는 설명이 없어 부르지 않는다."""
        result = structure_eligibility(description, extractor=self._extractor)
        if result.skipped_reason is None:
            self._repo.apply_eligibility_rule(
                self._id, rule=result.rule, confidence=result.confidence
            )
            self._summary.eligibility_structured += 1
            self._state["eligibility_rule"] = result.rule
        elif result.skipped_reason in ("parse_error", "api_error"):
            self._retryable = True

    def _classify(self) -> None:
        result = classify_category(self._activity.source, self._raw, extractor=self._extractor)
        if result.category is not None:
            self._repo.apply_category(
                self._id, category=result.category, confidence=result.confidence
            )
            self._summary.categorized += 1
            self._state["category"] = result.category
        elif result.skipped_reason == "no_text":
            self._summary.category_skipped_no_text.append(self._id)
        elif result.skipped_reason == "parse_error":
            self._summary.category_skipped_parse_error.append(self._id)
            self._retryable = True
        elif result.skipped_reason == "api_error":
            self._summary.category_skipped_api_error.append(self._id)
            self._retryable = True

    def _stamp(self, *, changed: bool) -> None:
        """버전과, 무엇을 보고 정제했는지를 적는다. 값이 하나라도 달라졌으면 버전을 올린다.

        일시적 실패가 있었으면 원문 해시와 파이프라인 버전을 앞선 것으로 둔다. 새 값을 적으면 원문이
        그대로인 한 다음 배치가 이 문서를 영원히 건너뛰어 실패가 고쳐질 기회가 사라진다. 버전은 그때도
        올린다 — 성공한 단계가 바꾼 값은 버전에 남아야 한다.
        """
        version = self._activity.refinement_version + int(changed)
        if changed:
            self._summary.version_bumped.append(self._id)
        if not self._retryable:
            self._repo.apply_refinement_version(
                self._id,
                content_hash=self._raw.get("content_hash"),
                version=version,
                pipeline_version=CURRENT_PROCESSING_VERSION,
            )
        elif changed:
            self._repo.apply_refinement_version(
                self._id,
                content_hash=self._activity.refined_from_content_hash,
                version=version,
                pipeline_version=self._activity.refined_by_pipeline_version,
            )


def _merge_duplicates(
    repo: ActivityRefinementRepositoryPort, summary: RefinementBatchSummary, *, threshold: float
) -> None:
    """출처가 다른 같은 공고를 합친다. 방금 반영한 값을 봐야 하므로 원장을 다시 읽는다.

    `sources`로 좁힌 배치에서도 **전체 문서**를 본다. 서로 다른 출처를 견주는 일이라, 좁히면 다른
    출처와의 중복을 영영 찾지 못한다. 검토 대기 문서도 포함한다 — 공개 여부와 중복은 다른 판단이다.
    """
    activities, _ = repo.find_many_typed(limit=_BATCH_FETCH_LIMIT, include_unpublished=True)
    for candidate in find_duplicate_candidates(activities, threshold=threshold):
        if repo.merge_documents(
            candidate.primary_opportunity_id,
            candidate.duplicate_opportunity_id,
            confidence=candidate.similarity,
        ):
            summary.merged += 1


def _write_opportunities(
    repo: ActivityRefinementRepositoryPort,
    opportunity_repo: OpportunityRepositoryPort,
    summary: RefinementBatchSummary,
    refined_hashes: dict[str, str | None],
) -> None:
    """정제가 끝난 문서를 구조화 저장소에 쓴다. 출처 목록에 병합 결과가 들어가도록 병합 뒤에 부른다."""
    activities, _ = repo.find_many_typed(limit=_BATCH_FETCH_LIMIT, include_unpublished=True)
    for activity in activities:
        if activity.opportunity_id not in refined_hashes:
            continue
        opportunity_repo.upsert(
            build_opportunity(activity, content_hash=refined_hashes[activity.opportunity_id])
        )
        summary.opportunities_written += 1
