"""
계정 조회와 프로필 입력·조회의 요청/응답 모델.

역할/범위: HTTP로 주고받는 모양만 정의한다. 무엇이 자격 판정에 쓰이는지, 완성도를 어떻게 세는
지는 도메인의 정책이다.

## 어휘를 다시 적지 않는다

연령대·학력 같은 허용 값은 `src/core/types/account/enums.py`가 단일 출처다. 그 Enum을 그대로
쓰면 값을 하나 더할 때 한 곳만 고쳐도 요청 검증과 생성되는 클라이언트 타입이 함께 따라온다 —
여기에 베껴 적으면 두 벌이 되어 어긋난다.

## 받지 않는 값은 **모델에 자리가 없다**

주민등록번호·계좌·증빙서류 같은 값은 필드가 아예 없다. 그래서 그 이름으로 보내면 무시되는데,
무시만 하면 그런 입력이 왔다는 사실조차 알 수 없다. 그래서 라우터가 원본 바디를 한 번 더 보고
거절한다(`src/core/services/account/profile.py`의 `reject_forbidden_fields`) — 구조로 한 번,
값으로 한 번 막는다.
"""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from src.api.schemas.activity import ActivityCard
from src.core.types.account.enums import (
    ActivityMode,
    AgeBand,
    EducationStage,
    EmploymentStatus,
    IdentityProvider,
    IncomeBand,
    Role,
)

#: 행정구역 코드 한 개. 길이를 묶는 이유: 상세 주소를 받지 않는다는 규칙이 **모양으로도**
#: 막혀야 한다 — 긴 문자열이 들어오는 것은 코드가 아니라 주소를 넣으려는 것이다.
RegionCode = Annotated[str, StringConstraints(min_length=1, max_length=10)]

#: 관심 분야 한 개. 개수만 묶고 길이를 묶지 않으면 한 프로필이 저장소를 임의로 늘릴 수 있다 —
#: 개수 상한을 둔 이유가 그것인데 절반만 구현돼 있었다.
InterestTag = Annotated[str, StringConstraints(min_length=1, max_length=40)]

#: 지역·관심 분야 목록의 최대 개수. 상한이 없으면 한 프로필이 저장소를 임의로 늘릴 수 있다.
_LIST_MAX_ITEMS = 30


class AccountRead(BaseModel):
    """지금 로그인한 계정.

    제공자 식별자(`subject`)를 내보내지 않는다 — 클라이언트가 쓸 일이 없고, 내보내면 제공자
    계정을 특정할 수 있는 값이 하나 더 돌아다닌다.
    """

    account_id: str
    nickname: str | None = None
    provider: IdentityProvider
    email: str | None
    role: Role
    created_at: datetime
    last_login_at: datetime | None


class EligibilityFactsModel(BaseModel):
    """자격 판정의 입력이 되는 사실. 전부 선택이다 — 최소 프로필로도 판정이 돌아야 한다."""

    model_config = ConfigDict(extra="forbid")

    age_band: AgeBand | None = None
    residence_regions: list[RegionCode] = Field(
        default_factory=list,
        max_length=_LIST_MAX_ITEMS,
        description="거주 지역의 행정구역 코드. 상세 주소는 받지 않는다.",
    )
    activity_regions: list[RegionCode] = Field(
        default_factory=list,
        max_length=_LIST_MAX_ITEMS,
        description="활동 가능 지역의 행정구역 코드. 거주 요건과 구분해 따로 받는다.",
    )
    education_stage: EducationStage | None = None
    employment_status: EmploymentStatus | None = None
    income_band: IncomeBand | None = None


class PreferencesModel(BaseModel):
    """추천 순서에만 쓰는 선호. 자격 판정에 넣지 않는다."""

    model_config = ConfigDict(extra="forbid")

    interest_categories: list[InterestTag] = Field(default_factory=list, max_length=_LIST_MAX_ITEMS)
    interest_regions: list[RegionCode] = Field(default_factory=list, max_length=_LIST_MAX_ITEMS)
    activity_mode: ActivityMode | None = None


class ProfileUpdate(BaseModel):
    """프로필을 **통째로** 바꾼다.

    부분 수정이 아닌 이유: 부분 수정은 "비운 것"과 "안 보낸 것"을 가릴 수 없고, 그러면 사용자가
    지운 값이 남는다.
    """

    model_config = ConfigDict(extra="forbid")

    eligibility_facts: EligibilityFactsModel = Field(default_factory=EligibilityFactsModel)
    preferences: PreferencesModel = Field(default_factory=PreferencesModel)


class ProfileCompletenessModel(BaseModel):
    """얼마나 찼는지와 **무엇이** 비었는지.

    비율만 주지 않는 이유: "60%"는 무엇을 더 채워야 판정이 또렷해지는지 말해주지 않는다.
    """

    filled: int
    total: int
    ratio: float
    missing: list[str]


class ProfileRead(BaseModel):
    """한 계정의 현재 프로필. 프로필이 없으면 빈 프로필을 돌려준다(없음도 정상 상태다)."""

    profile_id: str
    account_id: str
    eligibility_facts: EligibilityFactsModel
    preferences: PreferencesModel
    completeness: ProfileCompletenessModel
    updated_at: datetime


class MemberHomeRead(BaseModel):
    """인증한 본인의 홈에서 사용하는 계정과 추천 후보 및 준비된 관심사 점수."""

    account: AccountRead
    profile: ProfileRead
    items: list[ActivityCard]
    similarities: dict[str, dict[str, float]]
    prepared: list[str]


class ProfileDeleteResponse(BaseModel):
    """지울 프로필이 있었는지. 계정은 남는다."""

    deleted: bool


class AccountUpdate(BaseModel):
    """표시용 닉네임 변경. 인증 신원은 바꾸지 않는다."""

    model_config = ConfigDict(extra="forbid")
    nickname: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=2, max_length=40, pattern=r"^[가-힣A-Za-z0-9_ ]+$"
        ),
    ]
