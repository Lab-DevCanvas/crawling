"""
allcon(올콘) raw 데이터 타입 — `raw_allcon` 컬렉션 문서 하나의 구조.

역할/범위: `src/collectors/contest/allcon/allcon.py`가 반환하는 dict의 필드/의미를 타입으로 명시한다.
"""

from dataclasses import dataclass, field


@dataclass
class AllconRaw:
    source: str  # 고정값 "allcon"
    contest_id: str | None  # 올콘 내부 공모전 ID(cl_srl)
    title: str | None  # 공모전 제목
    category: str | None  # 분야
    status: str | None  # 목록 화면의 진행상태("접수중"/"접수예정", D-day 제외)
    view_count: str | None  # 조회수
    detail_url: str | None  # 상세페이지 링크
    period_status: str  # ongoing/upcoming/always_open/unknown/expired
    period_start: str | None
    period_end: str | None
    period_basis: str | None
    raw_period_text: str | None  # 상세페이지 접수기간 원문(예: "26.08.11 ~ 26.11.25")
    host: str | None  # (상세) 주최 기관(들)
    organizer: str | None  # (상세) 주관 기관
    sponsor: str | None  # (상세) 후원/협찬 기관
    target: str | None  # (상세) 응모대상
    award: str | None  # (상세) 시상내역 원문
    extra_fields: dict = field(
        default_factory=dict
    )  # (상세, 선택) 위 라벨 외 사이트가 추가 제공하는 라벨-값 쌍 전부
    detail_text: str | None = None  # 상세페이지 공고 본문(문단 보존)
