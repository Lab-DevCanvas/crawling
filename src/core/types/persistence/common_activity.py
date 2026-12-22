"""
CommonActivity — `common_activities` 컬렉션 문서 하나의 구조(전 소스 통합 스키마).

역할/범위: `src/core/types/persistence/raw/<source>.py`가 소스별 raw 문서 구조를 타입으로 명시하는
것과 같은 목적으로, 각 소스가 정규화(`src/core/services/collection/schema_mapping.py`)를 거쳐
공통으로 저장되는 `common_activities` 문서 구조를 타입으로 명시한다. raw DTO와 달리 소스가 여러
개여도 스키마는 하나뿐이므로(모든 소스가 같은 필드 집합으로 수렴하는 것이 정규화의 목적) 파일도
하나다.

**이 dataclass가 유일 진실(원본)이다.** `src/api/schemas/activity.py`의 pydantic 모델
(`ActivityBase` 등)은 API 요청/응답 검증·직렬화를 담당할 뿐 필드 목록을 독립적으로 정의하지 않는다
— 두 정의가 어긋나지 않는지는 `tests/unit/test_common_activity_dto.py`가 필드명 집합 비교로
자동 검증한다. 필드를 추가/삭제하면 이 파일과 `activity.py`를 같은 작업에서 함께 고친다.

## `application_url`

수집 시점에 원천에서 확인한 홈페이지 지원 주소다. 잡코리아 정규화가 raw의 값을 옮기며,
옛 문서와 홈페이지 지원이 없는 문서는 None으로 읽는다. 원문 링크인 detail_url과 구분하고
AI 정제 필드 application과 독립적으로 유지한다. 기존 공고 보충도 이 필드만 채운다.

## `opportunity_id`

`f"{source}:{source_native_id}"` 형태의 파생 문자열이다 — Mongo `_id`(ObjectId, API 응답의
`id`)와 별개로, 소스에 무관하게 항상 같은 값으로 재현되는 단일 식별자를 제공한다
(`normalize_item()`이 정규화 직후 채운다, `src/core/services/collection/schema_mapping.py` 참고). `_id`는 재수집해도
바뀌지 않지만 문서를 재생성하면 값이 달라질 수 있는 반면, `opportunity_id`는 같은 소스·같은
원본 ID라면 DB를 새로 만들어도 항상 동일하다.

## `also_available_on` — 교차 출처(cross-source) 목록 필드 (중복 자동 매칭으로 채워짐)

서로 다른 플랫폼(예: 링커리어·캠퍼스픽)에 같은 공모전이 각각 올라온 경우를 하나의 통합 문서로
합칠 때, "이 활동을 어느 출처들에서도 볼 수 있는지"를 담는다. 이 필드를 채우는 매칭(중복 판정)
알고리즘은 `src/core/services/refinement/dedup.py`의 `find_duplicate_candidates()`(제목 유사도
`difflib` + 기관명/연도·계절·차수/지역 충돌 검사)가 정제 파이프라인(`refinement_runner.py`)
실행 시 자동 수행하고, `ActivityRepository.merge_documents()`가 실제로 이 필드를 채운다(아래
"`merged_into`/`merge_confidence`/`merged_at`" 절, `docs/mongodb-schema.md` "교차 출처(cross-source) 병합" 절
참고). 각 소스의 정규화 함수(`src/core/services/collection/schema_mapping.py`)는 수집 시점에는 이 필드를
채우지 않는다 — 항상 정제 배치가 별도로 채운다. 아직 병합된 적 없는 활동은 기본값인 빈
리스트(`[]`)다.

## 2단계(데이터 정제) 필드 — `organization`/`application`/`benefits`/`regions`/`tags`/`status`/
## `refinement_confidence`/`refined_at`

`src/core/services/refinement/structured_extraction.py`가 raw 문서를 AI로 구조화 추출한 결과를
담는 필드들이다. 수집 시점에는 채워지지 않고(그래서 전부 기본값 `None`/빈 컬렉션) 정제 배치가
따로 실행돼야 채워진다 — `opportunity_id`와 마찬가지로 서버(정제 파이프라인)가 계산해서 채우는
값이므로 `ActivityBase`가 아니라 `ActivityRead`에만 있다(`src/api/schemas/activity.py`).

## `publish_status`/`quality_issues` (품질 게이트)

`src/core/services/refinement/quality_gate.py`의 `evaluate_quality()`가 구조화 추출(정제) 결과 직후 판정한
값이다. `publish_status`는 `PUBLISHED`(기본값)/`REVIEW_REQUIRED`/`HIDDEN` 3종 — 정제 신뢰도
(`refinement_confidence`)가 `Settings.refinement_confidence_threshold`(기본 0.75) 미만이거나
정제할 원문 텍스트 자체가 없으면(`no_text`) `REVIEW_REQUIRED`로 표시만 하고
`ActivityRepository.find_many()`가 기본적으로 숨긴다(사람이 검토·수정하는 관리자 화면은 이
저장소 범위 밖이다 — 이 저장소는 상태를 바꾸는 API만 제공한다). **정제 자체가 아직 한 번도 안 된
문서(`refinement_confidence is None`)는 `PUBLISHED`로 둔다** — "정보가 없다"를 "품질이 나쁘다"로
취급하지 않는다는 엔지니어링 판단이며,
`SourceConfigRepository.is_enabled()`가 소스 미등록 시 `True`를 반환하는 것과 같은
"레코드 없음 = 안전한 기본값" 원칙을 따른다. `HIDDEN`은 이 게이트가 자동으로 매기지 않는다 —
관리자 품질 검토 화면
(`PATCH /activities/{activity_id}/publish-status`, `src/api/routers/activities.py`)이 수동으로
지정하는 용도다.
`quality_issues`는 `REVIEW_REQUIRED`로 판정된 사유 목록(예: `["low_confidence"]`, `["no_text"]`)
— `PUBLISHED`면 항상 빈 리스트다. 관리자가 `publish-status` 엔드포인트로 상태만 바꿔도
`quality_issues`는 그대로 남는다(감사 기록, `ActivityRepository.set_publish_status()` 참고).

## `merged_into`/`merge_confidence`/`merged_at` (교차 출처 병합)

서로 다른 소스에 올라온 같은 활동을 자동으로 병합할 때, 실제로 필드를 하나로 합치지 않고
"이 문서는 다른 문서에 흡수됐다"는 포인터만 남긴다(`merged_into` = 흡수한 쪽의
`opportunity_id`) — 원본 문서 자체를 지우거나 필드를 덮어써 합치면 나중에 되돌릴 수 없는
반면, 포인터만 남기면 잘못된 병합을 언제든 분리할 수 있기 때문이다. 흡수하는 쪽(primary) 문서는
`also_available_on`(위 설명)에 흡수된 문서의 `CrossSourceRef`를 추가해 "이 활동을 어디서도
볼 수 있는지"를 드러낸다. 원복(`ActivityRepository.unmerge_document()`)은 이 포인터와
`also_available_on` 항목을 각각 지우기만 하면 되므로 항상 가역적이다.

## `eligibility_rule` (자격조건 규칙 트리)

`src/core/services/refinement/eligibility.py`가 구조화 추출 결과의 `eligibility_description`(자연어 서술)을
규칙 트리로 구조화한 결과다. AND/OR/NOT/BETWEEN/IN 연산자를 완전한 재귀 트리 대신 2단 구조
(그룹 간 AND, 그룹 내부 OR)로 표현한다 — 실제 자격조건은 대부분 "(만 19~39세) AND
(서울 또는 경기 거주)"처럼 얕은 depth라, 완전 재귀 트리보다 스키마/구현이 단순하면서 표현력은
충분하다. `NOT`은 개별 조건의 `negate` 플래그로, `BETWEEN`/`IN`은 `operator`로 표현한다.

**표현력 한계**: 이 구조는 AND-of-OR(CNF)만 표현 가능하다 — "(대학생이면서 학점 3.0 이상) 또는
(일반인이면서 경력 3년 이상)"처럼 OR로 묶인 조건 묶음(DNF)은 정확히 표현할 수 없다. 이런
"이중 트랙" 자격조건을 실제로 얼마나 자주 만나는지, AI가 이런 경우 `manual_checks`로 잘
떨어뜨리는지는 `ANTHROPIC_API_KEY` 발급 후 실측 관찰이 필요하다(`src/core/services/refinement/eligibility.py`
모듈 docstring 참고).

## `refined_from_content_hash`/`refinement_version` (재정제 스킵 · 정제 결과 버전)

정제 배치(`refinement_runner.py`)를 반복 실행(하루 2회 등)할 때, raw 원문이 안 바뀌었으면
구조화 추출·카테고리 분류·자격 구조화를 다시 하지 않는다 — 내용이 그대로인 문서에 매번 전체
AI 호출을 반복하는 것은 순수한 비용 낭비이기 때문이다. `refined_from_content_hash`는 이 문서를
마지막으로 성공적으로 정제했을 때의
raw 문서 `content_hash`(`RawRepository._content_hash()`)를 기록한다 — 다음 배치가 현재 raw의
`content_hash`와 비교해 같으면 세 AI 호출을 전부 건너뛴다(구조화 추출·카테고리 분류·자격
구조화는 같은 raw 텍스트를 입력으로 쓰므로 하나의 해시로 셋을 함께 게이팅한다).

`refinement_version`은 정제 결과가 **의미 있게** 바뀔 때만 올라간다 — evidence 문구나
confidence 숫자가 미세하게 달라지는 것만으로는 올리지 않고,
`build_signature()`(`src/core/services/refinement/versioning.py`)가 비교하는 "실제 값"(기관명,
지원 URL, 혜택 종류/금액, 지역/태그, 상태, 카테고리, 자격조건 규칙)이 하나라도 달라졌을 때만
올린다. 기본값 1(최초 정제 = 버전 1) — 재정제해도 값이 그대로면 버전은 그대로다.

## `schema_version`/`processing_version`

저장된 문서마다 "어떤 구조로, 어떤 파이프라인 버전이 만들었는지"를 남긴다. `updated_at`에
해당하는 별도 필드는 두지 않는다 — `last_seen_at`이 이미 "이 문서가 가장 최근에 (재)기록된 시각"이라는 동일한
의미로 매 upsert마다 갱신되는 필드이기 때문에(위 클래스 필드 설명 참고), 같은 개념을 두 이름으로
중복 저장하지 않는다는 이 저장소의 원칙(`docs/mongodb-schema.md` 참고)을 따른다.

두 값이 뜻하는 바는 각각 다음과 같다:

- `schema_version`: 이 문서가 `CommonActivity` dataclass의 **몇 번째 구조 버전**으로 저장됐는지
  (필드 집합이 호환되지 않게 바뀌면 이 값을 올린다 — 하위호환 기본값을 둔 필드 추가만으로는
  올리지 않으므로 현재 값은 1이다). 마이그레이션 스크립트가 "이 문서가 구버전 구조라
  변환이 필요한지"를 이 값 하나로 판단할 수 있게 하기 위함.
- `processing_version`: 이 문서를 만든 **수집·정규화 파이프라인**
  (`src/core/services/collection/schema_mapping.py`의 `normalize_item()`)의 버전.
  `refinement_version`(정제 배치의 결과 버전)과는 다른 축이다 — 수집·정규화 로직
  자체가 바뀌었을 때(예: 정규화 매핑 규칙 변경) 이 문서가 그 변경 이전/이후 어느 로직으로
  만들어졌는지 구분하는 용도다.

두 값의 현재 값은 같은 폴더의 `schema_versions.py`가 `CURRENT_SCHEMA_VERSION`/
`CURRENT_PROCESSING_VERSION` 상수로 들고 있고, 쓰기 경로인
`ActivityRepository.upsert_one()`(`src/infra/repositories/activity_repository.py`)이 그 상수로
**매 upsert마다** 덮어써 채운다(신규 저장뿐 아니라 재수집 갱신 때도) — 두 값이 항상 채워져
있음을 문서 하나하나가 아니라 쓰기 경로 자체가 보장하는 구조다(opportunity_id/last_seen_at과 동일한
패턴). 기본값 1 — `refinement_version`과 마찬가지로 아직 채워진 적 없는(레거시)
문서를 typed 조회하면, 읽기 경로인 `to_dto()`
(`src/infra/repositories/activity_dto_mapper.py`)가 같은 상수로 채운다.

## `embedding` (예약 필드, 값을 채우지 않음)

검색 인덱스의 의미 검색용 임베딩을 담을 자리다. 이 파이프라인은
**임베딩을 실제로 생성하지 않는다** — 정제된 제목+요약마다 임베딩 API(예: 이미
구조화 추출이 쓰는 생성 모델류)를 호출하면 건당 비용이 실제로 발생하므로, 도입
여부는 별도로 판단해야 하기 때문이다(`docs/mongodb-schema.md`의 임베딩 관련 설명 참고). 필드만
`list[float] | None`(기본값 `None`)으로 미리 예약해둔다
— 나중에 임베딩 생성을 도입하면 이 필드에 값을 채우기만 하면 되고(하위호환 마이그레이션
불필요, 기존 문서는 계속 `None`으로 typed 조회됨), 벡터 검색 인덱스(Atlas Vector Search 등)를
붙일 때도 이 필드 이름을 그대로
가리키면 된다.
"""

from dataclasses import dataclass, field
from datetime import datetime

from src.core.types.persistence.schema_versions import (
    CURRENT_PROCESSING_VERSION,
    CURRENT_SCHEMA_VERSION,
)


@dataclass
class CrossSourceRef:
    """같은 활동을 볼 수 있는 다른 출처 하나. 정제 파이프라인의 중복 판정
    (`src/core/services/refinement/dedup.py`)이 자동으로 채우며, 손으로 채우거나 API로 등록할 수도 있다."""

    source: str  # 그 출처의 collector source 값(예: "campuspick")
    source_native_id: str  # 그 출처 안에서의 원본 ID
    detail_url: str | None = None  # 그 출처의 상세 페이지 URL(있으면)


@dataclass
class OrganizationInfo:
    """AI 구조화 추출(`src/core/services/refinement/structured_extraction.py`)이 뽑아낸 주관기관 정보.
    `evidence`는 원문에서 이 값의 근거가 된 문장(그대로
    인용) — 비어 있으면 호출부가 신뢰도를 낮춰야 한다("근거 없는 확정 금지" 원칙)."""

    name: str | None
    evidence: str | None


@dataclass
class ApplicationInfo:
    """AI 구조화 추출이 뽑아낸 지원 정보. `period_start`/`period_end`(모집 상태 판정용)와는
    별개로, "실제로 어디서 어떻게 지원하는지"를 담는다 — 두 필드 체계는 통합하지 않는다(모집
    기간과 지원 창구는 서로 다른 축이라 한쪽이 비어도 다른 쪽은 유효하다)."""

    start_date: str | None  # ISO 8601(YYYY-MM-DD), 원문에 없거나 불확실하면 None
    deadline: str | None
    url: str | None
    evidence: str | None


@dataclass
class BenefitItem:
    """AI 구조화 추출이 뽑아낸 혜택 항목 하나(예: {"type": "상금", "amount": "대상 100만원"}).
    `amount_krw`는 금액 정규화(`src/core/services/refinement/value_normalization.py`의 `parse_krw_amount()`)가
    `amount` 원문에서 뽑아낸 숫자값(원 단위) — 못 뽑으면 None이고,
    `amount` 원문은 대체되지 않고 그대로 남는다."""

    type: str | None
    amount: str | None
    evidence: str | None
    amount_krw: int | None = None


@dataclass
class EligibilityCondition:
    """규칙 트리의 잎(leaf) 노드 하나 — 6종 조건 유형 중 하나에 대한 단일 판정 조건.
    `field`는 "age"|"region"|"education"|"employment"|"income"|"date" 중 하나여야 한다
    (유일 진실은 `src/core/services/refinement/eligibility.py`의 `ELIGIBILITY_FIELDS`)."""

    field: str
    operator: str  # "IN"(value가 허용 목록) | "BETWEEN"(value가 [min, max]) | "EQ"(value가 단일값)
    value: list  # 위 operator에 따라 해석 — 항상 리스트로 통일 보관(EQ도 [단일값])
    negate: bool  # True면 NOT(이 조건을 만족하면 오히려 부적격)
    evidence: str | None  # 원문에서 이 조건의 근거가 된 문장


@dataclass
class EligibilityRuleGroup:
    """AND로 묶이는 그룹 하나 — 그룹 내부의 `conditions`는 OR로 묶인다.
    빈 리스트는 있을 수 없다(적어도 조건 하나는 있어야 그룹으로서 의미가 있음)."""

    conditions: list[EligibilityCondition]


@dataclass
class EligibilityRule:
    """자격조건 구조화(`src/core/services/refinement/eligibility.py`)의 최종 산출물.
    `groups`가 비어 있으면(원문에 자동 판정 가능한 조건이 전혀 없으면)
    `manual_checks`만으로 자격조건을 서술한다 — 예: "심사위원 재량 판단" 같은 원천적으로 규칙화
    불가능한 조건."""

    groups: list[EligibilityRuleGroup]  # 그룹 간은 AND
    manual_checks: list[str]  # 자동 판정 불가 조건의 원문 서술(그대로 사람에게 보여줄 문구)


@dataclass
class CollectedFact:
    """출처에서 직접 수집한 표시용 조건. AI 자격 판정과 독립이다."""

    key: str
    label: str
    value: str


@dataclass
class CollectedContent:
    """수집된 원문 설명과 조건. 이미지 본문을 텍스트로 추측하지 않는다."""

    description: str | None = None
    facts: list[CollectedFact] = field(default_factory=list)
    activity_regions: list[str] = field(default_factory=list)
    activity_mode: str | None = None


@dataclass
class CommonActivity:
    opportunity_id: (
        str  # f"{source}:{source_native_id}" — 소스 무관 단일 안정 식별자(normalize_item()이 채움)
    )
    title: str | None  # 활동/공고 이름
    source: str  # 데이터 출처(collector의 source 값, 예: "linkareer", "bokjiro")
    source_native_id: str  # 출처 사이트 원본 ID(문자열로 통일 보관)
    # 카테고리(2단계 AI 분류) — 4종("contest"/"government-policy"/"activity"/"job")에서 8종으로 전환 중.
    # 8종 전체 목록/전환 배경은 src/core/services/refinement/categorization.py의 CATEGORY_CHOICES 참고
    # (그 파일이 유일 진실 — 여기서 값 목록을 다시 나열하지 않는다). 재수집 시점 기본값은
    # collection/schema_mapping.py가 채우고, AI 재분류 결과는 category_confidence/category_classified_at과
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
    main_category: str | None = None
    sub_categories: list[str] = field(default_factory=list)
    also_available_on: list[CrossSourceRef] = field(
        default_factory=list
    )  # 이 활동을 볼 수 있는 다른 출처 목록(중복 자동 매칭으로 채워짐, 위 설명 참고)
    # 2단계(AI 구조화 추출) — 위 클래스 docstring 참고. 정제 전 문서는 전부 기본값 그대로다.
    organization: OrganizationInfo | None = None
    application: ApplicationInfo | None = None
    benefits: list[BenefitItem] = field(default_factory=list)
    regions: list[str] = field(
        default_factory=list
    )  # 표준 지역 코드 배열(src/core/services/refinement/value_normalization.py의 REGION_CODES)
    tags: list[str] = field(default_factory=list)
    status: str | None = (
        None  # OPEN | CLOSED | CANCELLED | UNKNOWN — period_status와 다른 축(모집 상태 자체)
    )
    refinement_confidence: float | None = (
        None  # 이 정제 결과 전체에 대한 신뢰도(0~1), 품질 게이트가 씀
    )
    refined_at: datetime | None = (
        None  # 정제 결과가 마지막으로 계산된 시각(UTC), 아직 정제 안 됐으면 None
    )
    # 카테고리 분류 — category 값 자체는 위에 이미 있다(재분류 시 그 필드를 직접 덮어씀). 아래 둘은
    # "언제, 얼마나 확신을 갖고" 분류했는지의 감사 기록 — category처럼 원문 한 문장을 인용하는 값이
    # 아니라 문서 전체를 읽는 분류 판단이라 evidence는 두지 않는다(status와 동일한 논리,
    # src/core/services/refinement/structured_extraction.py의 _evidence_completeness_cap() 참고).
    category_confidence: float | None = None
    category_classified_at: datetime | None = None
    # 자격조건 구조화 — eligibility_rule 자체가 없으면(None) 아직 구조화되지 않았거나, 자동 판정 가능한
    # 조건이 전혀 없어서 manual_checks만 있는 상태다(둘을 구분하려면 이 필드가 None인지 vs
    # groups==[]인지를 본다). category와 동일한 이유로 confidence/classified_at을 감사 기록으로 둔다.
    eligibility_rule: EligibilityRule | None = None
    eligibility_confidence: float | None = None
    eligibility_classified_at: datetime | None = None
    # 교차 출처 병합 — 위 클래스 docstring "merged_into/merge_confidence/merged_at" 절 참고.
    # merged_into가 설정된 문서는 다른 문서(그 opportunity_id)에 흡수된 "복제본" 취급이다.
    merged_into: str | None = None
    merge_confidence: float | None = None
    merged_at: datetime | None = None
    # 재정제 게이팅/버전 — 위 클래스 docstring "refined_from_content_hash/refinement_version" 절 참고.
    refined_from_content_hash: str | None = None
    # 이 문서를 마지막으로 정제했을 때의 처리 파이프라인 버전(`CURRENT_PROCESSING_VERSION`).
    # `processing_version`과 다른 필드다 — 그쪽은 수집(upsert)마다 현재 값으로 덮어써지므로
    # "언제 정제했는가"를 담지 못한다. 이 필드가 `None`이면 이 필드가 생기기 전에 정제된
    # 문서이거나 아직 정제되지 않은 문서다. 스킵 판정이 이 값을 보므로, 정제 로직을 바꾼 사람이
    # `CURRENT_PROCESSING_VERSION`을 올리면 기존 문서가 자동으로 다시 정제된다
    # (`src/core/services/refinement/versioning.py`의 `should_skip_refinement()`).
    refined_by_pipeline_version: int | None = None
    refinement_version: int = 1
    # 품질 게이트 — 위 클래스 docstring "publish_status/quality_issues" 절 참고.
    publish_status: str = "PUBLISHED"
    quality_issues: list[str] = field(default_factory=list)
    # 스키마/처리 파이프라인 버전 — 위 클래스 docstring "schema_version/processing_version" 절 참고.
    # 기본값은 같은 폴더 `schema_versions.py`의 상수를 그대로 쓴다(리터럴을 복제하면 상수를 올릴
    # 때 조용히 어긋난다). tests/unit/test_common_activity_dto.py가 둘의 일치를 고정한다.
    schema_version: int = CURRENT_SCHEMA_VERSION
    processing_version: int = CURRENT_PROCESSING_VERSION
    # 임베딩 — 위 클래스 docstring "embedding" 절 참고. 현재는 값을 채우지 않는 예약
    # 필드(항상 None) — 임베딩 생성은 건당 비용이 들어 도입 여부를 별도로 판단해야 한다.
    embedding: list[float] | None = None
    # 수집 시점에 확인한 홈페이지 지원 URL. AI application과 독립이며 옛 문서는 None이다.
    application_url: str | None = None
    collected_content: CollectedContent | None = None
