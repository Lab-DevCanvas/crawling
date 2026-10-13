"""프로필 정책 테스트 — 받지 않는 값을 막는지, 완성도를 바르게 세는지.

받지 않기로 한 값을 막는 것이 이 테스트의 가장 중요한 대상이다. 그 규칙이 문서 문장으로만
있으면 입력 화면이 하나 늘거나 필드 이름이 바뀔 때 아무것도 막지 못한다.
"""

from __future__ import annotations

import asyncio
from dataclasses import fields as dataclass_fields
from datetime import UTC, datetime
from typing import Any

import pytest

from src.core.services.account.profile import (
    FORBIDDEN_INPUT_FRAGMENTS,
    ForbiddenProfileField,
    ProfileService,
    completeness,
    reject_forbidden_fields,
)
from src.core.types.account.enums import (
    ActivityMode,
    AgeBand,
    EducationStage,
    EmploymentStatus,
    IncomeBand,
)
from src.core.types.account.models import (
    EligibilityFacts,
    Preferences,
    ProfileSnapshot,
    UserProfile,
)

_NOW = datetime(2026, 10, 10, 12, 0, tzinfo=UTC)


class _Accounts:
    """프로필만 다루는 가짜 저장소."""

    def __init__(self, profile: UserProfile | None = None) -> None:
        self.profile = profile
        self.snapshots: list[ProfileSnapshot] = []
        self.deleted: list[str] = []

    async def find_by_identity(self, identity: Any) -> Any:
        return None

    async def find_by_id(self, account_id: str) -> Any:
        return None

    async def create(self, account: Any) -> None: ...

    async def update_email(self, account_id: str, email: str | None) -> None: ...

    async def record_login(self, account_id: str, *, at: object) -> None: ...

    async def get_profile(self, account_id: str) -> UserProfile | None:
        return self.profile

    async def save_profile(self, profile: UserProfile) -> None:
        self.profile = profile

    async def delete_profile(self, account_id: str) -> bool:
        self.deleted.append(account_id)
        had = self.profile is not None
        self.profile = None
        return had

    async def save_snapshot(self, snapshot: ProfileSnapshot) -> None:
        self.snapshots.append(snapshot)

    async def get_snapshot(self, snapshot_id: str) -> Any:
        return next((s for s in self.snapshots if s.snapshot_id == snapshot_id), None)


def _ids() -> Any:
    counter = iter(f"id-{index}" for index in range(1, 100))
    return lambda: next(counter)


def _service(accounts: _Accounts | None = None) -> tuple[ProfileService, _Accounts]:
    accounts = accounts or _Accounts()
    return ProfileService(accounts=accounts, now=lambda: _NOW, new_id=_ids()), accounts


def _full_facts() -> EligibilityFacts:
    return EligibilityFacts(
        age_band=AgeBand.AGE_25_29,
        residence_regions=["11"],
        activity_regions=["11"],
        education_stage=EducationStage.UNDERGRADUATE_GRADUATED,
        employment_status=EmploymentStatus.UNEMPLOYED,
        income_band=IncomeBand.UNDER_MEDIAN_100,
    )


# ---------------------------------------------------------------------------
# 받지 않는 값
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "key",
    [
        "resident_number",
        "residentNumber",
        "RESIDENT_NUMBER",
        "ssn",
        "national_id",
        "account_number",
        "bank_account",
        "card_no",
        "passport_no",
        "driver_license",
        "document_url",
        "attachment",
        "certificate_file",
        "birth_date",
        "phone_number",
        "address_detail",
    ],
)
def test_a_forbidden_field_is_refused(key: str):
    """자격 판정에 쓰이지 않으면서 보관·삭제 책임만 만드는 값은 입력 자리에서 거절한다."""
    with pytest.raises(ForbiddenProfileField, match=key):
        reject_forbidden_fields({key: "무엇이든"})


def test_a_renamed_forbidden_field_is_still_refused():
    """완전 일치로만 보면 이름을 조금 바꿔 빠져나간다 — 부분 일치로 본다."""
    with pytest.raises(ForbiddenProfileField):
        reject_forbidden_fields({"user_resident_number_2": "x"})


def test_allowed_fields_pass():
    """허용 입력에서 오탐이 나면 프로필을 저장할 수 없다."""
    reject_forbidden_fields(
        {
            "age_band": "AGE_25_29",
            "residence_regions": ["11"],
            "activity_regions": ["11"],
            "education_stage": "ENROLLED_UNDERGRADUATE",
            "employment_status": "STUDENT",
            "income_band": "UNDISCLOSED",
            "interest_categories": ["contest"],
            "interest_regions": ["11"],
            "activity_mode": "ONLINE",
        }
    )


def test_an_empty_payload_passes():
    reject_forbidden_fields({})


def test_the_profile_structure_has_no_place_for_forbidden_values():
    """구조로도 한 번 막는다 — 값 검사만 두면 이름을 바꿔 우회되고, 구조만 두면 그런 입력이
    왔다는 사실조차 알 수 없다."""
    names = {field.name for field in dataclass_fields(EligibilityFacts)}
    names |= {field.name for field in dataclass_fields(Preferences)}

    for name in names:
        for fragment in FORBIDDEN_INPUT_FRAGMENTS:
            assert fragment not in name.lower(), f"{name}에 {fragment}가 들어 있다"


# ---------------------------------------------------------------------------
# 완성도
# ---------------------------------------------------------------------------
def test_an_empty_profile_is_zero_and_lists_everything_missing():
    """비율만 돌려주면 무엇을 더 채워야 하는지 알 수 없다."""
    result = completeness(EligibilityFacts())

    assert result.filled == 0
    assert result.ratio == 0.0
    assert len(result.missing) == result.total


def test_a_full_profile_is_complete():
    result = completeness(_full_facts())

    assert result.filled == result.total
    assert result.missing == ()
    assert result.ratio == 1.0


def test_an_empty_list_counts_as_unfilled():
    """지역을 하나도 고르지 않은 것은 채우지 않은 것과 같다."""
    facts = _full_facts()
    facts.residence_regions = []

    result = completeness(facts)

    assert "residence_regions" in result.missing


def test_preferences_do_not_affect_completeness():
    """선호는 판정에 쓰이지 않는다 — 넣으면 선호를 채우면 판정이 또렷해진다는 잘못된 신호를 준다."""
    counted = {field.name for field in dataclass_fields(EligibilityFacts)}
    preference_names = {field.name for field in dataclass_fields(Preferences)}

    assert counted.isdisjoint(preference_names)
    assert completeness(_full_facts()).total == len(counted)


def test_undisclosed_income_counts_as_filled():
    """밝히지 않음은 선택한 것이다 — 빠뜨린 것과 구분해야 한다."""
    facts = _full_facts()
    facts.income_band = IncomeBand.UNDISCLOSED

    assert "income_band" not in completeness(facts).missing


# ---------------------------------------------------------------------------
# 조회·저장·삭제
# ---------------------------------------------------------------------------
def test_a_missing_profile_reads_as_an_empty_one():
    """없음을 None으로 돌려주면 호출부마다 그것을 따로 다루게 되고, 최소 프로필로도 판정이
    돌아야 한다는 요구와 어긋난다."""
    service, _ = _service()

    profile = asyncio.run(service.get("account-1"))

    assert profile.account_id == "account-1"
    assert completeness(profile.eligibility_facts).filled == 0


def test_saving_replaces_the_whole_profile():
    """부분 수정은 비운 것과 안 보낸 것을 가릴 수 없고, 그러면 사용자가 지운 값이 남는다."""
    existing = UserProfile(
        profile_id="p-1",
        account_id="account-1",
        eligibility_facts=_full_facts(),
        preferences=Preferences(activity_mode=ActivityMode.OFFLINE),
        updated_at=_NOW,
    )
    service, accounts = _service(_Accounts(existing))

    saved = asyncio.run(
        service.save(
            "account-1",
            eligibility_facts=EligibilityFacts(age_band=AgeBand.AGE_30_34),
            preferences=Preferences(),
        )
    )

    assert saved.eligibility_facts.residence_regions == []
    assert saved.preferences.activity_mode is None
    assert accounts.profile is saved


def test_saving_keeps_the_existing_profile_identifier():
    """식별자가 저장마다 바뀌면 그것을 가리키는 쪽이 끊긴다."""
    existing = UserProfile(
        profile_id="p-1",
        account_id="account-1",
        eligibility_facts=EligibilityFacts(),
        preferences=Preferences(),
        updated_at=_NOW,
    )
    service, _ = _service(_Accounts(existing))

    saved = asyncio.run(
        service.save("account-1", eligibility_facts=_full_facts(), preferences=Preferences())
    )

    assert saved.profile_id == "p-1"


def test_deleting_reports_whether_there_was_anything_to_delete():
    existing = UserProfile(
        profile_id="p-1",
        account_id="account-1",
        eligibility_facts=EligibilityFacts(),
        preferences=Preferences(),
        updated_at=_NOW,
    )
    service, _ = _service(_Accounts(existing))

    assert asyncio.run(service.delete("account-1")) is True
    assert asyncio.run(service.delete("account-1")) is False


# ---------------------------------------------------------------------------
# 스냅샷
# ---------------------------------------------------------------------------
def test_a_snapshot_freezes_the_eligibility_facts():
    """프로필이 바뀐 뒤 과거 판정을 다시 보면 근거가 사라진다 — 그래서 굳혀 둔다."""
    existing = UserProfile(
        profile_id="p-1",
        account_id="account-1",
        eligibility_facts=_full_facts(),
        preferences=Preferences(),
        updated_at=_NOW,
    )
    service, accounts = _service(_Accounts(existing))

    snapshot = asyncio.run(service.take_snapshot("account-1"))

    assert snapshot.eligibility_facts == _full_facts()
    assert accounts.snapshots == [snapshot]


def test_a_snapshot_does_not_carry_preferences():
    """판정에 쓰이지 않으므로 남길 이유가 없고, 남기면 지울 대상만 늘어난다."""
    names = {field.name for field in dataclass_fields(ProfileSnapshot)}
    preference_names = {field.name for field in dataclass_fields(Preferences)}

    assert names.isdisjoint(preference_names)


def test_a_snapshot_can_be_taken_from_an_empty_profile():
    """최소 프로필로도 판정을 돌릴 수 있어야 하므로 스냅샷도 비어 있을 수 있다."""
    service, accounts = _service()

    snapshot = asyncio.run(service.take_snapshot("account-1"))

    assert completeness(snapshot.eligibility_facts).filled == 0
    assert len(accounts.snapshots) == 1
