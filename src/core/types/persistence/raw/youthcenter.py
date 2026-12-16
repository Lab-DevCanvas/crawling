"""
youthcenter(온통청년) raw 데이터 타입 — `raw_youthcenter` 컬렉션 문서 하나의 구조.

역할/범위: `bokjiro.py`(같은 폴더)와 동일한 목적 — collector 반환 dict의 필드/의미를 타입으로
명시한다. 실제 저장 원칙은 `docs/mongodb-schema.md` "RawRepository" 절 참고.
"""

from dataclasses import dataclass


@dataclass
class YouthcenterRaw:
    source: str  # 고정값 "youthcenter"
    policy_id: str  # 온통청년 내부 정책 번호
    title: str | None  # 정책명
    keyword: str | None  # 정책 키워드(사이트 분류 태그)
    category_large: str | None  # 대분류
    category_medium: str | None  # 중분류
    description: str | None  # 정책 설명 전문
    support_content: str | None  # 지원 내용 상세 서술
    apply_method: str | None  # 신청 방법 서술
    screening_method: str | None  # 심사(선정) 방법 서술
    apply_url: str | None  # 실제 신청 페이지 링크
    ref_url: str | None  # 참고(공고 원문 등) 링크
    ref_url_2: str | None  # 두 번째 참고 링크
    submit_documents: str | None  # 제출서류 안내
    etc_notes: str | None  # 기타 안내 서술
    supervising_org: str | None  # 소관기관명
    operating_org: str | None  # 운영기관명
    registrant_top_org_code: str | None  # 등록기관이 속한 최상위 기관 코드
    registrant_top_org: str | None  # 등록기관이 속한 최상위 기관명(시도 등)
    registrant_org: str | None  # 등록기관명
    support_scale_count: str | None  # 지원 규모(인원/건수 등)
    target_min_age: str | None  # 지원대상 최소연령
    target_max_age: str | None  # 지원대상 최대연령
    additional_qualification: str | None  # 추가 자격조건 서술
    excluded_target: str | None  # 참여 제한 대상 서술
    region_codes: str | None  # 거주지역 법정동 코드(쉼표 구분)
    school_codes: str | None  # 학력 조건 코드(쉼표 구분)
    job_codes: str | None  # 취업상태 조건 코드(쉼표 구분)
    major_codes: str | None  # 전공 조건 코드(쉼표 구분)
    special_codes: str | None  # 특화분야 조건 코드(쉼표 구분)
    marriage_code: str | None  # 혼인상태 조건 코드
    income_code: str | None  # 소득 조건 구분 코드
    income_min: str | None  # 최소 연소득(만원)
    income_max: str | None  # 최대 연소득(만원)
    income_text: str | None  # 소득 조건 기타 서술
    provision_code: str | None  # 정책 제공 방법 코드
    apply_period_code: str | None  # 신청기간 구분 코드(특정기간/상시/마감)
    apply_period_text: str | None  # 신청기간 원문("YYYYMMDD ~ YYYYMMDD", 여러 회차 가능)
    business_period_code: str | None  # 사업기간 구분 코드
    business_period_start: str | None  # 사업 시작일 원문
    business_period_end: str | None  # 사업 종료일 원문
    business_period_text: str | None  # 기타 사업기간 원문
    view_count: str | None  # 조회수
    first_registered_at: str | None  # 정책 최초 등록 일시
    last_modified_at: str | None  # 정책 최종 수정 일시
    period_status: str  # ongoing/upcoming/always_open/unknown/expired
    period_start: str | None  # 판정에 쓴 기간(신청기간 우선)의 시작일
    period_end: str | None  # 판정에 쓴 기간(신청기간 우선)의 종료일
    period_basis: str | None
    raw_period_text: str | None  # 판정 근거가 된 원문
