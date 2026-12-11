"""
saramin(사람인, 채용달력) raw 데이터 타입 — `raw_saramin` 컬렉션 문서 하나의 구조.

역할/범위: `src/collectors/job/saramin/`의 `crawl_saramin()`이 반환하는 dict의 필드/의미를
타입으로 명시한다. jobkorea 버전(`JobkoreaRaw`)과 필드셋이 거의 같으나(둘 다 채용 달력 도메인)
소스가 다르면 DTO도 분리한다는 원칙을 그대로 지켜 별도 파일로 둔다 — 실제로 지금은 필드가
갈렸다(사람인은 기업 대표 주소와 홈페이지 지원 주소를 별도로 받는다).
"""

from dataclasses import dataclass


@dataclass
class SaraminRaw:
    source: str  # 고정값 "saramin"
    source_job_id: str | None  # 사람인 내부 공고 ID(rec_idx)
    company: str | None  # 회사명
    title: str | None  # 공고 제목
    start_date: str | None  # 공고 시작일(ISO)
    deadline: str | None  # 공고 마감일(ISO)
    detail_url: str | None  # 상세페이지 링크
    location: str | None  # 근무 지역
    experience: str | None  # 경력 조건
    homepage_url: str | None  # 기업 자체 주소(상세 페이지의 메타 설명에서. 없으면 null)
    application_url: str | None  # 외부 홈페이지 지원 목적지(대표 홈페이지와 별개)
    employment_type: str | None  # 고용형태(사람인 달력 API는 제공 안 함 — 항상 null)
    job_category: list[str]  # 직무 분류(사람인 달력 API에 필드 없음 — 항상 빈 리스트)
