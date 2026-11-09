"""
linkareer(링커리어, 공모전) raw 데이터 타입 — `raw_linkareer` 컬렉션 문서 하나의 구조.

역할/범위: `src/collectors/contest/linkareer/linkareer.py`가 반환하는 dict의 필드/의미를 타입으로
명시한다. 대외활동 버전(`linkareer_activity.py`)의 DTO는 `linkareer_activity.py`(이 폴더)에 별도로
있다 — 같은 사이트지만 source가 다르면(dedup 공간이 분리되면) DTO도 분리한다는 원칙.
"""

from dataclasses import dataclass


@dataclass
class LinkareerContestRaw:
    source: str  # 고정값 "linkareer"
    activity_id: str | None  # 링커리어 내부 공모전 ID
    title: str | None  # 공모전 제목
    organization: str | None  # 주최기관명
    detail_url: str | None  # 상세페이지 링크
    view_count: int | None  # 조회수
    period_status: str  # ongoing/upcoming/always_open/unknown/expired
    period_start: str | None  # recruitStartAt 기반
    period_end: str | None  # recruitCloseAt 기반
    period_basis: str | None
    raw_period_text: str | None
    categories: list[str] | None  # (상세) 분야 목록
    targets: list[str] | None  # (상세) 응모대상 목록
    benefits: list[str] | None  # (상세) 시상/혜택 내역 목록
    regions: list[str] | None  # (상세) 지역 제한 목록
    recruit_scale: str | None  # (상세) 모집규모
    homepage_url: str | None  # (상세) 주최기관 홈페이지
    manager_name: str | None  # (상세) 담당자명
    manager_email: str | None  # (상세) 담당자 이메일
    manager_phone: str | None  # (상세) 담당자 전화번호
    activity_start_at: str | None  # (상세) 대회 자체 시작일시(접수기간과 다름)
    activity_end_at: str | None  # (상세) 대회 자체 종료일시
    detail_text: str | None = None  # 상세페이지 공고 본문(문단 보존)
