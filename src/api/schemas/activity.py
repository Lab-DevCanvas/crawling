"""
공통 활동(Activity) Pydantic 스키마 — MongoDB `common_activities` 컬렉션의 API 계약.

역할/범위: FastAPI 요청/응답 바디의 유효성 검사와 직렬화 형태를 정의한다. DB 저장 형식(레포지토리 계층이
다루는 dict)과 API 계약(이 파일)은 의도적으로 분리되어 있다 — DB 필드가 늘어나도 API 응답에 노출할지는
여기서 별도로 결정한다.

공통 필드 4종(이름/시간/내용/출처)은 사용자가 원 요청에서 지정한 최소 요구사항이며, 그 외 필드는 실제
collector 출력(각 모듈 docstring의 "출력 데이터 구조 예시" 참고)에서 자주 재사용되는 것들을 추가했다.
"""

from datetime import date, datetime

from pydantic import BaseModel, Field


class ActivityBase(BaseModel):
    """공모전/정책/대외활동 등 모든 소스가 공유하는 정규화된 필드."""

    title: str = Field(..., description="활동/공고 이름")
    source: str = Field(..., description="데이터 출처(collector의 source 값, 예: 'linkareer', 'bokjiro')")
    source_native_id: str = Field(..., description="출처 사이트 원본 ID(문자열로 통일 보관)")
    category: str = Field(..., description="'contest' | 'government-policy' | 'activity' | 'job' 등 대분류")
    detail_url: str | None = Field(default=None, description="원본 상세 페이지 URL")
    summary: str | None = Field(default=None, description="내용 요약(각 소스의 설명/요약 필드에서 매핑)")

    # 시간(기간) — src/collectors/period.py(judge_period) 산출 필드를 그대로 재사용
    period_status: str = Field(..., description="ongoing | upcoming | always_open | unknown | expired")
    period_start: date | None = Field(default=None, description="시작일(ISO), 없으면 None")
    period_end: date | None = Field(default=None, description="종료일(ISO), 없으면 None")
    raw_period_text: str | None = Field(default=None, description="원본 기간 텍스트(검증용 원본 보존)")


class ActivityCreate(ActivityBase):
    """수집 파이프라인(scripts/run_collectors.py)이 upsert할 때 사용하는 입력 스키마."""

    pass


class ActivityRead(ActivityBase):
    """API 응답 스키마 — DB의 _id를 문자열 id로, 수집/수정 시각을 함께 내려준다."""

    id: str = Field(..., description="Mongo _id를 문자열로 변환한 값")
    first_collected_at: datetime = Field(..., description="이 문서가 최초로 저장된 시각(UTC)")
    last_seen_at: datetime = Field(..., description="가장 최근 수집에서 이 문서가 갱신된 시각(UTC)")

    model_config = {"from_attributes": True}


class ActivityListResponse(BaseModel):
    total: int
    items: list[ActivityRead]
