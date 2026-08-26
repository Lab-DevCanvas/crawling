"""
CommonActivity — `common_activities` 컬렉션 문서 하나의 구조(전 소스 통합 스키마).

역할/범위: `src/common/dto/raw/<source>.py`가 소스별 raw 문서 구조를 타입으로 명시하는 것과 같은
목적으로, 11개 소스가 정규화(`src/common/normalize.py`)를 거쳐 공통으로 저장되는 `common_activities`
문서 구조를 타입으로 명시한다. raw DTO와 달리 소스가 여러 개여도 스키마는 하나뿐이므로(모든 소스가
같은 필드 집합으로 수렴하는 것이 정규화의 목적) 파일도 하나다.

**이 dataclass가 유일 진실(원본)이다.** `src/api/schemas/activity.py`의 pydantic 모델
(`ActivityBase` 등)은 API 요청/응답 검증·직렬화를 담당할 뿐 필드 목록을 독립적으로 정의하지 않는다
— 두 정의가 어긋나지 않는지는 `tests/unit/test_common_activity_dto.py`가 필드명 집합 비교로
자동 검증한다. 필드를 추가/삭제하면 이 파일과 `activity.py`를 같은 작업에서 함께 고친다.
"""

from dataclasses import dataclass
from datetime import datetime


@dataclass
class CommonActivity:
    title: str | None  # 활동/공고 이름
    source: str  # 데이터 출처(collector의 source 값, 예: "linkareer", "bokjiro")
    source_native_id: str  # 출처 사이트 원본 ID(문자열로 통일 보관)
    category: str  # "contest" | "government-policy" | "activity" | "job"
    detail_url: str | None  # 원본 상세 페이지 URL
    summary: str | None  # 내용 요약(각 소스의 설명/요약 필드에서 매핑)
    period_status: str  # ongoing | upcoming | always_open | unknown | expired
    period_start: str | None  # 시작일(ISO 문자열), 없으면 None
    period_end: str | None  # 종료일(ISO 문자열), 없으면 None
    raw_period_text: str | None  # 원본 기간 텍스트(검증용 원본 보존, 대부분 소스는 None)
    first_collected_at: datetime  # 이 문서가 처음 저장된 시각(UTC, 재수집돼도 안 바뀜)
    last_seen_at: datetime  # 가장 최근 수집에서 이 문서가 갱신된 시각(UTC)
