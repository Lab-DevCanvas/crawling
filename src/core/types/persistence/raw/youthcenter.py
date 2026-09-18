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
    submit_documents: str | None  # 제출서류 안내
    supervising_org: str | None  # 소관기관명
    operating_org: str | None  # 운영기관명
    support_scale_count: str | None  # 지원 규모(인원/건수 등)
    target_min_age: str | None  # 지원대상 최소연령
    target_max_age: str | None  # 지원대상 최대연령
    additional_qualification: str | None  # 추가 자격조건 서술
    view_count: str | None  # 조회수
    first_registered_at: str | None  # 정책 최초 등록 일시
    last_modified_at: str | None  # 정책 최종 수정 일시
    period_status: str  # ongoing/upcoming/always_open/unknown/expired
    period_start: str | None  # bizPrdBgngYmd 기반
    period_end: str | None  # bizPrdEndYmd 기반
    period_basis: str | None
    raw_period_text: str | None  # bizPrdEtcCn 등
