"""
도메인 객체를 계정·인증 응답 스키마로 바꾸는 순수 함수.

역할/범위: 모양만 바꾼다. 조회도 저장도 정책 판단도 하지 않는다 — 그래서 네트워크나 저장소
없이 테스트로 고정할 수 있다.

## 요청 바디를 도메인 값으로 바꾸는 쪽도 여기 있다

응답 방향만 두면 그 반대 변환이 라우터에 남고, 라우터가 도메인 타입 조립을 알게 된다. 두 방향을
한 자리에 두면 "필드를 하나 더할 때 고칠 곳"이 하나다.
"""

from src.api.presenters.activity_presenter import to_home_candidates
from src.api.schemas.account import (
    AccountRead,
    EligibilityFactsModel,
    MemberHomeRead,
    PreferencesModel,
    ProfileCompletenessModel,
    ProfileDeleteResponse,
    ProfileRead,
)
from src.api.schemas.auth import LogoutResponse, TokenPairResponse
from src.core.services.account.login import IssuedTokens
from src.core.services.account.profile import completeness
from src.core.types.account.models import (
    Account,
    EligibilityFacts,
    Preferences,
    UserProfile,
)


def to_token_pair_response(tokens: IssuedTokens) -> TokenPairResponse:
    return TokenPairResponse(
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        access_expires_at=tokens.access_expires_at,
        refresh_expires_at=tokens.refresh_expires_at,
    )


def to_logout_response(revoked_sessions: int) -> LogoutResponse:
    """끊은 로그인 수를 응답으로 바꾼다.

    한 줄짜리인데도 여기 두는 이유: 응답 모델 조립이 라우터로 새면 라우터가 조금씩 응답 모양을
    알게 되고, 그 경계는 한 번 무너지면 되돌리기 어렵다. 이 저장소는 그 경계를 검사기로
    강제한다(`scripts/check_router_schema_separation.py`).
    """
    return LogoutResponse(revoked_sessions=revoked_sessions)


def to_profile_delete_response(deleted: bool) -> ProfileDeleteResponse:
    """지울 프로필이 있었는지를 응답으로 바꾼다."""
    return ProfileDeleteResponse(deleted=deleted)


def to_account_read(account: Account) -> AccountRead:
    return AccountRead(
        account_id=account.account_id,
        provider=account.identity.provider,
        email=account.identity.email,
        nickname=account.nickname,
        role=account.role,
        created_at=account.created_at,
        last_login_at=account.last_login_at,
    )


def to_eligibility_facts(model: EligibilityFactsModel) -> EligibilityFacts:
    return EligibilityFacts(
        age_band=model.age_band,
        residence_regions=list(model.residence_regions),
        activity_regions=list(model.activity_regions),
        education_stage=model.education_stage,
        employment_status=model.employment_status,
        income_band=model.income_band,
    )


def to_preferences(model: PreferencesModel) -> Preferences:
    return Preferences(
        interest_categories=list(model.interest_categories),
        interest_regions=list(model.interest_regions),
        activity_mode=model.activity_mode,
    )


def to_profile_read(profile: UserProfile) -> ProfileRead:
    """완성도는 저장하지 않고 응답 시점에 계산한다 — 저장하면 프로필과 어긋날 수 있다."""
    result = completeness(profile.eligibility_facts)
    return ProfileRead(
        profile_id=profile.profile_id,
        account_id=profile.account_id,
        eligibility_facts=EligibilityFactsModel(
            age_band=profile.eligibility_facts.age_band,
            residence_regions=list(profile.eligibility_facts.residence_regions),
            activity_regions=list(profile.eligibility_facts.activity_regions),
            education_stage=profile.eligibility_facts.education_stage,
            employment_status=profile.eligibility_facts.employment_status,
            income_band=profile.eligibility_facts.income_band,
        ),
        preferences=PreferencesModel(
            interest_categories=list(profile.preferences.interest_categories),
            interest_regions=list(profile.preferences.interest_regions),
            activity_mode=profile.preferences.activity_mode,
        ),
        completeness=ProfileCompletenessModel(
            filled=result.filled,
            total=result.total,
            ratio=result.ratio,
            missing=list(result.missing),
        ),
        updated_at=profile.updated_at,
    )


def to_member_home(account: Account, profile: UserProfile, data: dict) -> MemberHomeRead:
    return MemberHomeRead(
        account=to_account_read(account),
        profile=to_profile_read(profile),
        items=to_home_candidates(data["items"]),
        similarities=data["similarities"],
        prepared=data["prepared"],
    )
