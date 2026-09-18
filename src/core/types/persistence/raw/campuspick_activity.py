"""
campuspick_activity(캠퍼스픽/에브리커리어, 대외활동) raw 데이터 타입 —
`raw_campuspick_activity` 컬렉션 문서 하나의 구조.

역할/범위: `src/collectors/activity/campuspick/campuspick_activity.py`가 반환하는 dict의 필드/의미를
타입으로 명시한다. 공모전 버전(`source="campuspick"`)의 DTO는 `campuspick.py`(이 폴더)에 있다.
"""

from dataclasses import dataclass


@dataclass
class CampuspickActivityRaw:
    source: str  # 고정값 "campuspick_activity"
    activity_id: str | None  # 캠퍼스픽 내부 활동 ID
    title: str | None  # 활동 제목
    organization: str | None  # 주최기관명(목록 제공)
    detail_url: str | None  # 상세페이지 링크
    detail_text: str | None  # (상세) 본문 설명 전문(통짜 텍스트로 보존)
    homepage_url: str | None  # (상세) 지원/홈페이지 링크
    view_count: int | None  # (상세) 조회수
    created_at: str | None  # (상세) 등록일
    period_status: str  # ongoing/upcoming/always_open/unknown/expired
    period_start: str | None  # 상세의 start_date 기반
    period_end: str | None  # 상세의 end_date 기반
    period_basis: str | None
    raw_period_text: str | None
