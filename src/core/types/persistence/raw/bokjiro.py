"""
bokjiro(복지로) raw 데이터 타입 — `raw_bokjiro` 컬렉션 문서 하나의 구조.

역할/범위: `src/collectors/government_policy/bokjiro/bokjiro.py`가 반환하는 dict의 필드/의미를
코드(타입)로 명시한다. collector는 계속 dict를 반환한다(원본 필드 손실 없이 그대로 저장하는
raw 저장 원칙 — `docs/mongodb-schema.md`) — 이 dataclass는 그 dict를 **읽을 때** 타입으로
변환해 IDE/타입체커에서 필드를 바로 확인할 수 있게 하는 용도다(`RawRepository.find_many_typed()`).
"""

from dataclasses import dataclass


@dataclass
class BokjiroRaw:
    source: str  # 고정값 "bokjiro" — 데이터 출처 식별자
    service_id: str  # 복지로 내부 서비스 ID(상세 API 조회 키)
    title: str | None  # 서비스명
    department: str | None  # 소관부처
    summary: str | None  # 서비스 한 줄 요약(목록 API 제공)
    detail_url: str | None  # 복지로 웹사이트 상세페이지 링크
    first_registered: str | None  # 최초 등록 일자(YYYYMMDD) — 신청기간 아님
    period_status: str  # ongoing/upcoming/always_open/unknown/expired
    period_start: str | None
    period_end: str | None
    period_basis: str | None
    raw_period_text: str | None
    target_detail: str | None  # (상세) 지원대상 상세조건 서술
    selection_criteria: str | None  # (상세) 선정기준 서술
    service_content: str | None  # (상세) 실제 제공되는 서비스 내용 서술
    support_cycle: str | None  # (상세) 지원주기(예: 수시/월 1회 등)
    provision_method: str | None  # (상세) 제공방법 분류명
    life_cycle: str | None  # (상세) 대상 생애주기 분류(콤마 구분 원문)
    target_characteristic: str | None  # (상세) 대상 특성 분류(콤마 구분 원문)
    interest_theme: str | None  # (상세) 관심주제 분류(콤마 구분 원문)
    apply_methods: list[str] | None  # (상세) 신청방법 설명 목록
    contact: str | None  # (상세) 문의처 연락처
    forms: list[dict] | None  # (상세) 관련 서식 목록([{"name","url"}, ...])
