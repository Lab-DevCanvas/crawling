"""
교차 출처 중복 제거(src/core/services/refinement/dedup.py) 테스트 — 해피/엣지 케이스.
"""

from datetime import UTC, datetime, timedelta

import pytest

from src.core.services.refinement.dedup import (
    find_duplicate_candidates,
    find_mismatched_reposts,
    find_same_source_repost_candidates,
    title_similarity,
)
from src.core.types.persistence.common_activity import CommonActivity, OrganizationInfo
from src.core.types.persistence.repost_subject import RepostSubject

_NOW = datetime.now(UTC)


def _activity(
    *,
    opportunity_id: str,
    source: str,
    title: str | None,
    organization: OrganizationInfo | None = None,
    merged_into: str | None = None,
    period_end: str | None = None,
    category: str = "contest",
    first_collected_at: datetime | None = None,
) -> CommonActivity:
    return CommonActivity(
        opportunity_id=opportunity_id,
        title=title,
        source=source,
        source_native_id=(opportunity_id or "x:0").split(":", 1)[1],
        category=category,
        detail_url=None,
        summary=None,
        period_status="ongoing",
        period_start=None,
        period_end=period_end,
        raw_period_text=None,
        first_collected_at=first_collected_at or _NOW,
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


@pytest.mark.parametrize("notation", ["(주)가나다", "주식회사 가나다", "㈜가나다", "가나다(주)"])
def test_a_corporate_notation_is_not_a_different_organization(notation):
    """소스마다 법인 표기가 달라, 글자 그대로 비교하면 같은 공고를 묶지 못한다."""
    activities = [
        _activity(
            opportunity_id=f"{source}:1",
            source=source,
            title="청년 인턴 채용",
            organization=OrganizationInfo(name=name, evidence="e"),
        )
        for source, name in (("linkareer", "가나다"), ("campuspick", notation))
    ]

    assert len(find_duplicate_candidates(activities, threshold=0.85)) == 1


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


# ── 제목 유사도만으로는 걸러지지 않는 오탐 사례 — 회귀 테스트 ───────────────────────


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


# ── find_same_source_repost_candidates ───────────────────────────────────
#
# 같은 소스가 같은 모집을 다시 올리는 것은 upsert가 막아 주지 않는다 — 원본 ID가 새로 붙기
# 때문이다. 2026-12-12 측정에서 한 모집이 링커리어 대외활동 하나에서 21~26건까지 쌓여 있었다.

_TITLE = "일본어는 핑계고 6기 신입부원 모집"


def _repost(opportunity_id: str, *, days: int, title: str = _TITLE, **kwargs) -> RepostSubject:
    """같은 모집이 `days`일 뒤에 다시 올라온 문서."""
    values = {"category": "activity", "period_end": "2026-11-20"} | kwargs
    return RepostSubject(
        opportunity_id=opportunity_id,
        source=opportunity_id.split(":", 1)[0],
        title=title,
        first_collected_at=_NOW + timedelta(days=days),
        **values,
    )


def test_reposts_of_the_same_recruitment_are_grouped_under_the_earliest():
    """뿌리는 **가장 먼저 수집된 것**이다 — 그 선택은 수집 순서에만 의존한다."""
    late = _repost("linkareer_activity:300", days=5)
    early = _repost("linkareer_activity:100", days=0)
    middle = _repost("linkareer_activity:200", days=2)

    found = find_same_source_repost_candidates([late, early, middle])

    assert {c.duplicate_opportunity_id for c in found} == {
        "linkareer_activity:200",
        "linkareer_activity:300",
    }
    assert {c.primary_opportunity_id for c in found} == {"linkareer_activity:100"}


def test_running_it_twice_on_the_same_input_gives_the_same_answer():
    """같은 입력이면 같은 답 — 뿌리가 실행마다 바뀌면 되돌리기가 꼬인다."""
    items = [_repost("linkareer_activity:200", days=2), _repost("linkareer_activity:100", days=0)]

    first = find_same_source_repost_candidates(items)
    second = find_same_source_repost_candidates(list(reversed(items)))

    assert first == second


def test_a_different_deadline_is_a_different_round():
    """마감일이 다르면 다른 회차다 — 제목이 같아도 묶지 않는다."""
    found = find_same_source_repost_candidates(
        [
            _repost("linkareer_activity:100", days=0, period_end="2026-11-20"),
            _repost("linkareer_activity:200", days=2, period_end="2026-12-20"),
        ]
    )

    assert found == []


def test_short_titles_are_not_grouped():
    """짧은 제목은 서로 다른 공고에서도 우연히 같아진다."""
    found = find_same_source_repost_candidates(
        [
            _repost("linkareer_activity:100", days=0, title="모집 공고"),
            _repost("linkareer_activity:200", days=2, title="모집 공고"),
        ]
    )

    assert found == []


def test_documents_from_different_sources_are_left_to_the_cross_source_rule():
    """이 함수는 **같은 소스만** 본다 — 소스가 걸친 판정은 보류 중이다."""
    found = find_same_source_repost_candidates(
        [
            _repost("linkareer_activity:100", days=0),
            _repost("allforyoung:900", days=1),
        ]
    )

    assert found == []


def test_already_merged_documents_are_skipped():
    """이미 흡수된 문서를 다시 뿌리로 세우면 사슬이 꼬인다."""
    found = find_same_source_repost_candidates(
        [
            _repost("linkareer_activity:100", days=0, merged_into="linkareer_activity:1"),
            _repost("linkareer_activity:200", days=2),
        ]
    )

    assert found == []


_POLICY = "전세보증금반환보증 보증료 지원사업"


def _policy(number: int, organization: str, region: str, **kwargs) -> RepostSubject:
    values = {"category": "youth-policy", "title": _POLICY, "days": number} | kwargs
    return _repost(f"youthcenter:{number}", organization=organization, regions=(region,), **values)


@pytest.mark.parametrize("category", ["youth-policy", "housing", "job", "처음 보는 분류"])
def test_the_same_program_name_in_another_place_is_another_program(category):
    """충청남도와 경상북도가 같은 이름으로 낸 사업을 묶으면 한 지역의 공고가 목록에서 사라진다."""
    found = find_same_source_repost_candidates(
        [
            _policy(1, "충청남도 도시건축과", "CHUNGNAM", category=category),
            _policy(2, "경상북도 지방정부전략국", "GYEONGBUK", category=category),
        ]
    )

    assert found == []


def test_cities_of_one_province_are_told_apart():
    found = find_same_source_repost_candidates(
        [
            _policy(1, "강원특별자치도 강릉시", "GANGWON"),
            _policy(2, "강원특별자치도 삼척시", "GANGWON"),
        ]
    )

    assert found == []


def test_a_different_department_of_the_same_government_is_the_same_program():
    """담당 부서는 올릴 때마다 다르게 적힌다."""
    found = find_same_source_repost_candidates(
        [
            _policy(1, "경상북도", "GYEONGBUK"),
            _policy(2, "경상북도 지방정부전략국", "GYEONGBUK"),
        ]
    )

    assert [one.duplicate_opportunity_id for one in found] == ["youthcenter:2"]


def test_an_organizer_who_spells_the_name_differently_is_still_one_recruitment():
    found = find_same_source_repost_candidates(
        [
            _repost("linkareer_activity:100", days=0, organization="서울메아리"),
            _repost("linkareer_activity:200", days=2, organization="메아리 등산동아리"),
        ]
    )

    assert len(found) == 1


def test_wrongly_merged_documents_are_found():
    root = _policy(1, "충청남도 도시건축과", "CHUNGNAM")
    wrong = _policy(2, "경상북도", "GYEONGBUK", merged_into=root.opportunity_id)
    right = _policy(3, "충청남도", "CHUNGNAM", merged_into=root.opportunity_id)
    other_source = _repost("bokjiro:4", days=4, category="housing", merged_into="youthcenter:1")
    orphan = _policy(5, "제주특별자치도", "JEJU", merged_into="youthcenter:999")

    found = find_mismatched_reposts([root, wrong, right, other_source, orphan])

    assert found == [wrong.opportunity_id]
