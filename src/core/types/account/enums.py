"""
계정 어휘(ENUM)의 **단일 출처** — 값 목록을 정의하는 유일한 지점.

역할/범위: 역할·제공자·프로필의 구간처럼 "정해진 값 중 하나"인 축의 허용 값을 전부 여기서
정의한다. 애플리케이션 코드는 이 목록만 참조한다 — 어느 모듈에도 값 목록을 다시 적지 않는다.

**다만 "여기만 고치면 된다"는 아니다.** 관계형 저장소가 이 값들을 자기 ENUM 타입으로 갖고,
그 타입은 마이그레이션이 만든다. 값을 하나 더하면 **마이그레이션도 하나 더해야** 한다 — 저장소의
타입을 늘리지 않으면 그 값을 쓰는 첫 쓰기에서 실패한다. 경로에 쓰는 소문자 표기도 따로 있다
(`src/api/schemas/auth.py`의 `ProviderPath`). 값을 더할 때 함께 고칠 자리의 전체 목록은
[`accounts-and-auth.md`](../../../../docs/accounts-and-auth.md)의 "확장하는 방법"이 갖는다.

## 왜 구간으로 받는가

프로필은 자격 판정에 필요한 만큼만 받는다. 생년월일 대신 연령대, 금액 대신 소득구간이다.
정확한 값을 받아 두면 보관과 삭제 책임이 생기는데 판정에는 쓰이지 않는다.
"""

from enum import StrEnum


class Role(StrEnum):
    """계정이 무엇을 할 수 있는가.

    둘뿐이다. 쓰지 않는 역할을 미리 만들면 그것이 맞는지 확인할 방법이 없다. 늘려야 할 이유가
    생기면 여기에 값을 더하고, 판정하는 쪽은 한 곳이라 함께 고치면 된다.
    """

    USER = "USER"  # 자기 프로필과 공개 조회
    OPERATOR = "OPERATOR"  # 수집·정제 운영과 품질 검토


class IdentityProvider(StrEnum):
    """로그인을 확인해 준 외부 제공자."""

    GOOGLE = "GOOGLE"
    APPLE = "APPLE"


class AgeBand(StrEnum):
    """연령대 — 생년월일을 받지 않는다."""

    UNDER_19 = "UNDER_19"
    AGE_19_24 = "AGE_19_24"
    AGE_25_29 = "AGE_25_29"
    AGE_30_34 = "AGE_30_34"
    AGE_35_39 = "AGE_35_39"
    OVER_39 = "OVER_39"


class EducationStage(StrEnum):
    """학력·재학 상태 — 학교 이름이나 전공을 받지 않는다."""

    HIGH_SCHOOL_OR_BELOW = "HIGH_SCHOOL_OR_BELOW"
    ENROLLED_UNDERGRADUATE = "ENROLLED_UNDERGRADUATE"
    LEAVE_OF_ABSENCE = "LEAVE_OF_ABSENCE"
    UNDERGRADUATE_GRADUATED = "UNDERGRADUATE_GRADUATED"
    ENROLLED_GRADUATE = "ENROLLED_GRADUATE"
    GRADUATE_GRADUATED = "GRADUATE_GRADUATED"


class EmploymentStatus(StrEnum):
    """고용 상태 — 회사 이름이나 직책을 받지 않는다."""

    STUDENT = "STUDENT"
    UNEMPLOYED = "UNEMPLOYED"
    EMPLOYED = "EMPLOYED"
    SELF_EMPLOYED = "SELF_EMPLOYED"
    PREPARING = "PREPARING"  # 취업·창업 준비


class IncomeBand(StrEnum):
    """소득구간 — 금액을 받지 않는다. 자격 조건이 구간으로 쓰이기 때문이다."""

    NONE = "NONE"
    UNDER_MEDIAN_60 = "UNDER_MEDIAN_60"  # 기준 중위소득 60% 이하
    UNDER_MEDIAN_100 = "UNDER_MEDIAN_100"
    UNDER_MEDIAN_150 = "UNDER_MEDIAN_150"
    OVER_MEDIAN_150 = "OVER_MEDIAN_150"
    UNDISCLOSED = "UNDISCLOSED"  # 밝히지 않음 — 빠뜨린 것과 구분한다


class ActivityMode(StrEnum):
    """선호하는 활동 방식 — 추천 순서에만 쓰고 자격 판정에는 쓰지 않는다."""

    ONLINE = "ONLINE"
    OFFLINE = "OFFLINE"
    HYBRID = "HYBRID"
    NO_PREFERENCE = "NO_PREFERENCE"
