"""
allforyoung(요즘것들, 대외활동) raw 데이터 타입 — `raw_allforyoung` 컬렉션 문서 하나의 구조.

역할/범위: `src/collectors/activity/allforyoung/allforyoung.py`가 반환하는 dict의 필드/의미를
타입으로 명시한다.
"""

from dataclasses import dataclass


@dataclass
class AllforyoungRaw:
    source: str  # 고정값 "allforyoung"
    post_id: str | None  # 요즘것들 내부 게시글 ID
    title: str | None  # 활동 제목
    organization: str | None  # 주최기관명
    detail_url: str | None  # 상세페이지 링크
    apply_url: str | None  # (상세) 실제 지원/신청 링크
    description: str | None  # (상세) 본문 요약(사이트가 이미 요약해서 제공)
    tags: list[str] | None  # 목록/상세 공통 — 사이트가 부여한 태그명 목록
    raw_dday: str | None  # 목록의 원본 D-day 텍스트("D-7", "상시" 등, 참고용 원본 보존)
    period_status: str  # ongoing/upcoming/always_open/unknown/expired
    period_start: str | None  # 상세의 start_date 기반
    period_end: str | None  # 상세의 end_at 기반
    period_basis: str | None
    raw_period_text: str | None
