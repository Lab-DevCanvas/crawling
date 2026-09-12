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

## `opportunity_id`

`f"{source}:{source_native_id}"` 형태의 파생 문자열이다 — Mongo `_id`(ObjectId, API 응답의
`id`)와 별개로, 소스에 무관하게 항상 같은 값으로 재현되는 단일 식별자가 필요해 추가했다
(`normalize_item()`이 정규화 직후 채운다, `src/common/normalize.py` 참고). `_id`는 재수집해도
바뀌지 않지만 문서를 재생성하면 값이 달라질 수 있는 반면, `opportunity_id`는 같은 소스·같은
원본 ID라면 DB를 새로 만들어도 항상 동일하다.

## `also_available_on` — 교차 출처(cross-source) 목록 필드 (스키마만 준비, 매칭 로직은 다음 라운드)

서로 다른 플랫폼(예: 링커리어·캠퍼스픽)에 같은 공모전이 각각 올라온 경우를 하나의 통합 문서로
합칠 때, "이 활동을 어느 출처들에서도 볼 수 있는지"를 담을 자리다. **이번 라운드에서는 이 필드를
채우는 매칭(중복 판정) 알고리즘을 구현하지 않는다** — 같은 활동인지 판정하는 로직(제목 유사도,
기관명, 기간 등을 이용한 매칭)은 별도 라운드 작업이다. 지금은 항상 빈 리스트(`[]`)로 시작하고,
클라이언트나 정규화 함수가 명시적으로 채우지 않는 한 비어 있다 — 기존 11개 소스의 정규화 함수
(`src/common/normalize.py`)도 이번 라운드에서는 이 필드를 채우지 않는다(`mongodb-schema.md`
"교차 출처 목록" 절 참고).

## 2단계(데이터 정제) 필드 — `organization`/`application`/`benefits`/`regions`/`tags`/`status`/
## `refinement_confidence`/`refined_at` (REQ-F-008)

`src/common/refinement/structured_extraction.py`가 raw 문서를 Claude API로 구조화 추출한 결과를
담는 필드들이다. 수집 시점에는 채워지지 않고(그래서 전부 기본값 `None`/빈 컬렉션) 정제 배치가
따로 실행돼야 채워진다 — `opportunity_id`와 마찬가지로 서버(정제 파이프라인)가 계산해서 채우는
값이므로 `ActivityBase`가 아니라 `ActivityRead`에만 있다(`src/api/schemas/activity.py`).
`eligibility_rule`(자격조건 구조화, REQ-F-011)과 `publish_status`/`quality_issues`(품질 게이트,
REQ-F-014)는 아직 이 dataclass에 없다 — 해당 요구사항 구현 시 추가된다.
"""

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class CrossSourceRef:
    """같은 활동을 볼 수 있는 다른 출처 하나. 매칭(중복 판정) 로직이 아직 없으므로 지금은 손으로
    채우거나 API로 등록하는 용도로만 쓰인다."""

    source: str  # 그 출처의 collector source 값(예: "campuspick")
    source_native_id: str  # 그 출처 안에서의 원본 ID
    detail_url: str | None = None  # 그 출처의 상세 페이지 URL(있으면)


@dataclass
class OrganizationInfo:
    """REQ-F-008이 추출한 주관기관 정보. `evidence`는 원문에서 이 값의 근거가 된 문장(그대로
    인용) — 비어 있으면 호출부가 신뢰도를 낮춰야 한다(seed 원칙 "근거_없는_확정_금지")."""

    name: str | None
    evidence: str | None


@dataclass
class ApplicationInfo:
    """REQ-F-008이 추출한 지원 정보. 기존 `period_start`/`period_end`(모집 상태 판정용)와는
    별개로, "실제로 어디서 어떻게 지원하는지"를 담는다 — 두 필드 체계는 당장 통합하지 않는다
    (`logs/opportunity-collector.md` 2단계 seed의 ontology_schema 설명 참고)."""

    start_date: str | None  # ISO 8601(YYYY-MM-DD), 원문에 없거나 불확실하면 None
    deadline: str | None
    url: str | None
    evidence: str | None


@dataclass
class BenefitItem:
    """REQ-F-008이 추출한 혜택 항목 하나(예: {"type": "상금", "amount": "대상 100만원"}).
    `amount_krw`는 REQ-F-009가 `amount` 원문에서 뽑아낸 숫자값(원 단위) — 못 뽑으면 None이고,
    `amount` 원문은 대체되지 않고 그대로 남는다(`src/common/refinement/normalization.py` 참고)."""

    type: str | None
    amount: str | None
    evidence: str | None
    amount_krw: int | None = None


@dataclass
class CommonActivity:
    opportunity_id: str  # f"{source}:{source_native_id}" — 소스 무관 단일 안정 식별자(normalize_item()이 채움)
    title: str | None  # 활동/공고 이름
    source: str  # 데이터 출처(collector의 source 값, 예: "linkareer", "bokjiro")
    source_native_id: str  # 출처 사이트 원본 ID(문자열로 통일 보관)
    # REQ-F-010(2단계) — 4종("contest"/"government-policy"/"activity"/"job")에서 8종으로 전환 중.
    # 8종 전체 목록/전환 배경은 src/common/refinement/categorization.py의 CATEGORY_CHOICES 참고
    # (그 파일이 유일 진실 — 여기서 값 목록을 다시 나열하지 않는다). 재수집 시점 기본값은
    # normalize.py가 채우고, AI 재분류 결과는 category_confidence/category_classified_at과
    # 함께 ActivityRepository.apply_category()가 덮어쓴다.
    category: str
    detail_url: str | None  # 원본 상세 페이지 URL
    summary: str | None  # 내용 요약(각 소스의 설명/요약 필드에서 매핑)
    period_status: str  # ongoing | upcoming | always_open | unknown | expired
    period_start: str | None  # 시작일(ISO 문자열), 없으면 None
    period_end: str | None  # 종료일(ISO 문자열), 없으면 None
    raw_period_text: str | None  # 원본 기간 텍스트(검증용 원본 보존, 대부분 소스는 None)
    first_collected_at: datetime  # 이 문서가 처음 저장된 시각(UTC, 재수집돼도 안 바뀜)
    last_seen_at: datetime  # 가장 최근 수집에서 이 문서가 갱신된 시각(UTC)
    also_available_on: list[CrossSourceRef] = field(default_factory=list)  # 이 활동을 볼 수 있는 다른 출처 목록(매칭 로직은 다음 라운드, 위 설명 참고)
    # 2단계(REQ-F-008) — 위 클래스 docstring 참고. 정제 전 문서는 전부 기본값 그대로다.
    organization: OrganizationInfo | None = None
    application: ApplicationInfo | None = None
    benefits: list[BenefitItem] = field(default_factory=list)
    regions: list[str] = field(default_factory=list)  # 표준 지역 코드 배열(REQ-F-009, src/common/refinement/normalization.py의 REGION_CODES)
    tags: list[str] = field(default_factory=list)
    status: str | None = None  # OPEN | CLOSED | CANCELLED | UNKNOWN — period_status와 다른 축(모집 상태 자체)
    refinement_confidence: float | None = None  # 이 정제 결과 전체에 대한 신뢰도(0~1), REQ-F-014 품질 게이트가 씀
    refined_at: datetime | None = None  # 정제 결과가 마지막으로 계산된 시각(UTC), 아직 정제 안 됐으면 None
    # REQ-F-010 — category 값 자체는 위에 이미 있다(재분류 시 그 필드를 직접 덮어씀). 아래 둘은
    # "언제, 얼마나 확신을 갖고" 분류했는지의 감사 기록 — category처럼 원문 한 문장을 인용하는 값이
    # 아니라 문서 전체를 읽는 분류 판단이라 evidence는 두지 않는다(status와 동일한 논리,
    # src/common/refinement/structured_extraction.py의 _evidence_completeness_cap() 참고).
    category_confidence: float | None = None
    category_classified_at: datetime | None = None
