"""
공통 활동(Activity) Pydantic 스키마 — MongoDB `common_activities` 컬렉션의 API 계약.

역할/범위: FastAPI 요청/응답 바디의 유효성 검사와 직렬화만 담당한다. `common_activities` 문서
구조 자체의 유일 진실은 `src/core/types/persistence/common_activity.py`의 `CommonActivity` dataclass다 —
여기 정의된 필드 목록이 그 dataclass와 어긋나지 않는지는
`tests/unit/test_common_activity_dto.py`가 자동 검증한다. 필드를 추가/삭제할 때는 두 파일을
같은 작업에서 함께 고친다.
"""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from src.core.services.collection.taxonomy import MainCategory
from src.core.types.persistence.schema_versions import (
    CURRENT_PROCESSING_VERSION,
    CURRENT_SCHEMA_VERSION,
)


class CollectedFact(BaseModel):
    """원문에서 수집한 표시용 조건. 자격 판정 결과가 아니다."""

    key: str
    label: str
    value: str


class CollectedContent(BaseModel):
    """수집 원문의 본문과 공개 조건. 기존 문서는 비어 있을 수 있다."""

    description: str | None = None
    facts: list[CollectedFact] = Field(default_factory=list)
    activity_regions: list[str] = Field(
        default_factory=list, description="수집한 활동·근무 장소의 시도 코드. 거주 자격과 구분한다."
    )
    activity_mode: Literal["ONLINE", "OFFLINE", "HYBRID"] | None = Field(
        default=None, description="활동 진행 방식. 미상 또는 상충 시 null"
    )


class CrossSourceRef(BaseModel):
    """같은 활동을 볼 수 있는 다른 출처 하나 — `src/core/types/persistence/common_activity.py`의
    `CrossSourceRef` dataclass와 동일한 필드 — 어떤 문서끼리 같은 활동으로 묶이는지는
    `src/core/services/refinement/dedup.py`가 판정한다(그 파일의 `also_available_on` 설명 참고)."""

    source: str = Field(..., description="그 출처의 collector source 값(예: 'campuspick')")
    source_native_id: str = Field(..., description="그 출처 안에서의 원본 ID")
    detail_url: str | None = Field(default=None, description="그 출처의 상세 페이지 URL(있으면)")


class OrganizationInfo(BaseModel):
    """`src/core/types/persistence/common_activity.py`의 `OrganizationInfo` dataclass와 동일한 필드 —
    `src/core/services/refinement/structured_extraction.py`의 AI 구조화 추출이 채운다."""

    name: str | None = Field(default=None, description="주관기관명")
    evidence: str | None = Field(default=None, description="원문에서 이 값의 근거가 된 문장")


class ApplicationInfo(BaseModel):
    """`src/core/types/persistence/common_activity.py`의 `ApplicationInfo` dataclass와 동일한 필드 —
    `src/core/services/refinement/structured_extraction.py`의 AI 구조화 추출이 채운다."""

    start_date: str | None = Field(default=None, description="지원 시작일(ISO), 불확실하면 None")
    deadline: str | None = Field(default=None, description="지원 마감일(ISO), 불확실하면 None")
    url: str | None = Field(default=None, description="실제 지원 페이지 URL")
    evidence: str | None = Field(default=None, description="원문에서 이 값의 근거가 된 문장")


class BenefitItem(BaseModel):
    """`src/core/types/persistence/common_activity.py`의 `BenefitItem` dataclass와 동일한 필드
    — `type`/`amount`/`evidence`는 `src/core/services/refinement/structured_extraction.py`가 원문에서 뽑고,
    `amount_krw`는 `src/core/services/refinement/value_normalization.py`가 그 `amount` 원문에서 숫자를 뽑아 채운다."""

    type: str | None = Field(default=None, description="혜택 종류(예: '상금', '수료증')")
    amount: str | None = Field(default=None, description="금액/규모 원문(예: '대상 100만원')")
    evidence: str | None = Field(default=None, description="원문에서 이 값의 근거가 된 문장")
    amount_krw: int | None = Field(
        default=None, description="amount 원문에서 뽑은 원(KRW) 숫자값, 못 뽑으면 None"
    )


class EligibilityCondition(BaseModel):
    """`src/core/types/persistence/common_activity.py`의 `EligibilityCondition` dataclass와 동일한 필드 —
    `src/core/services/refinement/eligibility.py`가 자연어 자격조건 서술을 이 형태로 구조화한다."""

    field: str = Field(..., description="age | region | education | employment | income | date")
    operator: str = Field(..., description="IN(허용 목록) | BETWEEN([min,max]) | EQ(단일값)")
    value: list = Field(..., description="operator에 따라 해석되는 값 목록")
    negate: bool = Field(..., description="True면 NOT — 이 조건을 만족하면 오히려 부적격")
    evidence: str | None = Field(default=None, description="원문에서 이 조건의 근거가 된 문장")


class EligibilityRuleGroup(BaseModel):
    """`src/core/types/persistence/common_activity.py`의 `EligibilityRuleGroup` dataclass와 동일한 필드 —
    그룹 내부 conditions는 OR, 그룹 간은 AND로 해석한다."""

    conditions: list[EligibilityCondition]


class EligibilityRule(BaseModel):
    """`src/core/types/persistence/common_activity.py`의 `EligibilityRule` dataclass와 동일한 필드 —
    `src/core/services/refinement/eligibility.py`가 만든 자격조건 규칙 트리의 최상위."""

    groups: list[EligibilityRuleGroup] = Field(default_factory=list)
    manual_checks: list[str] = Field(
        default_factory=list, description="자동 판정 불가 조건의 원문 서술"
    )


class ActivityBase(BaseModel):
    """공모전/정책/대외활동 등 모든 소스가 공유하는 정규화된 필드."""

    title: str = Field(..., description="활동/공고 이름")
    source: str = Field(
        ..., description="데이터 출처(collector의 source 값, 예: 'linkareer', 'bokjiro')"
    )
    source_native_id: str = Field(..., description="출처 사이트 원본 ID(문자열로 통일 보관)")
    category: str = Field(
        ...,
        description=(
            "대분류 — 허용값의 유일 진실은 src/core/services/refinement/categorization.py의 "
            "CATEGORY_CHOICES다(contest/activity/job/internship/scholarship/youth-policy/"
            "housing/startup-support). 재분류 배치가 아직 닿지 않은 문서에는 그 이전 체계의 "
            "값('government-policy' 등)이 남아 있을 수 있다."
        ),
    )
    detail_url: str | None = Field(default=None, description="원본 상세 페이지 URL")
    summary: str | None = Field(
        default=None, description="내용 요약(각 소스의 설명/요약 필드에서 매핑)"
    )

    # 시간(기간) — src/collectors/period.py(judge_period) 산출 필드를 그대로 재사용
    period_status: str = Field(
        ..., description="ongoing | upcoming | always_open | unknown | expired"
    )
    period_start: date | None = Field(default=None, description="시작일(ISO), 없으면 None")
    period_end: date | None = Field(default=None, description="종료일(ISO), 없으면 None")
    raw_period_text: str | None = Field(
        default=None, description="원본 기간 텍스트(검증용 원본 보존)"
    )

    also_available_on: list[CrossSourceRef] = Field(
        default_factory=list,
        description=(
            "이 활동을 볼 수 있는 다른 출처 목록(교차 출처 병합용 필드). "
            "src/core/services/refinement/dedup.py의 find_duplicate_candidates()가 자동으로 중복을 "
            "판정해 흡수하는 쪽(primary) 문서에 채운다 — src/core/types/persistence/common_activity.py의 "
            "also_available_on 설명 참고. 병합된 적 없는 활동은 기본값인 빈 리스트다."
        ),
    )


class ActivityCreate(ActivityBase):
    """수집 파이프라인(scripts/run_collectors.py)이 upsert할 때 사용하는 입력 스키마."""

    pass


class ActivityRead(ActivityBase):
    """API 응답 스키마 — DB의 _id를 문자열 id로, 수집/수정 시각을 함께 내려준다."""

    collected_content: CollectedContent | None = Field(
        default=None, description="원문에서 직접 수집한 설명과 조건"
    )
    main_category: MainCategory | None = Field(None, description="탐색 대분류")
    sub_categories: list[str] = Field(default_factory=list, description="탐색 중분류 코드 목록")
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
    application_url: str | None = Field(
        default=None, description="수집 시점에 확인한 홈페이지 지원 URL(없거나 미확인이면 null)"
    )
    first_collected_at: datetime = Field(..., description="이 문서가 최초로 저장된 시각(UTC)")
    last_seen_at: datetime = Field(..., description="가장 최근 수집에서 이 문서가 갱신된 시각(UTC)")

    # AI 정제 배치가 채우는 필드 — src/core/types/persistence/common_activity.py의 CommonActivity 클래스
    # docstring 참고. opportunity_id와 같은 이유로 ActivityBase가 아니라 여기에만 있다.
    organization: OrganizationInfo | None = Field(
        default=None, description="AI가 추출한 주관기관 정보"
    )
    application: ApplicationInfo | None = Field(default=None, description="AI가 추출한 지원 정보")
    benefits: list[BenefitItem] = Field(default_factory=list, description="AI가 추출한 혜택 목록")
    regions: list[str] = Field(
        default_factory=list,
        description=(
            "표준 지역 코드 배열 — 허용값은 "
            "src/core/services/refinement/value_normalization.py의 REGION_CODES(시도 17개 + NATIONWIDE)"
        ),
    )
    tags: list[str] = Field(default_factory=list, description="AI가 추출한 검색용 태그")
    status: str | None = Field(
        default=None, description="OPEN | CLOSED | CANCELLED | UNKNOWN — period_status와 다른 축"
    )
    refinement_confidence: float | None = Field(
        default=None, description="정제 결과 전체 신뢰도(0~1)"
    )
    refined_at: datetime | None = Field(
        default=None, description="정제 결과가 마지막으로 계산된 시각(UTC)"
    )
    category_confidence: float | None = Field(
        default=None, description="AI 카테고리 재분류 신뢰도(0~1)"
    )
    category_classified_at: datetime | None = Field(
        default=None, description="카테고리가 마지막으로 재분류된 시각(UTC)"
    )
    eligibility_rule: EligibilityRule | None = Field(
        default=None, description="AI가 구조화한 자격조건 규칙"
    )
    eligibility_confidence: float | None = Field(
        default=None, description="자격조건 구조화 신뢰도(0~1)"
    )
    eligibility_classified_at: datetime | None = Field(
        default=None, description="자격조건이 마지막으로 구조화된 시각(UTC)"
    )
    merged_into: str | None = Field(
        default=None, description="이 문서가 흡수된 대상의 opportunity_id — 있으면 이 문서는 복제본"
    )
    merge_confidence: float | None = Field(
        default=None, description="병합 판정 신뢰도(제목 유사도, 0~1)"
    )
    merged_at: datetime | None = Field(default=None, description="병합된 시각(UTC)")
    refined_from_content_hash: str | None = Field(
        default=None,
        description="이 정제 결과를 만든 raw content_hash — 다음 배치가 재추출 여부 판단에 씀",
    )
    refined_by_pipeline_version: int | None = Field(
        default=None,
        description=(
            "이 문서를 마지막으로 정제했을 때의 처리 파이프라인 버전. null이면 아직 정제되지 "
            "않았거나 이 필드가 생기기 전에 정제된 문서다. 수집마다 갱신되는 "
            "processing_version과 다른 축이다."
        ),
    )
    refinement_version: int = Field(
        default=1, description="정제 결과가 의미 있게 바뀔 때만 오르는 버전"
    )
    publish_status: str = Field(
        default="PUBLISHED",
        description=(
            "PUBLISHED | REVIEW_REQUIRED | HIDDEN — src/core/services/refinement/quality_gate.py가 판정한다. "
            "정제 신뢰도가 임계값 미만이거나 "
            "정제할 원문 텍스트 자체가 없으면 REVIEW_REQUIRED로 표시되고 일반 GET /activities에서 숨겨진다 "
            "— include_unpublished=true로만 볼 수 있다. 정제가 아직 한 번도 안 된 문서는 기본값 PUBLISHED."
        ),
    )
    quality_issues: list[str] = Field(
        default_factory=list,
        description="publish_status가 REVIEW_REQUIRED로 판정된 사유 목록(예: low_confidence, no_text)",
    )
    schema_version: int = Field(
        default=CURRENT_SCHEMA_VERSION,
        description=(
            "이 문서가 CommonActivity의 몇 번째 구조 버전으로 저장됐는지. "
            "src/core/types/persistence/common_activity.py의 'schema_version/processing_version' 설명 참고."
        ),
    )
    processing_version: int = Field(
        default=CURRENT_PROCESSING_VERSION,
        description=(
            "이 문서를 만든 수집·정규화 파이프라인(normalize_item())의 버전 — "
            "정제 배치 결과 버전인 refinement_version과는 다른 축."
        ),
    )
    embedding: list[float] | None = Field(
        default=None,
        description=(
            "의미 검색용 임베딩 벡터 — 아직 값을 채우는 코드가 없어 항상 null인 예약 필드다. "
            "임베딩 생성은 문서마다 AI 호출 비용이 들기 때문에 별도 결정 전까지 켜지 않는다"
            "(src/core/types/persistence/common_activity.py의 'embedding' 설명 참고)."
        ),
    )

    model_config = {"from_attributes": True}


class ActivityListResponse(BaseModel):
    total: int
    items: list[ActivityRead]


class ActivitySearchResponse(BaseModel):
    """`GET /activities/search` 응답. `ActivityListResponse`(오프셋, `total` 포함)와
    달리 `next_cursor`를 내려준다 — 커서 기반 페이지네이션은 전체 개수(`total`)를 매 페이지마다
    다시 세지 않는다(그 자체가 offset 방식의 비용/불안정성 원인 중 하나이므로 의도적으로 빼뒀다).
    `next_cursor`가 `None`이면 더 이상 다음 페이지가 없다는 뜻이다."""

    items: list[ActivityRead]
    next_cursor: str | None = Field(
        default=None,
        description="다음 페이지 요청 시 cursor 쿼리파라미터로 그대로 전달한다. None이면 마지막 페이지.",
    )


class ActivityPublishStatusUpdate(BaseModel):
    """관리자 품질 검토 화면이 `PATCH /activities/{activity_id}/publish-status`로
    보내는 요청 바디. `publish_status`는 PUBLISHED/REVIEW_REQUIRED/HIDDEN 중 하나여야 한다 —
    Pydantic `Literal`로 강제하지 않고(그러면 위반 시 FastAPI가 자동으로 422를 반환함) 일반
    `str`로 받아 `ActivityService.set_publish_status()`가 직접 검증하게 한다 — 잘못된 값은 422가
    아니라 400으로 돌려주기 위해서다."""

    publish_status: str = Field(
        ...,
        description="PUBLISHED | REVIEW_REQUIRED | HIDDEN 중 하나. 그 외 값은 400으로 거부된다.",
    )


class CategoryCount(BaseModel):
    code: str
    label: str
    count: int


class CategoryGroup(CategoryCount):
    sub_categories: list[CategoryCount]


class CategoriesResponse(BaseModel):
    items: list[CategoryGroup]


class ActivityCard(ActivityBase):
    """목록 카드. 본문과 내부 정제 정보는 상세 조회에서 제공한다."""

    id: str
    main_category: MainCategory | None = None
    sub_categories: list[str] = Field(default_factory=list)
    regions: list[str] = Field(default_factory=list)
    application_url: str | None = None
    eligibility_rule: EligibilityRule | None = None
    eligibility_confidence: float | None = None
    collected_content: CollectedContent | None = None
    first_collected_at: datetime
    last_seen_at: datetime


class CardPage(BaseModel):
    total: int
    items: list[ActivityCard]


class HomeResponse(BaseModel):
    latest: CardPage
    today: CardPage


class BrowseResponse(CardPage):
    page: int
    page_size: int
    categories: dict[str, str]
