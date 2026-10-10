"""계정·프로필·프로필 스냅샷 최초 스키마.

Revision ID: 0002_account_initial
Revises: 0001_opportunity_initial
Create Date: 2026-10-10

이 마이그레이션도 **확정된 DDL 문자열을 그대로 들고 있다**. 모델을 실행 시점에 읽지 않는 이유는
최초 스키마와 같다 — 모델이 바뀔 때 과거 마이그레이션의 결과까지 바뀌면 "언제 무엇이 만들어졌는가"를
되짚을 수 없다. DDL은 `src/infra/postgres/account_tables.py`의 모델에서 PostgreSQL 방언으로
렌더링했다.

ENUM 타입 이름에 `account_` 접두사가 붙은 것이 있는 이유: 기회 쪽 최초 스키마에 `activity_mode`와
`employment_status`라는 이름의 타입이 이미 있고 값 목록이 다르다. 같은 이름을 쓰면 타입 생성이
실패한다.
"""

from alembic import op

revision = "0002_account_initial"
down_revision = "0001_opportunity_initial"
branch_labels = None
depends_on = None

# 실행 순서대로: ENUM 타입 → 테이블(의존 순서) → 인덱스.
_UPGRADE_STATEMENTS = (
    "CREATE TYPE account_activity_mode AS ENUM ('ONLINE', 'OFFLINE', 'HYBRID', 'NO_PREFERENCE')",
    (
        "CREATE TYPE account_age_band AS ENUM ('UNDER_19', 'AGE_19_24', 'AGE_25_29', 'AGE_30_34', "
        "'AGE_35_39', 'OVER_39')"
    ),
    (
        "CREATE TYPE account_education_stage AS ENUM ('HIGH_SCHOOL_OR_BELOW', "
        "'ENROLLED_UNDERGRADUATE', 'LEAVE_OF_ABSENCE', 'UNDERGRADUATE_GRADUATED', "
        "'ENROLLED_GRADUATE', 'GRADUATE_GRADUATED')"
    ),
    (
        "CREATE TYPE account_employment_status AS ENUM ('STUDENT', 'UNEMPLOYED', 'EMPLOYED', "
        "'SELF_EMPLOYED', 'PREPARING')"
    ),
    (
        "CREATE TYPE account_income_band AS ENUM ('NONE', 'UNDER_MEDIAN_60', 'UNDER_MEDIAN_100', "
        "'UNDER_MEDIAN_150', 'OVER_MEDIAN_150', 'UNDISCLOSED')"
    ),
    "CREATE TYPE account_role AS ENUM ('USER', 'OPERATOR')",
    "CREATE TYPE identity_provider AS ENUM ('GOOGLE', 'APPLE')",
    (
        "CREATE TABLE accounts ( id VARCHAR(36) NOT NULL, provider identity_provider NOT NULL, "
        "provider_subject VARCHAR(255) NOT NULL, email VARCHAR(320), role account_role NOT NULL, "
        "created_at TIMESTAMP WITH TIME ZONE NOT NULL, last_login_at TIMESTAMP WITH TIME ZONE, "
        "PRIMARY KEY (id), CONSTRAINT uq_accounts_provider_subject UNIQUE (provider, "
        "provider_subject) )"
    ),
    (
        "CREATE TABLE profile_snapshots ( id VARCHAR(36) NOT NULL, account_id VARCHAR(36) NOT NULL, "
        "taken_at TIMESTAMP WITH TIME ZONE NOT NULL, age_band account_age_band, "
        "residence_regions JSONB NOT NULL, activity_regions JSONB NOT NULL, "
        "education_stage account_education_stage, employment_status account_employment_status, "
        "income_band account_income_band, PRIMARY KEY (id), FOREIGN KEY(account_id) REFERENCES "
        "accounts (id) ON DELETE CASCADE )"
    ),
    "CREATE INDEX ix_profile_snapshots_account_id ON profile_snapshots (account_id)",
    (
        "CREATE TABLE user_profiles ( id VARCHAR(36) NOT NULL, account_id VARCHAR(36) NOT NULL, "
        "interest_categories JSONB NOT NULL, interest_regions JSONB NOT NULL, "
        "activity_mode account_activity_mode, updated_at TIMESTAMP WITH TIME ZONE NOT NULL, "
        "age_band account_age_band, residence_regions JSONB NOT NULL, "
        "activity_regions JSONB NOT NULL, education_stage account_education_stage, "
        "employment_status account_employment_status, income_band account_income_band, "
        "PRIMARY KEY (id), CONSTRAINT uq_user_profiles_account_id UNIQUE (account_id), "
        "FOREIGN KEY(account_id) REFERENCES accounts (id) ON DELETE CASCADE )"
    ),
)

# 역순으로: 테이블 → ENUM 타입. 타입을 쓰는 테이블이 먼저 사라져야 타입을 지울 수 있다.
_DOWNGRADE_STATEMENTS = (
    "DROP TABLE IF EXISTS user_profiles CASCADE",
    "DROP TABLE IF EXISTS profile_snapshots CASCADE",
    "DROP TABLE IF EXISTS accounts CASCADE",
    "DROP TYPE IF EXISTS account_activity_mode",
    "DROP TYPE IF EXISTS account_age_band",
    "DROP TYPE IF EXISTS account_education_stage",
    "DROP TYPE IF EXISTS account_employment_status",
    "DROP TYPE IF EXISTS account_income_band",
    "DROP TYPE IF EXISTS account_role",
    "DROP TYPE IF EXISTS identity_provider",
)


def upgrade() -> None:
    for statement in _UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in _DOWNGRADE_STATEMENTS:
        op.execute(statement)
