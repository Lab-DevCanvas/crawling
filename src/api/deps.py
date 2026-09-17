"""
FastAPI 의존성 주입(Dependency Injection) 조립 지점.

역할/범위: 라우터가 `Depends(get_activity_service)`처럼 이 파일의 함수만 참조하도록 해서, DB 연결 방식이나
레포지토리 구현이 바뀌어도 라우터 코드는 건드리지 않는다. 계층 조립 순서: db(core/db.py) → repository →
service → router. 새 도메인(예: job, policy)이 생기면 이 파일에 동일한 패턴으로 provider 함수를 추가한다.
"""

from fastapi import Depends
from pymongo.database import Database

from src.api.core.db import get_db
from src.api.services.activity_service import ActivityService
from src.api.services.crawl_job_service import CrawlJobService
from src.api.services.raw_service import RawService
from src.api.services.source_config_service import SourceConfigService
from src.common.repositories.activity_repository import ActivityRepository
from src.common.generated.raw_source_enum import RawSource
from src.common.repositories.crawl_job_repository import CrawlJobRepository
from src.common.repositories.raw_repository import RawRepository
from src.common.repositories.source_config_repository import SourceConfigRepository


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
    return CrawlJobService(db, repository)


def get_source_config_repository(db: Database = Depends(get_db)) -> SourceConfigRepository:
    return SourceConfigRepository(db)


def get_source_config_service(
    repository: SourceConfigRepository = Depends(get_source_config_repository),
) -> SourceConfigService:
    return SourceConfigService(repository)


from typing import TYPE_CHECKING  # noqa: E402 — 파일 상단 import 블록을 다른 에이전트와의 병합
# 충돌 없이 건드리지 않기 위해, metrics 전용 타입 힌트 import는 여기 별도로 둔다.

if TYPE_CHECKING:
    from src.api.services.metrics_service import MetricsService
    from src.common.repositories.metrics_repository import MetricsRepository


def get_metrics_repository(db: Database = Depends(get_db)) -> "MetricsRepository":
    from src.common.repositories.metrics_repository import MetricsRepository

    return MetricsRepository(db)


def get_metrics_service(repository: "MetricsRepository" = Depends(get_metrics_repository)) -> "MetricsService":
    from src.api.services.metrics_service import MetricsService

    return MetricsService(repository)
