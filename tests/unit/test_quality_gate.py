"""
evaluate_quality()(src/core/services/refinement/quality_gate.py) 최소 단위 테스트 — 품질 게이트의
해피/엣지 케이스(no_text 우선순위, confidence=None 처리, 임계값 경계값)를 다룬다.
"""

from src.core.services.refinement.quality_gate import (
    HIDDEN,
    PUBLISHED,
    REVIEW_REQUIRED,
    evaluate_quality,
)


def test_no_text_is_review_required_regardless_of_confidence():
    """정제할 원문 텍스트 자체가 없으면(구조화 추출의 skipped_reason="no_text") confidence 값과
    무관하게 REVIEW_REQUIRED다."""
    result = evaluate_quality(confidence=None, threshold=0.75, no_text=True)

    assert result.publish_status == REVIEW_REQUIRED
    assert "no_text" in result.quality_issues


def test_confidence_none_without_no_text_is_published():
    """아직 정제 자체를 한 번도 안 한 문서(confidence=None, no_text=False)는 PUBLISHED —
    "정보가 없다"를 "품질이 나쁘다"로 취급하지 않는다는 품질 게이트의 기본 원칙."""
    result = evaluate_quality(confidence=None, threshold=0.75, no_text=False)

    assert result.publish_status == PUBLISHED
    assert result.quality_issues == []


def test_confidence_below_threshold_is_review_required():
    result = evaluate_quality(confidence=0.5, threshold=0.75, no_text=False)

    assert result.publish_status == REVIEW_REQUIRED
    assert "low_confidence" in result.quality_issues


def test_confidence_at_or_above_threshold_is_published():
    result = evaluate_quality(confidence=0.75, threshold=0.75, no_text=False)

    assert result.publish_status == PUBLISHED
    assert result.quality_issues == []


def test_confidence_just_below_threshold_boundary():
    result = evaluate_quality(confidence=0.7499, threshold=0.75, no_text=False)

    assert result.publish_status == REVIEW_REQUIRED


def test_confidence_of_one_is_always_published():
    result = evaluate_quality(confidence=1.0, threshold=0.75, no_text=False)

    assert result.publish_status == PUBLISHED


def test_published_result_never_carries_quality_issues():
    result = evaluate_quality(confidence=0.9, threshold=0.75, no_text=False)

    assert result.quality_issues == []


def test_hidden_is_not_automatically_assigned():
    """HIDDEN은 이번 라운드에서 evaluate_quality()가 자동으로 매기지 않는다 — 관리자 수동 지정용
    (PATCH /activities/{activity_id}/publish-status 몫). 어떤 입력을 줘도 HIDDEN이 나오면 안 된다."""
    for confidence in (None, 0.0, 0.5, 0.75, 1.0):
        for no_text in (True, False):
            result = evaluate_quality(confidence=confidence, threshold=0.75, no_text=no_text)
            assert result.publish_status != HIDDEN
