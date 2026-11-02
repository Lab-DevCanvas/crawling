"""
계정·세션·프로필의 **필드 구조** 단일 출처.

역할/범위: "계정과 프로필이 어떤 값을 갖는가"를 여기서만 정의한다. 값의 허용 목록은 같은 폴더
`enums.py`가 소유하고, 이 구조를 저장소에 어떻게 앉히는지는 저장 계층이 갖는다 — 이 파일은
저장 기술도 HTTP도 제공자도 모른다.

`Opportunity`와 같은 이유로 순수 dataclass다: 배치 경로에서도 그대로 쓰이고 저장 모델이나 응답
스키마 어느 쪽에도 묶이지 않는다.

## 계정과 프로필을 나눈 이유

계정은 "누구인가"만 갖고 프로필은 "무엇에 해당하는가"를 갖는다. 둘의 수명이 다르다 — 프로필은
사용자가 수시로 고치고 지울 수 있어야 하며, 그 변경이 계정 자체를 건드려서는 안 된다.

## 자격 사실과 선호를 또 나눈 이유

자격 사실이 틀리면 판정이 틀리고, 선호가 틀리면 추천 순서만 달라진다. 한 묶음에 넣으면 "선호를
바꿨는데 자격 판정이 달라지는" 일이 생긴다.

## 비밀값을 담지 않는다

제공자가 준 토큰이나 그 갱신 수단을 여기 두지 않는다. 우리는 그것을 보관할 이유가 없다 — 로그인
시점에 한 번 검증하고 외부 식별자만 남긴다. 담아 두면 유출 대상이 하나 늘고 삭제 책임이 생긴다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from src.core.types.account.enums import (
    ActivityMode,
    AgeBand,
    EducationStage,
    EmploymentStatus,
    IdentityProvider,
    IncomeBand,
    Role,
)


@dataclass
class ProviderIdentity:
    """외부 제공자가 확인해 준 신원.

    `subject`는 그 제공자 안에서 변하지 않는 식별자다. 이메일로 계정을 찾지 않는 이유: 이메일은
    바뀔 수 있고, 제공자가 가린 주소를 줄 수도 있다(Apple의 비공개 재전송 주소). 그 경우
    이메일로 찾으면 같은 사람이 새 계정을 받는다.
    """

    provider: IdentityProvider
    subject: str
    email: str | None = None


@dataclass
class Account:
    """로그인하는 주체.

    프로필을 품지 않는다 — 참조만 가능하게 두고, 프로필은 따로 산다.
    """

    account_id: str
    identity: ProviderIdentity
    role: Role
    created_at: datetime
    #: 마지막으로 로그인한 시각. 휴면 계정 판단과 운영 보고에 쓴다.
    last_login_at: datetime | None = None
    nickname: str | None = None


@dataclass
class Session:
    """한 기기에서의 로그인 하나.

    토큰 안에 이 식별자가 들어가고, 매 요청에서 이것이 살아 있는지 확인한다. 그래야 로그아웃과
    다른 기기 로그인이 토큰 만료를 기다리지 않고 즉시 효력을 갖는다.

    토큰 문자열 자체를 담지 않는다 — 담으면 저장소가 유출될 때 그 토큰이 바로 쓰인다.
    """

    session_id: str
    account_id: str
    issued_at: datetime
    expires_at: datetime
    #: 발급 당시의 클라이언트 설명(사용자가 "어느 기기에서 로그인했는지" 보는 용도).
    #: 식별이 목적이 아니라 열람이 목적이므로 정밀하게 받지 않는다.
    client_label: str | None = None


@dataclass
class EligibilityFacts:
    """자격 판정의 입력이 되는 사실.

    전부 선택이다 — 최소 프로필로도 판정을 돌릴 수 있어야 하고, 모르는 항목은 "조건을 확인할 수
    없다"로 판정되어야 한다. 비어 있음을 빠뜨린 것으로 취급하면 사용자가 모든 칸을 채우도록
    강요받는다.

    `regions`는 행정구역 코드이고 거주·활동 구분은 `activity_regions`가 따로 갖는다 — 한 목록에
    섞으면 "거주 요건"과 "활동 가능 지역"을 가릴 수 없다.
    """

    age_band: AgeBand | None = None
    residence_regions: list[str] = field(default_factory=list)
    activity_regions: list[str] = field(default_factory=list)
    education_stage: EducationStage | None = None
    employment_status: EmploymentStatus | None = None
    income_band: IncomeBand | None = None


@dataclass
class Preferences:
    """추천 순서에만 쓰는 선호. 자격 판정에 넣지 않는다."""

    interest_categories: list[str] = field(default_factory=list)
    interest_regions: list[str] = field(default_factory=list)
    activity_mode: ActivityMode | None = None


@dataclass
class UserProfile:
    """한 계정의 현재 프로필."""

    profile_id: str
    account_id: str
    eligibility_facts: EligibilityFacts
    preferences: Preferences
    updated_at: datetime


@dataclass
class ProfileSnapshot:
    """판정 시점의 프로필을 그대로 굳힌 것.

    왜 필요한가: 자격 판정 결과는 "그때 그 프로필로 그렇게 판정했다"를 가리켜야 한다. 프로필이
    바뀐 뒤 과거 판정을 다시 보면 근거가 사라진다.

    선호를 담지 않는다 — 판정에 쓰이지 않으므로 남길 이유가 없고, 남기면 지울 대상만 늘어난다.
    """

    snapshot_id: str
    account_id: str
    eligibility_facts: EligibilityFacts
    taken_at: datetime
