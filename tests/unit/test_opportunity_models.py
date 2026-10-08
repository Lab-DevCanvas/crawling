"""
`src/core/types/opportunity/models.py`(canonical Opportunity 구조) 계약 테스트.

역할/범위: 필드 하나하나가 옳은지가 아니라 **구조가 지켜야 하는 성질**을 고정한다 —
저장하지 않기로 한 값이 필드로 새어 들어오지 않는가, 한 사실이 두 자리에 있지 않은가,
상태 계산이 기간의 모든 경우를 덮는가.
"""

from dataclasses import fields as dataclass_fields
from datetime import date

import pytest

from src.core.types.opportunity.enums import (
    OpportunityStatus,
    OpportunityType,
    PeriodType,
    RegionType,
)
from src.core.types.opportunity.models import (
    Eligibility,
    JobDetails,
    Opportunity,
    OpportunitySource,
    Period,
    compute_status,
)


def _field_names(cls) -> set[str]:
    return {f.name for f in dataclass_fields(cls)}


# ── 저장하지 않기로 한 값 ──────────────────────────────────────────────────


def test_status_is_not_a_stored_field():
    """모집 상태는 계산값이다. 필드로 두면 어제 `OPEN`이던 공고가 오늘도 `OPEN`으로 남는다.

    이름이 비슷한 필드가 실수로 들어오는 것까지 막는다 — `status`, `opportunity_status` 등.
    """
    names = _field_names(Opportunity)
    assert "status" not in names
    assert "opportunity_status" not in names
    # 공개 여부(`quality.publish_status`)는 계산값이 아니라 품질 게이트가 **판정해 저장하는** 값이라
    # 별개다. 최상위에 status 계열 필드가 새로 생기면 여기서 잡힌다.
    assert not [n for n in names if n.endswith("_status")]


# ── 한 사실은 한 자리에만 ──────────────────────────────────────────────────


def test_experience_lives_only_in_eligibility():
    """경력은 "지원할 수 있는가"의 조건이므로 자격조건에만 둔다. 채용 상세에도 두면 두 값이
    어긋날 때 어느 쪽이 맞는지 알 수 없다."""
    assert "experience_type" in _field_names(Eligibility)
    assert "min_experience_years" in _field_names(Eligibility)
    assert "experience_type" not in _field_names(JobDetails)
    assert "min_experience_years" not in _field_names(JobDetails)


def test_regions_live_only_at_the_top_level():
    """지역은 최상위 한 곳에만 두고 용도는 구분값으로 가른다 — 자격조건이나 채용 상세가 각자
    지역 필드를 들고 있으면 같은 사실이 세 자리에 흩어진다."""
    assert "regions" in _field_names(Opportunity)
    for holder in (Eligibility, JobDetails):
        assert not [n for n in _field_names(holder) if "region" in n], holder.__name__


def test_prize_amounts_live_only_in_benefits():
    """상금 금액은 혜택 안에만 둔다."""
    top_level = _field_names(Opportunity)
    assert not [n for n in top_level if "amount" in n or "prize" in n]


def test_raw_content_is_referenced_not_copied():
    """원문은 문서 저장소에 두고 참조만 갖는다 — 구조를 고정할 수 없는 값을 구조화 저장소에
    복사하면 양쪽이 어긋난다."""
    assert "raw_ref" in _field_names(OpportunitySource)
    assert "raw_content" not in _field_names(OpportunitySource)
    assert "raw_data" not in _field_names(Opportunity)


# ── 상태 계산 ─────────────────────────────────────────────────────────────

_TODAY = date(2026, 9, 29)


@pytest.mark.parametrize(
    ("period", "expected"),
    [
        (Period(period_type=PeriodType.ALWAYS_OPEN), OpportunityStatus.ALWAYS_OPEN),
        (Period(period_type=PeriodType.UNSPECIFIED), OpportunityStatus.UNKNOWN),
        # 기간 종류는 FIXED인데 날짜가 없다 — 추출이 덜 된 상태라 추측하지 않는다.
        (Period(period_type=PeriodType.FIXED), OpportunityStatus.UNKNOWN),
        (
            Period(
                period_type=PeriodType.FIXED,
                application_start_date=date(2026, 10, 1),
                application_end_date=date(2026, 10, 31),
            ),
            OpportunityStatus.UPCOMING,
        ),
        (
            Period(
                period_type=PeriodType.FIXED,
                application_start_date=date(2026, 9, 1),
                application_end_date=date(2026, 9, 30),
            ),
            OpportunityStatus.OPEN,
        ),
        (
            Period(
                period_type=PeriodType.FIXED,
                application_start_date=date(2026, 8, 1),
                application_end_date=date(2026, 8, 31),
            ),
            OpportunityStatus.CLOSED,
        ),
        # 마감일만 있고 시작일이 없어도 마감 판정은 할 수 있다.
        (
            Period(period_type=PeriodType.FIXED, application_end_date=date(2026, 8, 31)),
            OpportunityStatus.CLOSED,
        ),
        # 시작일만 있고 지났으면 모집중으로 본다(마감일을 모르니 닫혔다고 단정하지 않는다).
        (
            Period(period_type=PeriodType.FIXED, application_start_date=date(2026, 9, 1)),
            OpportunityStatus.OPEN,
        ),
    ],
)
def test_compute_status_covers_every_period_shape(period, expected):
    assert compute_status(period, _TODAY) is expected


def test_boundary_days_are_inclusive():
    """시작일과 마감일 당일은 모집중이다 — 마감일 당일에 지원할 수 없으면 사용자가 하루를 잃는다."""
    opens_today = Period(
        period_type=PeriodType.FIXED,
        application_start_date=_TODAY,
        application_end_date=date(2026, 10, 31),
    )
    closes_today = Period(
        period_type=PeriodType.FIXED,
        application_start_date=date(2026, 9, 1),
        application_end_date=_TODAY,
    )

    assert compute_status(opens_today, _TODAY) is OpportunityStatus.OPEN
    assert compute_status(closes_today, _TODAY) is OpportunityStatus.OPEN


def test_always_open_wins_over_dates():
    """상시 모집은 날짜와 무관하게 먼저 결정된다 — 원문에 옛 날짜가 함께 적혀 있어도 마감으로
    보지 않는다."""
    period = Period(
        period_type=PeriodType.ALWAYS_OPEN,
        application_end_date=date(2020, 1, 1),
    )

    assert compute_status(period, _TODAY) is OpportunityStatus.ALWAYS_OPEN


# ── 최소 구성 ─────────────────────────────────────────────────────────────


def test_minimal_opportunity_needs_only_identity_type_title_period_and_sources():
    """필수 필드가 다섯이라는 계약을 고정한다 — 늘어나면 수집 단계에서 채울 수 없는 값이
    생기고, 줄어들면 식별할 수 없는 문서가 저장된다."""
    opportunity = Opportunity(
        opportunity_id="0f9c1d6e-0000-4000-8000-000000000000",
        type=OpportunityType.CONTEST,
        title="예시 공모전",
        period=Period(period_type=PeriodType.UNSPECIFIED),
        sources=[OpportunitySource(source="linkareer", source_native_id="1")],
    )

    assert opportunity.categories == []
    assert opportunity.regions == []
    assert opportunity.job_details is None
    assert opportunity.eligibility.education_levels == []
    assert opportunity.quality.quality_issues == []


def test_region_ref_defaults_to_korea():
    """국가를 매번 적게 하면 대부분의 행에서 같은 값이 반복된다."""
    from src.core.types.opportunity.models import RegionRef

    assert RegionRef(type=RegionType.ACTIVITY).country == "KR"
