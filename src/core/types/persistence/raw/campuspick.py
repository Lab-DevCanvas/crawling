"""
campuspick(캠퍼스픽, 공모전) raw 데이터 타입 — `raw_campuspick` 컬렉션 문서 하나의 구조.

역할/범위: `src/collectors/contest/campuspick/campuspick.py`가 반환하는 dict의 필드/의미를 타입으로
명시한다. 대외활동 버전(`campuspick_activity.py`)의 DTO는 이 폴더에 별도 파일로 있다.
"""

from dataclasses import dataclass


@dataclass
class CampuspickContestRaw:
    source: str  # 고정값 "campuspick"
    contest_id: str | None  # 캠퍼스픽 내부 공모전 ID
    title: str | None  # 공모전 제목
    organization: str | None  # 주최기관명(목록 제공)
    detail_url: str | None  # 상세페이지 링크
    detail_text: str | None  # (상세) 본문 설명 전문(통짜 텍스트로 보존)
    homepage_url: str | None  # (상세) 주최기관 홈페이지
    prize_top: int | None  # (상세) 최고 상금(원, 정보 없으면 0 또는 null)
    prize_total: str | None  # (상세) 총 상금(원)
    view_count: str | None  # (상세) 조회수
    created_at: str | None  # (상세) 공모전 등록일
    period_status: str  # ongoing/upcoming/always_open/unknown/expired
    period_start: str | None  # 상세의 start_date 기반(목록엔 기간 정보 없음)
    period_end: str | None  # 상세의 end_date 기반
    period_basis: str | None
    raw_period_text: str | None
