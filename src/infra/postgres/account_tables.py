"""
계정·프로필·프로필 스냅샷의 **관계형 저장 모델** — 테이블 정의의 단일 출처.

역할/범위: `src/core/types/account/models.py`가 정의한 구조를 테이블로 앉힌다. 필드의 뜻은 그쪽
docstring이 소유하고, 여기서는 저장 형태에 관한 결정(무엇을 따로 두었는가, 어떤 제약을 걸었는가)만
적는다. 값의 허용 목록은 `src/core/types/account/enums.py`가 소유하며 여기는 그것을 참조할 뿐이다.
세션·쿼리·트랜잭션은 모른다(`account_repository.py`의 일이다).

## 기회 저장 모델과 메타데이터를 나눈 이유

`opportunity_tables.Base`에 얹으면 그 메타데이터 전체를 기회 도메인과 대조하는 기존 계약 검사가
계정 칼럼을 "도메인에 없는 칼럼"으로 읽는다. 두 도메인은 서로를 모르므로 메타데이터도 따로 둔다.
마이그레이션 환경은 두 메타데이터를 함께 대조 대상으로 삼아야 한다.

## 계정과 프로필을 다른 테이블로 둔 이유

수명이 다르다. 프로필은 사용자가 수시로 고치고 지우며 그 변경이 계정을 건드려서는 안 된다.
같은 행의 칼럼으로 두면 "프로필 삭제"가 칼럼을 비우는 갱신이 되어 계정 행과 분리해 지울 수 없다.

## 스냅샷은 자격 사실만 담는다

선호는 판정에 쓰이지 않으므로 남길 이유가 없고, 남기면 지울 대상만 늘어난다. 스냅샷은 프로필을
참조하지 않고 계정만 참조한다 — 프로필이 지워진 뒤에도 과거 판정의 근거가 읽혀야 하기 때문이다.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy import (
    Enum as SaEnum,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from src.core.types.account.enums import (
    ActivityMode,
    AgeBand,
    EducationStage,
    EmploymentStatus,
    IdentityProvider,
    IncomeBand,
    Role,
)


class AccountBase(DeclarativeBase):
    """계정 도메인 테이블의 공통 기반."""


def _enum_column(enum_cls: type, name: str) -> SaEnum:
    """도메인 ENUM을 그대로 DB ENUM 타입으로 쓴다.

    값 목록을 여기 다시 적지 않는다 — `enums.py`에 값을 더하면 칼럼의 허용 값도 따라간다.
    `values_callable`은 멤버 이름이 아니라 값이 저장되게 한다.
    """
    return SaEnum(
        enum_cls,
        name=name,
        values_callable=lambda cls: [member.value for member in cls],
        native_enum=True,
    )


# 지역 코드 목록은 SQL로 거르지 않고 판정할 때 통째로 읽어 기회의 지역과 견주므로 JSON 칼럼에 둔다
# (기회 쪽은 지역으로 목록을 거르기 때문에 자식 테이블이다). PostgreSQL에서는 JSONB로 렌더링되고,
# 그 외 방언에서는 일반 JSON이라 DB 없이 동작을 확인하는 테스트가 같은 모델을 쓸 수 있다.
_CODE_LIST = JSON().with_variant(JSONB(), "postgresql")


class _EligibilityFactColumns:
    """프로필과 스냅샷이 공유하는 자격 사실 칼럼.

    두 테이블이 같은 사실을 담아야 "스냅샷은 그때의 프로필 그대로"가 성립한다. 한쪽에만 칼럼을
    더하는 실수를 막으려고 한 곳에서 정의한다. 선호 칼럼은 여기 없다.
    """

    age_band: Mapped[AgeBand | None] = mapped_column(
        _enum_column(AgeBand, "account_age_band"), default=None
    )
    residence_regions: Mapped[list[Any]] = mapped_column(_CODE_LIST, default=list)
    activity_regions: Mapped[list[Any]] = mapped_column(_CODE_LIST, default=list)
    education_stage: Mapped[EducationStage | None] = mapped_column(
        _enum_column(EducationStage, "account_education_stage"), default=None
    )
    employment_status: Mapped[EmploymentStatus | None] = mapped_column(
        _enum_column(EmploymentStatus, "account_employment_status"), default=None
    )
    income_band: Mapped[IncomeBand | None] = mapped_column(
        _enum_column(IncomeBand, "account_income_band"), default=None
    )


class AccountRow(AccountBase):
    """로그인하는 주체 하나. 프로필을 품지 않는다."""

    __tablename__ = "accounts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    provider: Mapped[IdentityProvider] = mapped_column(
        _enum_column(IdentityProvider, "identity_provider")
    )
    provider_subject: Mapped[str] = mapped_column(String(255))
    # 식별자가 아니라 연락·표시용 부가 정보다. 바뀌거나 가려질 수 있어 비어 있어도 된다.
    email: Mapped[str | None] = mapped_column(String(320), default=None)
    nickname: Mapped[str | None] = mapped_column(String(40), default=None)
    role: Mapped[Role] = mapped_column(_enum_column(Role, "account_role"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)

    __table_args__ = (
        # 같은 사람은 (제공자, 제공자 안의 불변 식별자)로만 같은 계정이다. 이메일에 걸면 가려진
        # 주소를 주는 제공자에서 같은 사람이 새 계정을 받고, 반대로 이 쌍에 제약이 없으면 동시
        # 첫 로그인이 같은 사람의 행을 둘 만들어 조회 결과가 모호해진다.
        UniqueConstraint("provider", "provider_subject", name="uq_accounts_provider_subject"),
    )


class UserProfileRow(_EligibilityFactColumns, AccountBase):
    """계정 하나의 현재 프로필 — 계정당 최대 한 건."""

    __tablename__ = "user_profiles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    # 계정이 지워지면 프로필도 의미가 없어 함께 지운다. 반대 방향(프로필 삭제가 계정에 미치는
    # 영향)은 없다 — 외래키가 자식에서 부모로만 걸려 있다.
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    interest_categories: Mapped[list[Any]] = mapped_column(_CODE_LIST, default=list)
    interest_regions: Mapped[list[Any]] = mapped_column(_CODE_LIST, default=list)
    activity_mode: Mapped[ActivityMode | None] = mapped_column(
        _enum_column(ActivityMode, "account_activity_mode"), default=None
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    # 계정당 프로필 하나를 DB가 보장한다. 저장 코드의 "있으면 갱신, 없으면 삽입"만으로는 동시
    # 저장에서 둘이 생길 수 있고, 그러면 어느 것이 현재 프로필인지 알 수 없다.
    __table_args__ = (UniqueConstraint("account_id", name="uq_user_profiles_account_id"),)


class ProfileSnapshotRow(_EligibilityFactColumns, AccountBase):
    """판정 시점의 자격 사실을 굳힌 기록. 만든 뒤 고치지 않는다."""

    __tablename__ = "profile_snapshots"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    # 프로필이 아니라 계정을 참조한다. 프로필을 참조하면 프로필 삭제가 스냅샷 삭제로 이어지거나
    # 삭제 자체가 막혀, 지워진 뒤에도 과거 판정을 읽는다는 스냅샷의 존재 이유가 사라진다.
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    taken_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("ix_profile_snapshots_account_id", "account_id"),)
