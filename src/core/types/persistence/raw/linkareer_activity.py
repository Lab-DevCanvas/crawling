"""
linkareer_activity(링커리어, 대외활동/교육/동아리) raw 데이터 타입 —
`raw_linkareer_activity` 컬렉션 문서 하나의 구조.

역할/범위: `src/collectors/activity/linkareer/linkareer_activity.py`가 반환하는 dict의 필드/의미를
타입으로 명시한다. 공모전 버전(`source="linkareer"`)의 DTO는 `linkareer.py`(이 폴더)에 별도로 있다 —
같은 사이트라도 source가 다르면 raw 컬렉션과 DTO 모두 분리한다.
"""

from dataclasses import dataclass


@dataclass
class LinkareerActivityRaw:
    source: str  # 고정값 "linkareer_activity"
    sub_category: str  # "activity"(대외활동) | "education"(교육) | "club"(동아리)
    activity_id: str | None  # 링커리어 내부 활동 ID
    title: str | None  # 활동/프로그램 제목
    organization: str | None  # 주최기관명
    detail_url: str | None  # 상세페이지 링크
    view_count: int | None  # 조회수
    period_status: str  # ongoing/upcoming/always_open/unknown/expired
    period_start: str | None
    period_end: str | None
    period_basis: str | None
    raw_period_text: str | None
    categories: list[str] | None  # (상세) 분야 목록
    targets: list[str] | None  # (상세) 응모대상 목록
    benefits: list[str] | None  # (상세) 혜택 내역 목록
    regions: list[str] | None  # (상세) 지역 제한 목록
    homepage_url: str | None  # (상세) 주최기관 홈페이지
    manager_name: str | None  # (상세) 담당자명
    manager_email: str | None  # (상세) 담당자 이메일
    manager_phone: str | None  # (상세) 담당자 전화번호

    detail_text: str | None = None  # 상세 공고 본문(문단 보존)
