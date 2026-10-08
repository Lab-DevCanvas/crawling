"""Opportunity 구조화 저장소 최초 스키마.

Revision ID: 0001_opportunity_initial
Revises:
Create Date: 2026-09-29

이 마이그레이션은 **확정된 DDL 문자열을 그대로 들고 있다**. 모델 메타데이터를 실행 시점에 읽어
테이블을 만들지 않는다 — 그렇게 하면 나중에 모델이 바뀔 때 이 마이그레이션의 결과도 함께
바뀌어 "언제 무엇이 만들어졌는가"를 되짚을 수 없게 된다. 마이그레이션은 과거의 기록이므로 그
시점에 고정돼야 한다.

DDL은 `src/infra/postgres/opportunity_tables.py`의 모델에서 PostgreSQL 방언으로 렌더링했다.
이후 변경은 `alembic revision --autogenerate`가 모델과 실제 DB를 비교해 만든다 — 모델이 스키마의
단일 출처이고 마이그레이션은 그 변화의 기록이다.
"""

from alembic import op

revision = "0001_opportunity_initial"
down_revision = None
branch_labels = None
depends_on = None

# 실행 순서대로: ENUM 타입 → 테이블(의존 순서) → 인덱스.
_UPGRADE_STATEMENTS = (
    "CREATE TYPE activity_mode AS ENUM ('ONLINE', 'OFFLINE', 'HYBRID', 'UNKNOWN')",
    "CREATE TYPE age_restriction_type AS ENUM ('NONE', 'RANGE', 'UNKNOWN')",
    (
        "CREATE TYPE apply_method AS ENUM ('ONLINE', 'EMAIL', 'OFFLINE', 'POST', 'PHONE', 'VISIT', 'OTHER', "
        "'UNKNOWN')"
    ),
    (
        "CREATE TYPE benefit_type AS ENUM ('CASH', 'SCHOLARSHIP', 'AWARD', 'CERTIFICATE', 'EDUCATION', "
        "'MENTORING', 'INTERNSHIP', 'EMPLOYMENT', 'EMPLOYMENT_BENEFIT', 'GOODS', 'HOUSING', 'LOAN', "
        "'SUBSIDY', 'NETWORKING', 'OTHER')"
    ),
    (
        "CREATE TYPE category AS ENUM ('AI', 'SOFTWARE', 'DATA', 'PRODUCT', 'DESIGN', 'MARKETING', 'FINANCE', "
        "'BUSINESS', 'STARTUP', 'MEDIA', 'CONTENT', 'VIDEO', 'EDUCATION', 'SOCIAL', 'ENVIRONMENT', 'PUBLIC', "
        "'RESEARCH', 'ETC')"
    ),
    (
        "CREATE TYPE education_level AS ENUM ('NONE', 'MIDDLE_SCHOOL', 'HIGH_SCHOOL', 'HIGH_SCHOOL_GRADUATE', "
        "'UNIVERSITY_STUDENT', 'COLLEGE_STUDENT', 'BACHELOR', 'MASTER', 'PHD', 'OTHER')"
    ),
    (
        "CREATE TYPE employment_status AS ENUM ('UNEMPLOYED', 'EMPLOYED', 'SELF_EMPLOYED', 'FREELANCER', "
        "'STUDENT', 'ANY')"
    ),
    "CREATE TYPE employment_type AS ENUM ('FULL_TIME', 'CONTRACT', 'INTERN', 'PART_TIME', 'FREELANCE', 'OTHER')",
    "CREATE TYPE experience_type AS ENUM ('ENTRY', 'EXPERIENCED', 'ENTRY_OR_EXPERIENCED', 'NONE', 'UNKNOWN')",
    (
        "CREATE TYPE opportunity_type AS ENUM ('JOB', 'INTERNSHIP', 'CONTEST', 'EXTRACURRICULAR', "
        "'SCHOLARSHIP', 'EDUCATION', 'YOUTH_POLICY', 'HOUSING_SUPPORT', 'FINANCIAL_SUPPORT', "
        "'STARTUP_SUPPORT', 'WELFARE', 'VOLUNTEERING', 'EVENT', 'COMMUNITY', 'OTHER')"
    ),
    (
        "CREATE TYPE org_role AS ENUM ('EMPLOYER', 'HOST', 'ORGANIZER', 'SPONSOR', 'SUPERVISING', "
        "'OPERATING', 'PROVIDER', 'OTHER')"
    ),
    "CREATE TYPE period_type AS ENUM ('FIXED', 'ALWAYS_OPEN', 'UNSPECIFIED')",
    "CREATE TYPE publish_status AS ENUM ('PUBLISHED', 'REVIEW_REQUIRED')",
    "CREATE TYPE region_type AS ENUM ('ELIGIBILITY', 'ACTIVITY', 'WORK')",
    "CREATE TYPE summary_source AS ENUM ('SOURCE', 'RULE', 'AI')",
    (
        "CREATE TYPE target_group AS ENUM ('ALL', 'YOUTH', 'MIDDLE_SCHOOL_STUDENT', 'HIGH_SCHOOL_STUDENT', "
        "'UNIVERSITY_STUDENT', 'GRADUATE_STUDENT', 'JOB_SEEKER', 'EMPLOYEE', 'FREELANCER', 'ENTREPRENEUR', "
        "'PRE_ENTREPRENEUR', 'LOW_INCOME', 'DISABLED', 'SENIOR', 'COMPANY', 'SMALL_BUSINESS', 'OTHER')"
    ),
    (
        "CREATE TABLE opportunities ( id VARCHAR(36) NOT NULL, type opportunity_type NOT NULL, title "
        "VARCHAR(500) NOT NULL, summary TEXT, summary_source summary_source, description TEXT, period_type "
        "period_type NOT NULL, application_start_date DATE, application_end_date DATE, activity_start_date "
        "DATE, activity_end_date DATE, raw_period_text TEXT, activity_mode activity_mode DEFAULT 'UNKNOWN' "
        "NOT NULL, apply_method apply_method DEFAULT 'UNKNOWN' NOT NULL, apply_url TEXT, official_url TEXT, "
        "contact_department VARCHAR(200), contact_person_name VARCHAR(100), contact_phone VARCHAR(50), "
        "contact_email VARCHAR(320), publish_status publish_status DEFAULT 'PUBLISHED' NOT NULL, "
        "extraction_confidence FLOAT, quality_issues JSONB DEFAULT '[]' NOT NULL, raw_categories JSONB "
        "DEFAULT '[]' NOT NULL, view_count INTEGER, created_at TIMESTAMP WITH TIME ZONE, updated_at TIMESTAMP "
        "WITH TIME ZONE, refined_by_pipeline_version INTEGER, schema_version INTEGER DEFAULT '1' NOT NULL, "
        "processing_version INTEGER DEFAULT '1' NOT NULL, PRIMARY KEY (id), CONSTRAINT "
        "ck_opportunities_application_period_order CHECK (application_start_date IS NULL OR "
        "application_end_date IS NULL OR application_start_date <= application_end_date), CONSTRAINT "
        "ck_opportunities_activity_period_order CHECK (activity_start_date IS NULL OR activity_end_date IS "
        "NULL OR activity_start_date <= activity_end_date), CONSTRAINT "
        "ck_opportunities_extraction_confidence_range CHECK (extraction_confidence IS NULL OR "
        "(extraction_confidence BETWEEN 0 AND 1)) )"
    ),
    (
        "CREATE TABLE opportunity_benefits ( opportunity_id VARCHAR(36) NOT NULL, benefit_text TEXT, "
        "top_prize_amount BIGINT, total_prize_amount BIGINT, currency VARCHAR(3) DEFAULT 'KRW' NOT NULL, "
        "PRIMARY KEY (opportunity_id), CONSTRAINT ck_opportunity_benefits_top_prize_non_negative CHECK "
        "(top_prize_amount IS NULL OR top_prize_amount >= 0), CONSTRAINT "
        "ck_opportunity_benefits_total_prize_non_negative CHECK (total_prize_amount IS NULL OR "
        "total_prize_amount >= 0), FOREIGN KEY(opportunity_id) REFERENCES opportunities (id) ON DELETE "
        "CASCADE )"
    ),
    (
        "CREATE TABLE opportunity_categories ( opportunity_id VARCHAR(36) NOT NULL, category category NOT "
        "NULL, PRIMARY KEY (opportunity_id, category), FOREIGN KEY(opportunity_id) REFERENCES opportunities "
        "(id) ON DELETE CASCADE )"
    ),
    (
        "CREATE TABLE opportunity_documents ( id SERIAL NOT NULL, opportunity_id VARCHAR(36) NOT NULL, name "
        "VARCHAR(300) NOT NULL, url TEXT, PRIMARY KEY (id), FOREIGN KEY(opportunity_id) REFERENCES "
        "opportunities (id) ON DELETE CASCADE )"
    ),
    (
        "CREATE TABLE opportunity_eligibility ( opportunity_id VARCHAR(36) NOT NULL, age_restriction_type "
        "age_restriction_type DEFAULT 'UNKNOWN' NOT NULL, min_age INTEGER, max_age INTEGER, experience_type "
        "experience_type, min_experience_years INTEGER, income_median_ratio_max INTEGER, income_description "
        "TEXT, additional_conditions JSONB DEFAULT '[]' NOT NULL, rules JSONB, PRIMARY KEY (opportunity_id), "
        "CONSTRAINT ck_opportunity_eligibility_age_order CHECK (min_age IS NULL OR max_age IS NULL OR min_age "
        "<= max_age), CONSTRAINT ck_opportunity_eligibility_min_age_non_negative CHECK (min_age IS NULL OR "
        "min_age >= 0), CONSTRAINT ck_opportunity_eligibility_experience_non_negative CHECK "
        "(min_experience_years IS NULL OR min_experience_years >= 0), FOREIGN KEY(opportunity_id) REFERENCES "
        "opportunities (id) ON DELETE CASCADE )"
    ),
    (
        "CREATE TABLE opportunity_evidence ( id SERIAL NOT NULL, opportunity_id VARCHAR(36) NOT NULL, "
        "field_path VARCHAR(100) NOT NULL, quote TEXT NOT NULL, PRIMARY KEY (id), FOREIGN KEY(opportunity_id) "
        "REFERENCES opportunities (id) ON DELETE CASCADE )"
    ),
    (
        "CREATE TABLE opportunity_job_details ( opportunity_id VARCHAR(36) NOT NULL, job_roles JSONB DEFAULT "
        "'[]' NOT NULL, salary_min BIGINT, salary_max BIGINT, salary_type VARCHAR(20), PRIMARY KEY "
        "(opportunity_id), CONSTRAINT ck_opportunity_job_details_salary_order CHECK (salary_min IS NULL OR "
        "salary_max IS NULL OR salary_min <= salary_max), FOREIGN KEY(opportunity_id) REFERENCES "
        "opportunities (id) ON DELETE CASCADE )"
    ),
    (
        "CREATE TABLE opportunity_organizations ( id SERIAL NOT NULL, opportunity_id VARCHAR(36) NOT NULL, "
        "name VARCHAR(300) NOT NULL, role org_role NOT NULL, PRIMARY KEY (id), FOREIGN KEY(opportunity_id) "
        "REFERENCES opportunities (id) ON DELETE CASCADE )"
    ),
    (
        "CREATE TABLE opportunity_regions ( id SERIAL NOT NULL, opportunity_id VARCHAR(36) NOT NULL, type "
        "region_type NOT NULL, country VARCHAR(2) DEFAULT 'KR' NOT NULL, sido VARCHAR(30), sigungu "
        "VARCHAR(50), PRIMARY KEY (id), CONSTRAINT uq_opportunity_regions_unique UNIQUE NULLS NOT DISTINCT "
        "(opportunity_id, type, sido, sigungu), FOREIGN KEY(opportunity_id) REFERENCES opportunities (id) ON "
        "DELETE CASCADE )"
    ),
    (
        "CREATE TABLE opportunity_sources ( id SERIAL NOT NULL, opportunity_id VARCHAR(36) NOT NULL, source "
        "VARCHAR(50) NOT NULL, source_native_id VARCHAR(200) NOT NULL, source_url TEXT, raw_ref VARCHAR(300), "
        "first_collected_at TIMESTAMP WITH TIME ZONE, last_seen_at TIMESTAMP WITH TIME ZONE, "
        "deduplication_confidence FLOAT, refined_from_content_hash VARCHAR(100), PRIMARY KEY (id), CONSTRAINT "
        "uq_opportunity_sources_native UNIQUE (source, source_native_id), CONSTRAINT "
        "ck_opportunity_sources_dedup_confidence_range CHECK (deduplication_confidence IS NULL OR "
        "(deduplication_confidence BETWEEN 0 AND 1)), FOREIGN KEY(opportunity_id) REFERENCES opportunities "
        "(id) ON DELETE CASCADE )"
    ),
    (
        "CREATE TABLE opportunity_target_groups ( opportunity_id VARCHAR(36) NOT NULL, target_group "
        "target_group NOT NULL, PRIMARY KEY (opportunity_id, target_group), FOREIGN KEY(opportunity_id) "
        "REFERENCES opportunities (id) ON DELETE CASCADE )"
    ),
    (
        "CREATE TABLE opportunity_benefit_types ( opportunity_id VARCHAR(36) NOT NULL, benefit_type "
        "benefit_type NOT NULL, PRIMARY KEY (opportunity_id, benefit_type), FOREIGN KEY(opportunity_id) "
        "REFERENCES opportunity_benefits (opportunity_id) ON DELETE CASCADE )"
    ),
    (
        "CREATE TABLE opportunity_education_levels ( opportunity_id VARCHAR(36) NOT NULL, education_level "
        "education_level NOT NULL, PRIMARY KEY (opportunity_id, education_level), FOREIGN KEY(opportunity_id) "
        "REFERENCES opportunity_eligibility (opportunity_id) ON DELETE CASCADE )"
    ),
    (
        "CREATE TABLE opportunity_employment_statuses ( opportunity_id VARCHAR(36) NOT NULL, "
        "employment_status employment_status NOT NULL, PRIMARY KEY (opportunity_id, employment_status), "
        "FOREIGN KEY(opportunity_id) REFERENCES opportunity_eligibility (opportunity_id) ON DELETE CASCADE )"
    ),
    (
        "CREATE TABLE opportunity_employment_types ( opportunity_id VARCHAR(36) NOT NULL, employment_type "
        "employment_type NOT NULL, PRIMARY KEY (opportunity_id, employment_type), FOREIGN KEY(opportunity_id) "
        "REFERENCES opportunity_job_details (opportunity_id) ON DELETE CASCADE )"
    ),
    "CREATE INDEX idx_opportunities_application_end ON opportunities (application_end_date)",
    "CREATE INDEX idx_opportunities_type_publish ON opportunities (type, publish_status)",
    "CREATE INDEX ix_opportunity_documents_opportunity_id ON opportunity_documents (opportunity_id)",
    "CREATE INDEX ix_opportunity_evidence_opportunity_id ON opportunity_evidence (opportunity_id)",
    "CREATE INDEX ix_opportunity_organizations_opportunity_id ON opportunity_organizations (opportunity_id)",
    "CREATE INDEX ix_opportunity_regions_opportunity_id ON opportunity_regions (opportunity_id)",
    "CREATE INDEX ix_opportunity_sources_opportunity_id ON opportunity_sources (opportunity_id)",
)

# 역순으로: 테이블 → ENUM 타입. CASCADE를 쓰는 이유는 외래키가 서로를 붙잡고 있기 때문이다.
_DOWNGRADE_STATEMENTS = (
    "DROP TABLE IF EXISTS opportunity_employment_types CASCADE",
    "DROP TABLE IF EXISTS opportunity_employment_statuses CASCADE",
    "DROP TABLE IF EXISTS opportunity_education_levels CASCADE",
    "DROP TABLE IF EXISTS opportunity_benefit_types CASCADE",
    "DROP TABLE IF EXISTS opportunity_target_groups CASCADE",
    "DROP TABLE IF EXISTS opportunity_sources CASCADE",
    "DROP TABLE IF EXISTS opportunity_regions CASCADE",
    "DROP TABLE IF EXISTS opportunity_organizations CASCADE",
    "DROP TABLE IF EXISTS opportunity_job_details CASCADE",
    "DROP TABLE IF EXISTS opportunity_evidence CASCADE",
    "DROP TABLE IF EXISTS opportunity_eligibility CASCADE",
    "DROP TABLE IF EXISTS opportunity_documents CASCADE",
    "DROP TABLE IF EXISTS opportunity_categories CASCADE",
    "DROP TABLE IF EXISTS opportunity_benefits CASCADE",
    "DROP TABLE IF EXISTS opportunities CASCADE",
    "DROP TYPE IF EXISTS activity_mode",
    "DROP TYPE IF EXISTS age_restriction_type",
    "DROP TYPE IF EXISTS apply_method",
    "DROP TYPE IF EXISTS benefit_type",
    "DROP TYPE IF EXISTS category",
    "DROP TYPE IF EXISTS education_level",
    "DROP TYPE IF EXISTS employment_status",
    "DROP TYPE IF EXISTS employment_type",
    "DROP TYPE IF EXISTS experience_type",
    "DROP TYPE IF EXISTS opportunity_type",
    "DROP TYPE IF EXISTS org_role",
    "DROP TYPE IF EXISTS period_type",
    "DROP TYPE IF EXISTS publish_status",
    "DROP TYPE IF EXISTS region_type",
    "DROP TYPE IF EXISTS summary_source",
    "DROP TYPE IF EXISTS target_group",
)


def upgrade() -> None:
    for statement in _UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in _DOWNGRADE_STATEMENTS:
        op.execute(statement)
