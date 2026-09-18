"""
교차 출처 중복 제거(src/core/services/refinement/dedup.py) 테스트 — 해피/엣지 케이스.
"""

from datetime import UTC, datetime

from src.core.services.refinement.dedup import find_duplicate_candidates, title_similarity
from src.core.types.persistence.common_activity import CommonActivity, OrganizationInfo

_NOW = datetime.now(UTC)


def _activity(
    *,
    opportunity_id: str,
    source: str,
    title: str | None,
    organization: OrganizationInfo | None = None,
    merged_into: str | None = None,
) -> CommonActivity:
    return CommonActivity(
        opportunity_id=opportunity_id,
        title=title,
        source=source,
        source_native_id=opportunity_id.split(":", 1)[1],
        category="contest",
        detail_url=None,
        summary=None,
        period_status="ongoing",
        period_start=None,
        period_end=None,
        raw_period_text=None,
        first_collected_at=_NOW,
        last_seen_at=_NOW,
        organization=organization,
        merged_into=merged_into,
    )


# ── title_similarity ─────────────────────────────────────────────────────


def test_identical_titles_have_similarity_one():
    assert title_similarity("2026 AI 아이디어 공모전", "2026 AI 아이디어 공모전") == 1.0


def test_similarity_ignores_case_and_extra_whitespace():
    assert title_similarity("2026 AI 공모전", "  2026   ai   공모전  ") == 1.0


def test_completely_different_titles_have_low_similarity():
    assert title_similarity("청년 창업 지원금", "대학생 해외 인턴십") < 0.5


def test_empty_or_none_title_returns_zero():
    assert title_similarity(None, "제목") == 0.0
    assert title_similarity("제목", "") == 0.0
    assert title_similarity(None, None) == 0.0


# ── find_duplicate_candidates ────────────────────────────────────────────


def test_same_title_different_sources_is_a_candidate():
    activities = [
        _activity(
            opportunity_id="linkareer:1", source="linkareer", title="2026 AI 아이디어 공모전"
        ),
        _activity(
            opportunity_id="campuspick:9", source="campuspick", title="2026 AI 아이디어 공모전"
        ),
    ]

    candidates = find_duplicate_candidates(activities, threshold=0.85)

    assert len(candidates) == 1
    assert candidates[0].similarity == 1.0
    assert {candidates[0].primary_opportunity_id, candidates[0].duplicate_opportunity_id} == {
        "linkareer:1",
        "campuspick:9",
    }


def test_same_source_pair_is_never_a_candidate():
    """같은 소스끼리는 수집 단계에서 이미 dedup됐으므로 비교 대상이 아니다."""
    activities = [
        _activity(opportunity_id="linkareer:1", source="linkareer", title="같은 제목"),
        _activity(opportunity_id="linkareer:2", source="linkareer", title="같은 제목"),
    ]

    assert find_duplicate_candidates(activities, threshold=0.85) == []


def test_below_threshold_is_not_a_candidate():
    activities = [
        _activity(opportunity_id="linkareer:1", source="linkareer", title="2026 AI 공모전"),
        _activity(opportunity_id="campuspick:9", source="campuspick", title="완전히 다른 이야기"),
    ]

    assert find_duplicate_candidates(activities, threshold=0.85) == []


def test_conflicting_organizations_disqualify_even_with_identical_titles():
    """제목이 똑같아도(예: 매년 반복되는 흔한 이름) 기관이 서로 다르면 병합 후보에서 제외한다."""
    activities = [
        _activity(
            opportunity_id="linkareer:1",
            source="linkareer",
            title="청년 인턴 채용",
            organization=OrganizationInfo(name="A재단", evidence="e"),
        ),
        _activity(
            opportunity_id="campuspick:9",
            source="campuspick",
            title="청년 인턴 채용",
            organization=OrganizationInfo(name="B재단", evidence="e"),
        ),
    ]

    assert find_duplicate_candidates(activities, threshold=0.85) == []


def test_missing_organization_on_either_side_does_not_block_matching():
    """한쪽이라도 기관 정보가 없으면 제목 유사도만으로 판단을 진행한다(정보 부족을 병합 거부
    사유로 쓰지 않는다)."""
    activities = [
        _activity(
            opportunity_id="linkareer:1",
            source="linkareer",
            title="2026 AI 아이디어 공모전",
            organization=OrganizationInfo(name="A재단", evidence="e"),
        ),
        _activity(
            opportunity_id="campuspick:9",
            source="campuspick",
            title="2026 AI 아이디어 공모전",
            organization=None,
        ),
    ]

    assert len(find_duplicate_candidates(activities, threshold=0.85)) == 1


def test_already_merged_documents_are_excluded_from_candidate_pool():
    """이미 다른 문서에 흡수된 복제본은 또 다른 문서와 짝지어지지 않는다(연쇄 병합 방지)."""
    activities = [
        _activity(opportunity_id="linkareer:1", source="linkareer", title="같은 제목"),
        _activity(
            opportunity_id="campuspick:9",
            source="campuspick",
            title="같은 제목",
            merged_into="linkareer:1",
        ),
        _activity(opportunity_id="allcon:5", source="allcon", title="같은 제목"),
    ]

    candidates = find_duplicate_candidates(activities, threshold=0.85)

    # campuspick:9는 이미 병합됐으므로 제외되고, linkareer:1 <-> allcon:5만 후보가 된다
    assert len(candidates) == 1
    assert "campuspick:9" not in (
        candidates[0].primary_opportunity_id,
        candidates[0].duplicate_opportunity_id,
    )


def test_primary_is_chosen_deterministically_by_opportunity_id_sort_order():
    activities = [
        _activity(opportunity_id="zzz_source:1", source="zzz_source", title="같은 제목"),
        _activity(opportunity_id="aaa_source:1", source="aaa_source", title="같은 제목"),
    ]

    candidates = find_duplicate_candidates(activities, threshold=0.85)

    assert candidates[0].primary_opportunity_id == "aaa_source:1"
    assert candidates[0].duplicate_opportunity_id == "zzz_source:1"


def test_a_primary_can_absorb_multiple_duplicates_from_different_sources():
    """한 활동이 3개 이상 소스에 올라온 경우, primary가 여러 복제본을 순차로 흡수할 수 있어야
    한다(이미 한 번 흡수했다고 후보 생성에서 제외되면 안 됨)."""
    activities = [
        _activity(opportunity_id="linkareer:1", source="linkareer", title="같은 제목"),
        _activity(
            opportunity_id="campuspick:1",
            source="campuspick",
            title="같은 제목",
            merged_into="linkareer:1",
        ),
        _activity(opportunity_id="allcon:1", source="allcon", title="같은 제목"),
    ]

    candidates = find_duplicate_candidates(activities, threshold=0.85)

    assert len(candidates) == 1
    assert (
        candidates[0].primary_opportunity_id == "allcon:1"
        or candidates[0].duplicate_opportunity_id == "allcon:1"
    )


def test_empty_activity_list_returns_no_candidates():
    assert find_duplicate_candidates([], threshold=0.85) == []


# ── 서브에이전트 검수(B2)에서 재현된 오탐 사례 — 회귀 테스트 ───────────────────────


def test_different_years_in_title_disqualify_even_above_threshold():
    activities = [
        _activity(opportunity_id="a:1", source="a", title="2026 청년 채용"),
        _activity(opportunity_id="b:1", source="b", title="2027 청년 채용"),
    ]
    assert title_similarity("2026 청년 채용", "2027 청년 채용") >= 0.85  # 전제 확인
    assert find_duplicate_candidates(activities, threshold=0.85) == []


def test_different_seasons_in_title_disqualify_even_above_threshold():
    activities = [
        _activity(opportunity_id="a:1", source="a", title="2026 하계 인턴십"),
        _activity(opportunity_id="b:1", source="b", title="2026 동계 인턴십"),
    ]
    assert find_duplicate_candidates(activities, threshold=0.85) == []


def test_different_regions_in_title_disqualify_even_above_threshold():
    activities = [
        _activity(opportunity_id="a:1", source="a", title="경기도 일자리 박람회"),
        _activity(opportunity_id="b:1", source="b", title="경상남도 일자리 박람회"),
    ]
    assert find_duplicate_candidates(activities, threshold=0.85) == []


def test_same_year_season_region_does_not_get_falsely_disqualified():
    """충돌 검사가 과도해서 진짜 중복까지 막으면 안 된다 — 같은 신호를 가진 쌍은 여전히
    병합돼야 한다."""
    activities = [
        _activity(opportunity_id="a:1", source="a", title="2026 하계 서울 인턴십"),
        _activity(opportunity_id="b:1", source="b", title="2026 하계 서울 인턴십"),
    ]
    assert len(find_duplicate_candidates(activities, threshold=0.85)) == 1


def test_one_sided_temporal_or_region_signal_does_not_block_merge():
    """한쪽만 연도/지역 정보를 담고 있으면(정보 비대칭) 병합 거부 사유로 쓰지 않는다."""
    base_title = "전국 청년 창업 아이디어 경진대회 참가자 모집"
    activities = [
        _activity(opportunity_id="a:1", source="a", title=base_title),
        _activity(opportunity_id="b:1", source="b", title=f"2026 {base_title}"),
    ]
    assert title_similarity(activities[0].title, activities[1].title) >= 0.85  # 전제 확인
    assert len(find_duplicate_candidates(activities, threshold=0.85)) == 1
