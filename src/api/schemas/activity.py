"""
공통 활동(Activity) Pydantic 스키마 — MongoDB `common_activities` 컬렉션의 API 계약.

역할/범위: FastAPI 요청/응답 바디의 유효성 검사와 직렬화만 담당한다. `common_activities` 문서
구조 자체의 유일 진실은 `src/common/dto/common_activity.py`의 `CommonActivity` dataclass다 —
여기 정의된 필드 목록이 그 dataclass와 어긋나지 않는지는
`tests/unit/test_common_activity_dto.py`가 자동 검증한다. 필드를 추가/삭제할 때는 두 파일을
같은 작업에서 함께 고친다.
"""

from datetime import date, datetime

from pydantic import BaseModel, Field


class CrossSourceRef(BaseModel):
    """같은 활동을 볼 수 있는 다른 출처 하나 — `src/common/dto/common_activity.py`의
    `CrossSourceRef` dataclass와 동일한 필드(매칭/중복 판정 로직은 다음 라운드 작업, 그 파일의
    `also_available_on` 설명 참고)."""

    source: str = Field(..., description="그 출처의 collector source 값(예: 'campuspick')")
    source_native_id: str = Field(..., description="그 출처 안에서의 원본 ID")
    detail_url: str | None = Field(default=None, description="그 출처의 상세 페이지 URL(있으면)")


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

    also_available_on: list[CrossSourceRef] = Field(
        default_factory=list,
        description=(
            "이 활동을 볼 수 있는 다른 출처 목록(교차 출처 병합용 필드). 매칭/중복 판정 알고리즘은 "
            "아직 구현되지 않아 기본값은 빈 리스트다 — src/common/dto/common_activity.py의 "
            "also_available_on 설명 참고."
        ),
    )


class ActivityCreate(ActivityBase):
    """수집 파이프라인(scripts/run_collectors.py)이 upsert할 때 사용하는 입력 스키마."""

    pass


class ActivityRead(ActivityBase):
    """API 응답 스키마 — DB의 _id를 문자열 id로, 수집/수정 시각을 함께 내려준다."""

    id: str = Field(..., description="Mongo _id를 문자열로 변환한 값")
    opportunity_id: str = Field(
        ...,
        description=(
            "f'{source}:{source_native_id}' 형태의 소스 무관 단일 안정 식별자 — 서버가 계산해서 "
            "채운다(클라이언트가 PUT으로 값을 보내도 무시되고 항상 source+source_native_id로 "
            "재계산된다). first_collected_at/last_seen_at과 같은 이유로 ActivityBase가 아니라 "
            "여기에만 있다 — 클라이언트가 직접 입력하는 값이 아니라 서버가 관리하는 값이기 때문."
        ),
    )
    first_collected_at: datetime = Field(..., description="이 문서가 최초로 저장된 시각(UTC)")
    last_seen_at: datetime = Field(..., description="가장 최근 수집에서 이 문서가 갱신된 시각(UTC)")

    model_config = {"from_attributes": True}


class ActivityListResponse(BaseModel):
    total: int
    items: list[ActivityRead]
