"""
FastAPI 의존성 주입(Dependency Injection) 조립 지점.

역할/범위: 라우터가 `Depends(get_activity_service)`처럼 이 파일의 함수만 참조하도록 해서, DB 연결 방식이나
레포지토리 구현이 바뀌어도 라우터 코드는 건드리지 않는다. 계층 조립 순서: db(`src/infra/db.py`) → repository →
service → router. 새 도메인(예: job, policy)이 생기면 이 파일에 동일한 패턴으로 provider 함수를 추가한다.
"""

# 아래 TYPE_CHECKING 블록은 운영 대시보드 / KPI 지표 provider(파일 맨 끝)의
# 타입 힌트 전용 — 런타임 import는 각 함수 안에서 지연 수행한다(위 provider들의 상단 import
# 블록을 건드리지 않기 위함, 이 파일 맨 끝 주석 참고).
from typing import TYPE_CHECKING

from fastapi import Depends
from pymongo.database import Database

from src.api.services.activity_service import ActivityService
from src.api.services.crawl_job_service import CrawlJobService
from src.api.services.raw_service import RawService
from src.api.services.source_config_service import SourceConfigService
from src.infra.crawl_runner import MongoCrawlRunner
from src.infra.db import get_db
from src.infra.repositories.activity_repository import ActivityRepository
from src.infra.repositories.crawl_job_repository import CrawlJobRepository
from src.infra.repositories.raw_repository import RawRepository
from src.infra.repositories.source_config_repository import SourceConfigRepository
from src.shared.generated.raw_source_enum import RawSource

if TYPE_CHECKING:
    from src.api.services.dashboard_service import DashboardService
    from src.api.services.metrics_service import MetricsService
    from src.infra.repositories.dashboard_repository import DashboardRepository
    from src.infra.repositories.metrics_repository import MetricsRepository


def get_activity_repository(db: Database = Depends(get_db)) -> ActivityRepository:
    return ActivityRepository(db)


def get_activity_service(
    repository: ActivityRepository = Depends(get_activity_repository),
) -> ActivityService:
    return ActivityService(repository)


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

from src.api.services.ai_search_service import AISearchService, SearchAdmission  # noqa: E402


@lru_cache
def _ai_admission(per_minute: int, per_day: int, concurrency: int) -> SearchAdmission:
    return SearchAdmission(per_minute, per_day, concurrency)


def get_ai_search_service(db: Database = Depends(get_db)) -> AISearchService:
    from src.infra.ai_google import GoogleAI
    from src.infra.ai_ranking import GoogleReranker
    from src.infra.ai_retrieval import ActivityRetriever
    from src.infra.raw_document_reader import MongoRawDocumentReader
    from src.infra.repositories.search_index_repository import SearchIndexRepository
    from src.shared.config import get_settings

    s = get_settings()
    google = GoogleAI(
        s.google_ai_studio_api_key,
        s.ai_query_model,
        s.ai_generation_model,
        s.embedding_model,
        s.embedding_dimension,
        s.ai_provider_timeout_seconds,
        base_url=s.google_generative_base_url,
    )
    retriever = ActivityRetriever(ActivityRepository(db), MongoRawDocumentReader(db))
    vector = (
        SearchIndexRepository(
            s.ai_postgres_dsn, s.search_index_generation, s.embedding_model, s.embedding_dimension
        )
        if s.ai_vector_enabled
        else None
    )
    reranker = (
        GoogleReranker(
            s.google_cloud_project,
            s.rerank_model,
            s.ai_provider_timeout_seconds,
            base_url=s.google_ranking_base_url,
        )
        if s.ai_rerank_enabled
        else None
    )
    return AISearchService(
        google,
        retriever,
        google,
        get_ai_admission(),
        enabled=s.ai_search_enabled,
        timeout=s.ai_search_timeout_seconds,
        embedding=google if vector else None,
        vector=vector,
        reranker=reranker,
        relevance=google,
    )
