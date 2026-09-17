"""
REQ-F-014 품질 게이트 — REQ-F-008(구조화 추출) 결과를 바탕으로 이 문서를 일반 사용자에게
노출할지(`publish_status`) 결정한다.

PM 인터뷰 결정(`logs/opportunity-collector.md` 2단계 인터뷰 #7·#8·#9, 재질문 없이 그대로 따름):

1. `publish_status`는 `PUBLISHED`/`REVIEW_REQUIRED`/`HIDDEN` 3종. 이 게이트는
   `PUBLISHED`/`REVIEW_REQUIRED`만 자동으로 매긴다 — `HIDDEN`은 관리자가 수동으로 지정하는
   용도로 남겨둔다(사람이 검토·수정하는 관리 화면은 REQ-F-027, `PATCH
   /activities/{activity_id}/publish-status`로 구현됨 — `src/api/services/activity_service.py`의
   `set_publish_status()` 참고).
2. 품질이 낮으면(정제 신뢰도가 임계값 미만) `REVIEW_REQUIRED`. 임계값은 하드코딩하지 않고
   `Settings.refinement_confidence_threshold`(기본 0.75)를 그대로 재사용한다.
3. 필수 정보가 부족하면(`structured_extraction.py`의 `extract_raw_text()`가 빈 문자열을
   반환해 애초에 정제할 원문 텍스트 자체가 없었던 경우, `skipped_reason="no_text"`) 역시
   `REVIEW_REQUIRED`.
4. **아직 정제되지 않은 문서(`confidence`가 `None`, 즉 REQ-F-008 배치가 아직 한 번도 안 돈
   문서)는 `PUBLISHED`로 둔다** — 엔지니어링 판단(이미 결정됨): "정보가 없다"를 "품질이
   나쁘다"로 취급하지 않는다. 0단계 `SourceConfigRepository.is_enabled()`가 소스 미등록 시
   `True`를 반환하는 것과 같은 "레코드 없음 = 안전한 기본값" 원칙을 그대로 따른다.

`quality_issues`는 사람이 REQ-F-027 관리 화면(`GET /activities/review-queue`)에서 왜
REVIEW_REQUIRED로 표시됐는지 바로 알 수 있도록 사유를 문자열 목록으로 남긴다 — `PUBLISHED`면
항상 빈 리스트다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

PUBLISHED = "PUBLISHED"
REVIEW_REQUIRED = "REVIEW_REQUIRED"
HIDDEN = "HIDDEN"  # evaluate_quality()는 절대 자동으로 매기지 않는다 — 관리자 수동 지정 전용(REQ-F-027)


@dataclass
class QualityGateResult:
    publish_status: str
    quality_issues: list[str] = field(default_factory=list)


def evaluate_quality(*, confidence: float | None, threshold: float, no_text: bool) -> QualityGateResult:
    """REQ-F-008 정제 결과 하나에 대해 `publish_status`/`quality_issues`를 판정한다.

    `no_text`가 `confidence`보다 먼저 검사된다 — 원문 자체가 없으면(`skipped_reason="no_text"`)
    애초에 `confidence`를 계산할 근거 자체가 없어서다(호출부는 이 경우 `confidence=None`을
    넘기는 것이 자연스럽지만, 방어적으로 둘 다 확인한다).

    `confidence is None`(아직 정제 안 됨)은 `no_text`와 다르다 — `no_text`는 "정제를 시도했지만
    원문이 없어서 실패"고, `confidence is None`은 "정제 자체를 아직 시도한 적 없음"이다. 후자는
    PUBLISHED(위 클래스 docstring #4), 전자는 REVIEW_REQUIRED다.
    """
    issues: list[str] = []

    if no_text:
        issues.append("no_text")
        return QualityGateResult(publish_status=REVIEW_REQUIRED, quality_issues=issues)

    if confidence is None:
        return QualityGateResult(publish_status=PUBLISHED, quality_issues=[])

    if confidence < threshold:
        issues.append("low_confidence")
        return QualityGateResult(publish_status=REVIEW_REQUIRED, quality_issues=issues)

    return QualityGateResult(publish_status=PUBLISHED, quality_issues=[])
