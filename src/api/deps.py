"""
FastAPI 의존성 주입(Dependency Injection) 조립 지점.

역할/범위: 라우터가 `Depends(get_activity_service)`처럼 이 파일의 함수만 참조하도록 해서, DB 연결 방식이나
레포지토리 구현이 바뀌어도 라우터 코드는 건드리지 않는다. 계층 조립 순서: db(`src/infra/db.py`) → repository →
service → router. 새 도메인(예: job, policy)이 생기면 이 파일에 동일한 패턴으로 provider 함수를 추가한다.
"""

# 아래 TYPE_CHECKING 블록은 운영 대시보드 / KPI 지표 provider(파일 맨 끝)의
# 타입 힌트 전용 — 런타임 import는 각 함수 안에서 지연 수행한다(위 provider들의 상단 import
# 블록을 건드리지 않기 위함, 이 파일 맨 끝 주석 참고).
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fastapi import Depends, Request
from pymongo.database import Database
from pymongo.errors import PyMongoError

from src.api.services.activity_service import ActivityService
from src.api.services.collection_failure_service import CollectionFailureService
from src.api.services.crawl_job_service import CrawlJobService
from src.api.services.raw_service import RawService
from src.api.services.source_config_service import SourceConfigService
from src.core.ports.decision import DecisionPort
from src.core.ports.product_analytics import ProductAnalyticsPort
from src.core.types.opportunity.enums import SEARCH_FILTER_CATEGORIES
from src.infra.activity_cache import ActivityCache, redis_client
from src.infra.crawl_runner import MongoCrawlRunner
from src.infra.db import get_db
from src.infra.repositories.activity_repository import ActivityRepository
from src.infra.repositories.collection_failure_repository import CollectionFailureRepository
from src.infra.repositories.crawl_job_repository import CrawlJobRepository
from src.infra.repositories.raw_repository import RawRepository
from src.infra.repositories.search_query_log_repository import SearchQueryLogRepository
from src.infra.repositories.source_config_repository import SourceConfigRepository
from src.shared.config.variants import (
    NONE_IMPLEMENTATION,
    STAGE_NAMES,
    SearchVariant,
    VariantDeclarationError,
    load_catalog,
    variant_fingerprint,
)
from src.shared.errors.ai_search import SearchVariantSetupError
from src.shared.generated.raw_source_enum import RawSource

if TYPE_CHECKING:
    from src.api.services.dashboard_service import DashboardService
    from src.api.services.interest_similarity import InterestSimilarityService
    from src.api.services.metrics_service import MetricsService
    from src.api.services.workbench_grid_service import WorkbenchGridService
    from src.api.services.workbench_service import WorkbenchService
    from src.core.ports.authorization_code import AuthorizationCodeExchangePort
    from src.core.ports.golden_labeler import GoldenLabelerPort
    from src.core.ports.orchestrator import OrchestratorPort
    from src.infra.repositories.dashboard_repository import DashboardRepository
    from src.infra.repositories.metrics_repository import MetricsRepository
    from src.infra.search_catalog import OpenPostingCatalog


def get_activity_repository(db: Database = Depends(get_db)) -> ActivityRepository:
    return ActivityRepository(db)


def get_activity_service(
    repository: ActivityRepository = Depends(get_activity_repository),
    db: Database = Depends(get_db),
) -> ActivityService:
    from src.shared.config import get_settings

    url = get_settings().activity_redis_url
    return ActivityService(repository, ActivityCache(db, redis_client(url)) if url else None)


def get_raw_repository(source: RawSource, db: Database = Depends(get_db)) -> RawRepository:
    """`source` 파라미터도 라우터와 동일하게 `RawSource` Enum으로 받는다 — 의존성 함수가 라우터
    함수보다 먼저 호출되므로, 여기서 str로 받으면 잘못된 소스명이 Enum 검증(422)보다 먼저 이
    함수를 통과해 `raw_<오타>` 컬렉션이 실제로 생성돼버린다(RawRepository 인스턴스화 시
    _ensure_indexes()가 컬렉션을 만듦)."""
    return RawRepository(db, source.value)


def get_raw_service(repository: RawRepository = Depends(get_raw_repository)) -> RawService:
    return RawService(repository)


def get_crawl_job_repository(db: Database = Depends(get_db)) -> CrawlJobRepository:
    return CrawlJobRepository(db)


def get_crawl_job_service(
    db: Database = Depends(get_db),
    repository: CrawlJobRepository = Depends(get_crawl_job_repository),
) -> CrawlJobService:
    return CrawlJobService(MongoCrawlRunner(db), repository)


def get_collection_failure_service(db: Database = Depends(get_db)) -> CollectionFailureService:
    return CollectionFailureService(CollectionFailureRepository(db))


def get_source_config_repository(db: Database = Depends(get_db)) -> SourceConfigRepository:
    return SourceConfigRepository(db)


def get_source_config_service(
    repository: SourceConfigRepository = Depends(get_source_config_repository),
) -> SourceConfigService:
    return SourceConfigService(repository)


# 아래 provider들은 이 파일 맨 끝에 추가한다(운영 대시보드 / KPI 지표 API) —
# 다른 provider들과 달리 import를 파일 상단에 합치지 않고 함수 안에 두는 이유: 이 파일은 여러
# 에이전트가 동시에 provider를 추가하는 지점이라, 상단 import 블록을 건드리면 충돌 가능성이 커진다.
def get_dashboard_repository(db: Database = Depends(get_db)) -> "DashboardRepository":
    from src.infra.repositories.dashboard_repository import DashboardRepository

    return DashboardRepository(db)


def get_dashboard_service(
    repository: "DashboardRepository" = Depends(get_dashboard_repository),
) -> "DashboardService":
    from src.api.services.dashboard_service import DashboardService

    return DashboardService(repository)


def get_metrics_repository(db: Database = Depends(get_db)) -> "MetricsRepository":
    from src.infra.repositories.metrics_repository import MetricsRepository

    return MetricsRepository(db)


def get_metrics_service(
    repository: "MetricsRepository" = Depends(get_metrics_repository),
) -> "MetricsService":
    from src.api.services.metrics_service import MetricsService

    return MetricsService(repository)


def get_ai_admission():
    """로컬 단일 worker 제한 인스턴스는 설정별로 재사용한다."""
    from src.shared.config import get_settings

    s = get_settings()
    return _ai_admission(s.ai_search_per_minute, s.ai_search_per_day, s.ai_search_concurrency)


from functools import lru_cache  # noqa: E402

from src.api.services.ai_search_service import (  # noqa: E402
    AISearchService,
    SearchAdmission,
    SearchDecisionCache,
)


@lru_cache
def _ai_admission(per_minute: int, per_day: int, concurrency: int) -> SearchAdmission:
    return SearchAdmission(per_minute, per_day, concurrency)


#: 단계마다 **어떤 구현 이름이 무엇을 만드는가**.
#:
#: 처음에는 "쓸 수 있는 이름"의 목록이었고, 조립은 그 이름을 보지 않고 `none`인지만 봤다. 그래서
#: 이름을 `vertex`로 바꾸고 목록에 등록해도 **여전히 같은 구현이 돌면서 모든 관문이 통과했다** —
#: 선언이 말하는 것과 실제로 도는 것이 갈리고, 평가는 "두 변형 차이 없음"을 말한다. 정상으로
#: 보이면서 틀린 결론을 내놓는 상태다.
#:
#: 그래서 **목록이 아니라 만드는 함수의 표**로 둔다. 이름이 곧 분기이므로 "등록은 했는데 조립에
#: 끼우지 않음"이 구조적으로 불가능해진다. 새 구현을 더할 때 한 줄을 더하고, 그 줄이 그대로
#: 조립에 쓰인다.
#:
#: 표의 키가 선언이 아는 단계와 어긋나면 그 단계는 **아무 검사도 받지 않는 단계**가 된다 —
#: 그 어긋남은 `tests/unit/test_search_variants.py`가 막는다.
_STAGE_FACTORIES: dict[str, dict[str, Callable[["_SearchParts"], object]]] = {
    "query_interpreter": {
        "google": lambda parts: parts.google,
        # 필터를 분류로 고르고 질의 문장은 **사용자 문장 그대로** — 생성 모델 호출이 사라진다.
        "decision_raw": lambda parts: parts.decision_interpreter(),
        # 필터는 분류, 문장·낱말은 생성 모델. 비용 이득은 없고 정확도 위험이 가장 작다.
        "decision_llm": lambda parts: parts.decision_with_generated_query(),
    },
    "keyword_retriever": {
        "activity": lambda parts: parts.keyword,
        # 같은 저장소를 쓰지만 **낱말을 맞추는 방식**이 다르다. 전문 색인이 조사가 붙은
        # 한국어를 놓치는 것을 재 보려면 고를 수 있어야 한다. 공개 조회 경로는 기본값을
        # 그대로 쓰므로 이 선택은 AI 검색에만 적용된다.
        "activity_substring": lambda parts: parts.keyword_substring(),
        # 모집 중인 공고의 목차에서 조건을 먼저 적용하고 고른다. 벡터 검색의 범위도 함께 좁힌다.
        "catalog": lambda parts: parts.keyword_catalog(),
    },
    "embedding": {"google": lambda parts: parts.google},
    "vector_retriever": {"search_index": lambda parts: parts.vector()},
    "relevance": {
        "grounded": lambda parts: parts.relevance(),
        # 분류 모델이 **구절을 고른다** — 원문 대조는 그대로 유지된다.
        "decision_fragment": lambda parts: parts.decision_fragment(),
        # 적합/부적합만 받는다. 가장 싸고 **원문 대조가 없다**(그 대가는 선언 설명이 밝힌다).
        "decision_binary": lambda parts: parts.decision_binary(),
        # 분류로 걸러낸 뒤 통과분만 기존 판정기에 넘긴다. 계약은 그대로, 호출은 둘.
        "decision_then_grounded": lambda parts: parts.decision_then_grounded(),
    },
    "reranker": {
        "google": lambda parts: parts.reranker(),
        # 분류 모델이 후보마다 매긴 확률로 줄 세운다. 후보 전부를 본다.
        "decision_ranked": lambda parts: parts.decision_reranker(),
    },
    "generator": {"google": lambda parts: parts.google},
}

#: 끌 수 없는 단계 — 이것이 없으면 검색이 성립하지 않는다.
#:
#: 선언에서 `none`으로 적으면 거절한다. 받아들이면 요청을 받은 뒤에야 터지고, 그 실패는 설정
#: 오류가 아니라 서버 결함처럼 보인다.
_REQUIRED_STAGES: frozenset[str] = frozenset(
    {"query_interpreter", "keyword_retriever", "generator"}
)

#: 단계를 **끄기만** 할 수 있는 기능 스위치 — 설정 이름과 그것이 덮는 단계.
#:
#: 방향이 한쪽이다. 선언이 구현을 적어 두었어도 스위치가 꺼져 있으면 꺼진 채로 돈다. 그래야
#: "어느 쪽이 이겼는가"를 추측할 필요가 없고, 배포 환경변수로 기능을 끄는 수단이 남는다.
_STAGE_SWITCHES: dict[str, str] = {
    "vector_retriever": "ai_vector_enabled",
    "reranker": "ai_rerank_enabled",
}


#: 분류 모델에게 보여 줄 공고 유형 선택지. **정책이 받아들이는 값과 같은 집합**이어야 한다 —
#: 갈리면 고를 수 없는데 받아들여지는 값이 생기고, 그 값으로 거르려는 질문은 필터가 조용히
#: 사라진 채 돈다. 단일 출처는 도메인 선언이다.
_CATEGORY_OPTIONS: tuple[str, ...] = tuple(sorted(SEARCH_FILTER_CATEGORIES))


def _decision(settings) -> "DecisionPort":
    """결정 모델 어댑터. 꺼져 있거나 키가 없으면 **조립 시점에 거절한다.**

    기능 스위치로 두지 않는 이유: 기존 스위치는 단계를 끄는 일만 한다. 그런데 이 모델을 쓰는
    조합에서 그 단계를 끄면 **질문 해석이 비거나 관련성 판정이 사라진 다른 조합**이 돌고, 평가는
    그것을 모른다 — 이 저장소가 가장 경계하는 "정상으로 보이면서 틀린 결론"이다. 그래서 스위치가
    꺼져 있으면 폴백하지 않고 설정 오류로 거절한다.
    """
    from src.infra.ai_decision import DecisionModel

    if not settings.decision_enabled:
        raise SearchVariantSetupError(
            "이 조합은 분류 모델을 쓰는데 DECISION_ENABLED가 꺼져 있습니다."
        )
    if not settings.decision_api_key:
        raise SearchVariantSetupError("분류 모델 키(DECISION_API_KEY)가 없습니다.")
    if not settings.decision_base_url:
        # 기본값이 있으므로 여기 걸리는 것은 **누가 빈 값으로 덮었다**는 뜻이다. 그대로 두면
        # 주소 없는 호출이 되어 "검색이 조금 이상하다"로만 드러난다.
        raise SearchVariantSetupError("분류 모델 주소(DECISION_BASE_URL)가 비어 있습니다.")
    return DecisionModel(
        settings.decision_api_key,
        settings.decision_model,
        settings.ai_provider_timeout_seconds,
        base_url=settings.decision_base_url,
    )


def verify_search_assembly() -> str:
    """선언이 **조립할 수 있는지** 기동 시점에 확인하고, 그 조합의 지문을 돌려준다.

    ## 왜 기동 시점인가

    조립은 요청마다 일어난다. 그래서 선언의 오타나 꺼진 스위치는 **서버가 뜬 뒤 요청에서만**
    드러났다 — 그동안 health는 통과하므로 배포의 자동 복구가 발동하지 않고, 사람이 검색을
    해 보기 전까지 아무도 모른다. 기동 시 한 번 확인해 거절하면 그 배포는 뜨지 못하고,
    health 기반 복구가 **옛 이미지로 되돌린다.**

    ## 무엇을 확인하는가

    데이터베이스나 공급자를 **부르지 않는다.** 기동이 외부 의존에 묶이면, 데이터베이스가 늦게
    뜨는 환경에서 멀쩡한 배포가 실패한다(이 저장소는 그래서 인덱스 생성 실패를 경고로 넘긴다).
    여기서 보는 것은 **선언과 설정만**이다:

    * 단계마다 적힌 구현 이름을 조립이 아는가(`_reject_unusable`).
    * 끌 수 없는 단계를 끄지 않았는가, 임베딩과 벡터 검색이 짝인가.
    * 청킹 전략 이름이 등록표에 있는가.
    * 그 조합이 분류 모델을 쓰는데 스위치·키가 있는가 — **검색이 켜져 있을 때만** 본다.
      꺼진 환경(로컬·CI)에서 키를 요구하면 그 환경이 뜨지 못한다.

    돌려주는 지문은 "무엇이 도는가"를 로그와 배포 검증이 대조할 수 있게 하는 값이다.
    """
    from src.shared.config import get_settings

    settings = get_settings()
    variant = _active_variant(settings.search_variant)
    if settings.ai_search_enabled:
        for stage in sorted(STAGE_NAMES):
            if variant.implementation(stage).startswith("decision_"):
                _decision(settings)
                break
    # **선언이 아니라 지금 도는 것**을 가리킨다 — 기능 스위치가 끈 단계를 함께 넘긴다.
    return variant_fingerprint(variant, _vetoed_stages(variant, settings))


def _active_variant(requested: str) -> SearchVariant:
    """지금 쓸 변형. 설정에 이름이 있으면 그것, 없으면 선언의 기본값.

    선언을 읽을 수 없거나 조립할 수 없으면 **설정 오류로 바꿔 올린다**. 평범한 예외로 두면
    원인을 말하지 않는 500이 되고, 그러면 고치는 사람이 무엇을 고쳐야 하는지 알 수 없다.
    """
    try:
        catalog = load_catalog()
        variant = catalog.get(requested.strip() or catalog.default)
        _reject_unusable(variant)
    except VariantDeclarationError as exc:
        raise SearchVariantSetupError(f"검색 변형 선언을 쓸 수 없습니다: {exc}") from exc
    return variant


def _reject_unusable(variant: SearchVariant) -> None:
    """선언이 조립할 수 없는 것을 말하고 있으면 그 자리에서 거절한다."""
    for stage, factories in _STAGE_FACTORIES.items():
        name = variant.implementation(stage)
        if name != NONE_IMPLEMENTATION and name not in factories:
            raise VariantDeclarationError(
                f"변형 '{variant.name}'의 단계 '{stage}'에 모르는 구현 '{name}'이 적혀 있다 — "
                f"쓸 수 있는 것: {', '.join(sorted(factories))}"
            )
    for stage in sorted(_REQUIRED_STAGES):
        if not variant.uses(stage):
            raise VariantDeclarationError(
                f"변형 '{variant.name}'은 단계 '{stage}'를 끌 수 없다 — 검색이 성립하지 않는다"
            )
    # 임베딩과 벡터 검색은 **짝으로만 의미가 있다.** 한쪽만 적힌 선언은 조용히 한쪽이 꺼진 채로
    # 조립되고, 그러면 서로 다른 선언이 **같은 조합으로 조립된다** — 평가가 "차이 없음"을 말하는
    # 경로가 하나 더 생긴다. 모순은 읽는 시점에 거절한다.
    if variant.index is not None:
        # **이름이 곧 분기여야 한다.** 요청 경로는 청킹을 만들지 않고 이름만 저장소에 흘려
        # 보내므로, 오타가 조립을 통과해 세대 대조 불일치(= 벡터 검색이 조용히 꺼진 채
        # 키워드로만 도는 상태)로만 드러났다. 등록표에 없는 이름은 여기서 거절한다.
        from src.core.services.chunking import build_chunker

        try:
            build_chunker(variant.index.chunker)
        except ValueError as error:
            raise VariantDeclarationError(f"변형 '{variant.name}'의 {error}") from error
    if variant.uses("embedding") != variant.uses("vector_retriever"):
        raise VariantDeclarationError(
            f"변형 '{variant.name}'의 임베딩과 벡터 검색이 짝이 맞지 않는다 — "
            f"둘은 함께 쓰거나 함께 '{NONE_IMPLEMENTATION}'으로 적을 것"
        )


@dataclass
class _SearchParts:
    """단계가 가져다 쓰는 조각들. 만드는 비용이 있는 것은 **불릴 때** 만든다."""

    google: object
    keyword: object
    _keyword_substring: Callable[[], object]
    _keyword_catalog: Callable[[], object]
    _vector: Callable[[], object]
    _reranker: Callable[[], object]
    _relevance: Callable[[], object]
    _decision_interpreter: Callable[[], object]
    _decision_with_generated_query: Callable[[], object]
    _decision_fragment: Callable[[], object]
    _decision_binary: Callable[[], object]
    _decision_then_grounded: Callable[[], object]
    _decision_reranker: Callable[[], object]

    def keyword_substring(self) -> object:
        return self._keyword_substring()

    def keyword_catalog(self) -> object:
        return self._keyword_catalog()

    def vector(self) -> object:
        return self._vector()

    def reranker(self) -> object:
        return self._reranker()

    def relevance(self) -> object:
        return self._relevance()

    def decision_interpreter(self) -> object:
        return self._decision_interpreter()

    def decision_with_generated_query(self) -> object:
        return self._decision_with_generated_query()

    def decision_fragment(self) -> object:
        return self._decision_fragment()

    def decision_binary(self) -> object:
        return self._decision_binary()

    def decision_then_grounded(self) -> object:
        return self._decision_then_grounded()

    def decision_reranker(self) -> object:
        return self._decision_reranker()


def _vetoed_stages(variant: SearchVariant, settings: object) -> tuple[str, ...]:
    """기능 스위치가 **끄고 있는** 단계들.

    조립과 지문이 같은 답을 봐야 한다. 두 곳에서 따로 판정하면 "지문은 재정렬이 돈다고 하는데
    실제로는 꺼져 있다"가 다시 생긴다.

    분류 모델을 쓰는 구현은 여기서 끄지 않는다. 그 스위치는 `DECISION_ENABLED`이고, 꺼져 있으면
    단계를 비우는 대신 조립을 거절한다(`_decision`).
    """
    return tuple(
        stage
        for stage, switch in _STAGE_SWITCHES.items()
        if not getattr(settings, switch)
        and not variant.implementation(stage).startswith("decision_")
    )


def _build_stages(variant: SearchVariant, settings: object, parts: "_SearchParts") -> dict:
    """선언이 고른 구현을 단계마다 만든다 — 스위치는 끄는 것만 한다."""
    off = set(_vetoed_stages(variant, settings))
    built: dict[str, object | None] = {}
    for stage, factories in _STAGE_FACTORIES.items():
        vetoed = stage in off
        if not variant.uses(stage) or vetoed:
            built[stage] = None
            continue
        built[stage] = factories[variant.implementation(stage)](parts)
    return built


def _optional_search_query_log(db: Database) -> SearchQueryLogRepository | None:
    """기록 저장소의 초기화 실패도 검색에서 격리한다. 다음 요청에서 다시 시도한다."""
    try:
        return SearchQueryLogRepository(db)
    except PyMongoError as exc:
        # 원문 예외에는 연결 정보가 포함될 수 있어 종류만 남긴다.
        logging.getLogger(__name__).warning(
            "검색 질문 기록 초기화 실패: %s; 이번 요청의 기록을 생략합니다",
            type(exc).__name__,
        )
        return None


@lru_cache
def get_search_trace_repository():
    """진단 기록을 담는 자리. 꺼져 있거나 연결이 안 되면 `None`이고, 검색은 그대로 돈다.

    스위치(`AI_TRACE_ENABLED`)가 필요한 이유: 이 기록은 요청마다 단계 수만큼 문서를 쓴다.
    보존 기간이 있어도 저장 비용과 쓰기 부하가 늘고, 그 기계가 좁아졌을 때 **검색을 살리려면
    기록을 먼저 끄는** 선택지가 있어야 한다. 끄는 것만 한다 — 켜는 쪽이 기본이다.
    """
    from src.infra.db import get_trace_db
    from src.infra.repositories.search_trace_repository import SearchTraceRepository
    from src.shared.config import get_settings

    if not get_settings().ai_trace_enabled:
        return None
    try:
        return SearchTraceRepository(
            get_trace_db(), get_settings().collection_record_retention_days
        )
    except Exception as exc:  # noqa: BLE001 - 기록 연결 설정 오류도 검색에서 격리한다
        logging.getLogger(__name__).warning("검색 실행 기록 초기화 실패: %s", type(exc).__name__)
        return None


def build_product_analytics() -> ProductAnalyticsPort | None:
    """제품 이벤트를 보내는 수단. 키가 비면 `None`이다.

    기동 수명이 한 번 만들어 앱 상태에 둔다(`src/api/main.py`). 요청마다 만들면 보내는 스레드가
    요청 수만큼 생긴다.
    """
    from src.infra.product_analytics_posthog import build_posthog_analytics
    from src.shared.config import get_settings

    return build_posthog_analytics(get_settings())


def get_product_analytics(request: Request) -> ProductAnalyticsPort | None:
    """기동 때 만들어 둔 수단을 꺼낸다. 로그인한 요청이면 그 사람의 이벤트로 남는다."""
    from src.api.services.request_analytics import analytics_of

    return analytics_of(request)


_search_decisions = SearchDecisionCache()

#: 데이터베이스마다 하나인 목차. 요청마다 만들면 모집 중인 공고를 요청마다 전부 읽는다.
_search_catalogs: dict[tuple[int, str], "OpenPostingCatalog"] = {}


def get_search_catalog(db: Database) -> "OpenPostingCatalog":
    """이 프로세스가 함께 쓰는 모집 중 공고의 목차."""
    from src.core.services.activity_period import today_kst
    from src.infra.search_catalog import OpenPostingCatalog

    return _search_catalogs.setdefault(
        (id(db.client), db.name),
        OpenPostingCatalog(lambda: ActivityRepository(db).open_postings(today_kst())),
    )


def warm_search_catalog(db: Database) -> None:
    """목차를 미리 만든다. 실패해도 첫 검색이 다시 시도하므로 기동을 막지 않는다."""
    from src.shared.config import get_settings

    if (
        _active_variant(get_settings().search_variant).implementation("keyword_retriever")
        != "catalog"
    ):
        return
    try:
        get_search_catalog(db).refresh()
    except Exception as error:  # noqa: BLE001 - 저장소가 늦게 떠도 서버는 뜬다
        logging.getLogger(__name__).warning("검색 목차 준비 실패: %s", type(error).__name__)


def get_ai_search_service(
    db: Database = Depends(get_db),
    analytics: ProductAnalyticsPort | None = Depends(get_product_analytics),
) -> AISearchService:
    """요청 경로가 쓰는 조합으로 검색을 조립한다 — 이름은 설정이 고른다."""
    from src.shared.config import get_settings

    return build_ai_search_service(
        db, get_settings().search_variant, analytics=analytics, decision_cache=_search_decisions
    )


def build_ai_search_service(
    db: Database,
    variant_name: str,
    *,
    stage_recorder: object | None = None,
    call_recorder: object | None = None,
    trace_source: str = "operational",
    decision_cache: SearchDecisionCache | None = None,
    analytics: ProductAnalyticsPort | None = None,
) -> AISearchService:
    """**이름으로** 조합을 조립한다.

    요청 경로와 평가가 같은 자리를 쓴다. 평가가 따로 조립하면 "평가에서 이긴 조합"과 "운영에서
    도는 조합"이 다른 코드로 만들어지고, 그러면 비교 결과가 운영에 대해 아무것도 말하지 않는다 —
    선언 파일을 하나로 둔 이유와 같은 이유다.

    이름을 **인자로** 받는 이유: 평가는 한 회차에서 조합 둘을 조립해야 한다. 설정에서만 읽으면
    그 둘을 동시에 만들 수 없고, 환경변수를 바꿔 가며 다시 읽는 방식은 "지금 무엇이 조립됐나"를
    추적할 수 없게 만든다.

    **선언이 구현을 고르고, 기능 스위치는 끄는 것만 한다.** 선언에 적힌 이름이 그대로 분기이므로
    "등록은 했는데 조립에 끼우지 않음"이 불가능하다 — 처음에는 이름을 보지 않고 켜고 끄기만
    봤고, 그래서 이름을 바꿔도 같은 구현이 돌면서 모든 관문이 통과했다.
    """
    import hashlib

    from src.core.services.search_interpretation_decision import (
        DecisionInterpreter,
        DecisionWithGeneratedQuery,
    )
    from src.core.services.search_policy import INTERPRETER
    from src.core.services.search_relevance import (
        CONDITION_INSTRUCTIONS,
        INSTRUCTIONS,
        GroundedRelevanceJudge,
        RequiredConditionJudge,
    )
    from src.core.services.search_relevance_decision import (
        BinaryDecisionJudge,
        FragmentDecisionJudge,
        TwoStageJudge,
    )
    from src.core.services.search_rerank_decision import DecisionReranker
    from src.infra.ai_google import GENERATOR, GoogleAI
    from src.infra.ai_ranking import GoogleReranker
    from src.infra.ai_retrieval import ActivityRetriever, CatalogRetriever
    from src.infra.raw_document_reader import MongoRawDocumentReader
    from src.infra.repositories.search_index_repository import SearchIndexRepository
    from src.shared.config import get_settings

    s = get_settings()
    variant = _active_variant(variant_name)
    # 임베딩 모델은 **선언이 소유한다.** 질의 벡터를 만든 모델과 저장된 벡터의 모델이 같아야
    # 하고, 그 검사는 저장소가 한다. 전에는 그 검사가 배포 환경변수를 비교했으므로 "환경이
    # 말하는 모델"과 "실제로 임베딩한 구현의 모델"이 갈릴 수 있었다.
    #
    # 벡터를 쓰지 않는 변형은 이 값을 **읽지 않는다.** 그래서 빈 값을 넘긴다 — 그럴듯한 기본값을
    # 넘기면, 혹시 읽는 경로가 생겼을 때 틀린 모델로 조용히 임베딩한다. 빈 값은 공급자에서
    # 바로 터진다.
    index = variant.index
    google = GoogleAI(
        s.google_ai_studio_api_key,
        s.ai_query_model,
        s.ai_generation_model,
        index.model if index else "",
        index.dimension if index else 0,
        s.ai_provider_timeout_seconds,
        base_url=s.google_generative_base_url,
    )
    parts = _SearchParts(
        google=google,
        keyword=ActivityRetriever(ActivityRepository(db), MongoRawDocumentReader(db)),
        # 같은 저장소·같은 어댑터이고 **낱말을 맞추는 방식만** 다르다. 선언이 고르지 않으면
        # 만들지 않는다 — 원문 읽기 어댑터를 둘 만드는 값이 공짜는 아니다.
        _keyword_substring=lambda: ActivityRetriever(
            ActivityRepository(db), MongoRawDocumentReader(db), keyword_match="substring"
        ),
        _keyword_catalog=lambda: CatalogRetriever(
            ActivityRetriever(ActivityRepository(db), MongoRawDocumentReader(db)),
            get_search_catalog(db),
        ),
        # 세대 이름은 배포가 소유한다(표본 원장과 운영 원장이 서로 다른 세대를 쓴다). 맞아야
        # 하는 것은 모델이고, 그것은 선언이 소유한다.
        _vector=lambda: SearchIndexRepository(
            s.ai_postgres_dsn,
            s.search_index_generation,
            variant.index_settings().model,
            variant.index_settings().dimension,
            # 청킹 전략도 **조회 쪽이 알아야 한다** — 배치가 다른 전략으로 만든 벡터를 그대로
            # 조회하면 질의 벡터와 같은 공간에 있지 않은 것을 견주게 된다. 저장소가 세대 행과
            # 대조해 거절한다.
            variant.index_settings().chunker,
        ),
        _reranker=lambda: GoogleReranker(
            s.google_cloud_project,
            s.rerank_model,
            s.ai_provider_timeout_seconds,
            base_url=s.google_ranking_base_url,
        ),
        _relevance=lambda: GroundedRelevanceJudge(google),
        # 고를 수 있는 공고 유형은 **도메인 선언이 소유한다** — 조립이 목록을 적으면 선언에
        # 유형이 늘어도 이 조합은 영원히 옛 목록으로 고른다.
        _decision_interpreter=lambda: DecisionInterpreter(_decision(s)),
        _decision_with_generated_query=lambda: DecisionWithGeneratedQuery(
            _decision(s), google, _CATEGORY_OPTIONS
        ),
        _decision_fragment=lambda: RequiredConditionJudge(
            FragmentDecisionJudge(_decision(s)), GroundedRelevanceJudge(google)
        ),
        _decision_binary=lambda: RequiredConditionJudge(
            BinaryDecisionJudge(_decision(s)), GroundedRelevanceJudge(google)
        ),
        # 두 겹이다 — 분류로 걸러내고, 통과분만 기존 판정기가 본다.
        _decision_then_grounded=lambda: RequiredConditionJudge(
            TwoStageJudge(BinaryDecisionJudge(_decision(s)), GroundedRelevanceJudge(google)),
            GroundedRelevanceJudge(google),
        ),
        _decision_reranker=lambda: DecisionReranker(_decision(s)),
    )
    stages = _build_stages(variant, s, parts)

    # 임베딩은 벡터 검색에만 쓰인다. 벡터가 없으면 함께 꺼지는데, **선언이 임베딩을 쓰겠다고
    # 적었는데 조용히 꺼지는** 조합이 생긴다. 그 모순은 선언을 읽는 시점에 거절해야 할 일이므로
    # 여기서는 그 결과만 적용하고, 거절은 `_reject_unusable`이 한다.
    embedding = stages["embedding"] if stages["vector_retriever"] else None
    return AISearchService(
        stages["query_interpreter"],
        stages["keyword_retriever"],
        stages["generator"],
        get_ai_admission(),
        enabled=s.ai_search_enabled,
        timeout=s.ai_search_timeout_seconds,
        embedding=embedding,
        vector=stages["vector_retriever"],
        reranker=stages["reranker"],
        relevance=stages["relevance"],
        # 실사용 질문을 남긴다. 평가 질문은 사람이 쓰지만, 그것이 실사용과 닮았는지는 기록이
        # 없으면 알 수 없다(docs/evaluation-platform.md 7절). 기록 실패는 검색을 깨뜨리지 않는다.
        query_log=_optional_search_query_log(db),
        # 단계별 관측(평가 수집기)은 **평가 회차만** 넘긴다. 그 수집기는 회차 동안 메모리에
        # 쌓여 증거 파일로 나가는 것이라, 요청 경로가 끼우면 프로세스 수명 동안 자란다.
        # 조립을 여기 하나로 두는 이유는 위와 같다 — 평가가 따로 조립하면 평가가 잰 파이프라인과
        # 운영이 도는 파이프라인이 갈린다.
        stage_recorder=stage_recorder,  # type: ignore[arg-type]
        # 공급자 호출 시간을 평가 회차로 내보내는 자리. 운영 호출은 넘기지 않으므로 None이고,
        # 그러면 그 기록은 일어나지 않는다 — 요청마다 메모리에 쌓이는 것을 막는다.
        call_recorder=call_recorder,  # type: ignore[arg-type]
        # 제품 이벤트. **요청 경로만** 넘긴다 — 평가가 같은 조립을 쓰므로 여기서 스스로 만들면
        # 평가 회차의 질문 수백 건이 사용자의 검색으로 세어진다.
        analytics=analytics,
        decision_cache=decision_cache,
        # 운영 진단 기록. 담는 자리를 Port 뒤에 두어 검색 경로가 저장 기술을 모르게 한다.
        trace_store=get_search_trace_repository(),
        trace_metadata={
            "variant": variant_name,
            "query_model": s.ai_query_model,
            "generation_model": s.ai_generation_model,
            "index_generation": s.search_index_generation,
            "policy_version": "natural-conditions-v1-trace-v1",
            "policy_hash": hashlib.sha256(
                (INTERPRETER + INSTRUCTIONS + CONDITION_INSTRUCTIONS + GENERATOR).encode()
            ).hexdigest(),
            # 이 요청이 **어디서 왔는가.** 평가가 같은 조립 자리를 쓰므로 구별하지 않으면
            # 조합 × 질문 수로 곱해진 기록이 사람의 검색과 섞이고, "실사용이 어땠나"를
            # 묻는 집계가 전부 틀린다. 부르는 쪽이 적는다 — 조립이 추측하면 평가가 운영으로
            # 기록된다.
            "source": trace_source,
        },
    )


# --- 계정·인증·인가 (docs/accounts-and-auth.md) ---
#
# 위의 provider들과 같은 이유로 import를 함수 안에 둔다(여러 에이전트가 동시에 이 파일에
# provider를 더하는 지점이라 상단 블록을 건드리면 충돌이 커진다).
#
# 시각과 식별자 생성을 여기서 주입하는 이유: 도메인 서비스가 그것을 직접 부르면 "같은 입력에 같은
# 결과"가 성립하지 않아 발급 내용을 테스트로 고정할 수 없다. 무엇을 쓸지는 조립의 결정이다.
def _now():
    from datetime import UTC, datetime

    return datetime.now(UTC)


def _new_id() -> str:
    from uuid import uuid4

    return uuid4().hex


def get_token_codec():
    """토큰 서명·검증 구현. 비밀값이 없으면 그 경로를 503으로 거부한다.

    기본 비밀값을 두지 않는 이유: 두면 그 값을 아는 누구나 우리 토큰을 만들 수 있고, 설정을
    빠뜨린 배포가 **성공한 것처럼** 돌아간다.
    """
    from src.infra.auth.jwt_codec import JwtCodec
    from src.shared.config import get_settings
    from src.shared.errors.account import AuthSetupMissingError

    secret = get_settings().jwt_secret.strip()
    if not secret:
        raise AuthSetupMissingError("JWT_SECRET 설정을 넣어주세요.")
    return JwtCodec(secret)


def get_session_store(db: Database = Depends(get_db)):
    """세션 저장 구현(문서 저장소 TTL)."""
    from src.infra.auth.session_store_mongo import MongoSessionStore

    return MongoSessionStore(db, clock=_now)


def get_account_repository(request: Request):
    """계정·프로필 저장 구현. 관계형 저장소 설정이 없으면 `None`을 돌려준다.

    예외를 던지지 않는 이유: 이 provider는 **보호가 꺼진 요청 경로에서도** 해석된다(FastAPI가
    하위 의존성을 먼저 만든다). 설정이 없다고 여기서 터지면 계정과 무관한 기존 엔드포인트까지
    500이 된다. `None`을 받은 쪽이 자기 사정에 맞게(503 또는 보호 거부) 판단한다.

    세션을 열어도 질의 전까지 접속하지 않으므로(SQLAlchemy의 지연 연결) 쓰지 않는 요청에
    접속 비용이 붙지 않는다.

    **쓰는 쪽은 반드시 `scope="function"`으로 받아야 한다.** 기본 scope의 yield 의존성은 정리가
    **응답을 보낸 뒤에** 돌고, 커밋을 소유하는 자리가 그 정리다 — 커밋이 실패해도 클라이언트는
    이미 200과 토큰을 받은 상태가 된다(로그인은 성공했는데 계정 행이 없는 상태). 실제로 그렇게
    동작하는 것을 확인했다.
    """
    from src.infra.postgres.account_repository import PostgresAccountRepository
    from src.infra.postgres.engine import is_configured, session_scope

    if not is_configured():
        yield None
        return
    with session_scope() as session:
        yield PostgresAccountRepository(
            session, prefetch_profile=request.url.path == "/accounts/me/home"
        )


def _accounts_or_unavailable(accounts):
    """계정 저장소가 없으면 무엇을 채워야 하는지 적어 거부한다."""
    from src.shared.errors.account import AuthSetupMissingError

    if accounts is None:
        raise AuthSetupMissingError("DATABASE_URL 설정을 넣어주세요.")
    return accounts


def get_login_service(
    # 쓰기 경로다 — 커밋 실패가 응답보다 먼저 드러나야 한다(위 docstring).
    accounts=Depends(get_account_repository, scope="function"),
    sessions=Depends(get_session_store),
    tokens=Depends(get_token_codec),
):
    """로그인·갱신·로그아웃 정책에 구현을 끼운다.

    제공자가 하나도 설정되지 않으면 거부한다 — 그대로 조립하면 도메인 서비스가 조립 시점에
    터지고, 그러면 "설정 누락"이 "구현 누락"으로 보인다.
    """
    from src.core.services.account.login import LoginService
    from src.shared.config import get_settings

    s = get_settings()
    providers = _identity_providers(
        s.google_oauth_client_id,
        s.google_oauth_jwks_url,
        s.apple_oauth_client_id,
        s.apple_oauth_jwks_url,
    )
    # 제공자가 없어도 조립한다 — 로그아웃·갱신은 제공자를 쓰지 않는다. 로그인 시점에 도메인이
    # 503으로 거부한다(src/core/services/account/login.py).
    return LoginService(
        providers=list(providers),
        accounts=_accounts_or_unavailable(accounts),
        sessions=sessions,
        tokens=tokens,
        now=_now,
        new_id=_new_id,
        operator_emails=s.operator_emails.split(","),
    )


@lru_cache
def _identity_providers(
    google_client_id: str, google_jwks_url: str, apple_client_id: str, apple_jwks_url: str
) -> tuple:
    """제공자 검증기를 설정별로 **재사용한다.**

    요청마다 새로 만들면 그 안의 공개 키 캐시가 매번 비어 있어 **로그인마다 제공자에게 키를 받고**,
    "모르는 키가 와도 바로 다시 받지 않는다"는 보호가 한 번도 작동하지 않는다 — 모르는 키를 담은
    요청을 반복해 보내면 그 수만큼 외부 호출이 나간다. 캐시는 인스턴스에 살기 때문에 인스턴스를
    오래 두는 것이 그 설계의 전제다.
    """
    from src.infra.auth.oidc_identity import OidcIdentityProvider
    from src.infra.auth.provider_configs import provider_configs

    configs = provider_configs(
        google_client_id=google_client_id,
        google_jwks_url=google_jwks_url,
        apple_client_id=apple_client_id,
        apple_jwks_url=apple_jwks_url,
    )
    return tuple(OidcIdentityProvider(config) for config in configs)


def get_profile_service(
    accounts=Depends(get_account_repository, scope="function"),
    analytics: ProductAnalyticsPort | None = Depends(get_product_analytics),
):
    """프로필 정책에 저장 구현을 끼운다."""
    from src.core.services.account.profile import ProfileService

    return ProfileService(
        accounts=_accounts_or_unavailable(accounts),
        now=_now,
        new_id=_new_id,
        analytics=analytics,
    )


def get_account_service(accounts=Depends(get_account_repository, scope="function")):
    """계정 조회 서비스. 저장소 설정이 없으면 그 경로를 503으로 거부한다."""
    from src.api.services.account_service import AccountService

    return AccountService(_accounts_or_unavailable(accounts))


def get_code_exchange() -> "AuthorizationCodeExchangePort":
    """브라우저를 상대하는 로그인(코드 흐름)이 쓰는 값들.

    조립하지 않고 설정을 그대로 옮긴다 — 특히 콜백 주소는 제공자 콘솔에 등록된 값과 **글자까지
    같아야** 하므로, 호스트·포트·프로토콜을 코드가 추측하면 배포 환경마다 틀리고 그때 증상은
    "등록되지 않은 주소"뿐이다.

    비어 있어도 조립한다 — 그 길만 꺼지고, 거절은 그 경로가 503으로 한다. 여기서 터뜨리면
    ID 토큰을 받는 길까지 함께 막힌다.
    """
    from src.infra.auth.oauth_code import (
        CodeExchangeConfig,
        GoogleAuthorizationCodeExchange,
    )
    from src.shared.config import get_settings

    s = get_settings()
    return GoogleAuthorizationCodeExchange(
        CodeExchangeConfig(
            client_id=s.google_oauth_client_id,
            client_secret=s.google_oauth_client_secret,
            redirect_uri=s.google_oauth_redirect_uri,
            authorize_url=s.google_oauth_authorize_url,
            token_url=s.google_oauth_token_url,
        )
    )


def get_workspace_service(db: Database = Depends(get_db)):
    """인증된 계정의 작업공간 저장소를 조립한다."""
    from src.core.services.account.workspace import WorkspaceService
    from src.infra.repositories.workspace_repository import WorkspaceRepository

    return WorkspaceService(WorkspaceRepository(db))


def get_withdrawal_service(
    accounts=Depends(get_account_repository, scope="function"),
    db: Database = Depends(get_db),
    sessions=Depends(get_session_store),
):
    """탈퇴의 관계형·문서 저장소와 세션 구현을 조립한다."""
    from src.core.services.account.withdrawal import WithdrawalService
    from src.infra.repositories.workspace_repository import WorkspaceRepository

    return WithdrawalService(_accounts_or_unavailable(accounts), WorkspaceRepository(db), sessions)


def get_variant_round_repository(db: Database = Depends(get_db)):
    """조합 시험 회차를 읽는 자리.

    작업대만 읽는다 — 운영 API는 이 기록을 쓰지 않는다. 쓰는 쪽(배치)은 자기 조립 지점에서
    같은 저장소를 끼운다.
    """
    from src.infra.repositories.variant_round_repository import VariantRoundRepository

    return VariantRoundRepository(db)


def get_metric_round_repository(db: Database = Depends(get_db)):
    """지표 회차를 읽는 자리.

    `get_variant_round_repository`와 같은 이유로 작업대만 읽는다. 쓰는 쪽은 판정 진입점이고
    자기 조립 지점에서 같은 저장소를 끼운다 — 그래서 둘이 서로를 모른다.
    """
    from src.infra.repositories.metric_round_repository import MetricRoundRepository

    return MetricRoundRepository(db)


def get_orchestrator() -> "OrchestratorPort | None":
    """회차를 깨우는 구현. **설정이 없으면 None이다.**

    예외를 올리지 않고 None을 돌려주는 이유: 목록을 보는 요청도 이 의존을 거치는데, 끼우지
    못한 상태에서 목록까지 500이 되면 화면이 "무엇을 깨울 수 있는가"조차 보여 주지 못한다.
    깨우려는 요청이 None을 만나면 그때 거절한다 — 그 거절은 사유가 분명하다.
    """
    from src.core.services.evaluation.runs import OrchestratorUnavailable
    from src.infra.airflow_orchestrator import AirflowOrchestrator
    from src.shared.config import get_settings

    settings = get_settings()
    try:
        return AirflowOrchestrator(
            settings.orchestrator_api_url,
            settings.orchestrator_api_user,
            settings.orchestrator_api_password,
        )
    except OrchestratorUnavailable:
        return None


def get_workbench_grid_service(db: Database = Depends(get_db)) -> "WorkbenchGridService":
    """골든셋 표의 조정자.

    기존 작업대 서비스와 가른 이유는 그 서비스 머리말에 있다 — 그쪽은 질문의 수명을 조정하고
    이쪽은 **이미 있는 것을 고친다.**

    엑셀 구현을 **여기서** 끼운다. 서비스가 직접 만들면 그 서비스가 파일 형식을 알게 되고,
    그것은 검사기가 막는 방향이다(`FILE_FORMAT_LIBRARIES`).
    """
    from src.api.services.workbench_grid_service import WorkbenchGridService
    from src.infra.repositories.golden_authoring_repository import QuestionRepository
    from src.infra.repositories.item_label_repository import ItemLabelRepository
    from src.infra.spreadsheet_openpyxl import OpenpyxlSpreadsheet

    return WorkbenchGridService(
        QuestionRepository(db),
        ItemLabelRepository(db),
        spreadsheet=OpenpyxlSpreadsheet(),
    )


def get_workbench_service(db: Database = Depends(get_db)) -> "WorkbenchService":
    """평가 작업대의 조정자.

    판정 저장소는 `/judge`와 **같은 컬렉션**을 쓴다 — 작업대로 옮기는 동안 두 화면이 같은 판정을
    보아야 하고, 그러지 않으면 이전 중에 매긴 것이 사라진 것처럼 보인다.
    """
    from src.api.services.workbench_service import WorkbenchService
    from src.infra.repositories.golden_authoring_repository import (
        CandidateRepository,
        QuestionRepository,
    )
    from src.infra.repositories.judgement_repository import JudgementRepository
    from src.infra.repositories.raw_sweep_repository import RawSweepRepository
    from src.shared.config.judgement_scales import active_scale

    return WorkbenchService(
        questions=QuestionRepository(db),
        candidates=CandidateRepository(db),
        judgements=JudgementRepository(db),
        sweep=RawSweepRepository(db),
        scale=active_scale(),
    )


def get_interest_similarity_service() -> "InterestSimilarityService":
    """색인 모델과 사전 벡터의 모델이 일치할 때만 비교 서비스를 조립한다."""
    import json
    from pathlib import Path

    from src.api.services.interest_similarity import InterestSimilarityService
    from src.infra.ai_google import GoogleAI
    from src.infra.repositories.interest_embedding_cache import InterestEmbeddingCache
    from src.infra.repositories.search_index_repository import SearchIndexRepository
    from src.shared.config import get_settings
    from src.shared.errors.ai_search import AISearchUnavailableError

    settings = get_settings()
    if not settings.ai_search_enabled or not settings.ai_postgres_dsn:
        raise AISearchUnavailableError("관심사 비교 서버가 준비되지 않았습니다.")
    artifact = json.loads(
        (Path(__file__).resolve().parents[2] / "pipelines/interest_embeddings.json").read_text(
            encoding="utf-8"
        )
    )
    index = SearchIndexRepository(
        settings.ai_postgres_dsn,
        settings.search_index_generation,
        artifact["model"],
        artifact["dimension"],
        # 조회하는 세대가 **활성 조합이 만든 세대**다. 모델·차원은 사전 벡터 파일이 말하고
        # (그 둘이 어긋나면 비교가 성립하지 않는다), 자른 방식은 선언이 말한다. 여기에 고정값을
        # 두면 전략을 바꾼 날 이 경로만 옛 세대를 가리키며 조용히 실패한다.
        _active_variant(settings.search_variant).index_settings().chunker,
    )
    embedding = GoogleAI(
        settings.google_ai_studio_api_key,
        settings.ai_query_model,
        settings.ai_generation_model,
        artifact["model"],
        artifact["dimension"],
        settings.ai_provider_timeout_seconds,
        base_url=settings.google_generative_base_url,
    )
    return InterestSimilarityService(
        index,
        artifact["vectors"],
        InterestEmbeddingCache(index, embedding),
    )


def build_golden_labeler() -> "GoldenLabelerPort":
    """골든셋 생성이 쓰는 뽑기 구현.

    왜 조립이 여기인가: 조립 지점은 `src/api/deps.py`와 각 배치 스크립트 둘뿐이고(AGENTS.md),
    이 구현은 **배치 둘 이상이 쓸 수 있는 것**이라 스크립트 안에 두면 복제된다.

    **벡터 설정을 넘기지 않는다.** 뽑기는 임베딩을 쓰지 않으므로 모델·차원에 빈 값을 넘긴다 —
    그럴듯한 기본값을 넘기면 혹시 그 경로가 쓰이게 될 때 틀린 모델로 조용히 임베딩한다.
    빈 값은 공급자에서 바로 터진다(같은 판단이 검색 조립에도 적혀 있다).
    """
    from src.infra.ai_google import GoogleAI
    from src.shared.config import get_settings

    settings = get_settings()
    if not settings.google_ai_studio_api_key:
        # 키 없이 조립해 두고 호출 시점에 터지게 하면, 질문 수만큼 실패가 쌓인 뒤에야 원인이
        # 보인다. 조립에서 거절하면 회차가 **한 번에** 그 이유를 말한다.
        raise SearchVariantSetupError(
            "골든셋 생성에는 공급자 키가 필요합니다 — GOOGLE_AI_STUDIO_API_KEY가 비어 있습니다"
        )
    return GoogleAI(
        settings.google_ai_studio_api_key,
        settings.ai_query_model,
        settings.ai_generation_model,
        "",
        0,
        settings.ai_provider_timeout_seconds,
        base_url=settings.google_generative_base_url,
    )
