"""
DashboardRepository — 운영 대시보드 API(`GET /dashboard/sources`)가 쓰는 집계 전용
리포지토리.

역할/범위: 이 클래스는 새 컬렉션을 소유하지 않는다 — `SourceConfigRepository`/`RawRepository`/
`ActivityRepository`(전부 `src/infra/repositories/`에 이미 있다)를 그대로 인스턴스화해 재사용하고,
그 리포지토리들이 아직 제공하지 않는 두 가지 집계(raw 최신 수집 시각, 해당 소스가 포함된 가장 최근
crawl job 상태)만 `crawl_jobs`/`raw_<source>` 컬렉션에 가벼운 직접 쿼리로 보충한다
(docs/layer-responsibilities.md의 repository 위치 원칙 그대로 — API 서버 밖(scripts/)에서도
재사용 가능해야 하므로 `fastapi`를 import하지 않는다).

`fields=None`이나 새 컬렉션을 만들지 않으므로 `_ensure_indexes()`도 없다 — 대상 컬렉션들의 인덱스는
각자의 리포지토리가 이미 보장한다.
"""

from datetime import datetime

from pymongo.database import Database

from src.infra.repositories.activity_repository import ActivityRepository
from src.infra.repositories.raw_repository import RawRepository
from src.infra.repositories.source_config_repository import SourceConfigRepository


class DashboardRepository:
    def __init__(self, db: Database):
        self._db = db
        self._source_config_repository = SourceConfigRepository(db)
        self._crawl_jobs_collection = db["crawl_jobs"]

    def _raw_count_and_last_collected_at(self, source: str) -> tuple[int, datetime | None]:
        """`raw_<source>` 컬렉션 문서 수와 `last_seen_at` 최댓값. RawRepository는 이미 최신순
        정렬을 제공하므로(`find_many()`가 `last_seen_at` 내림차순), 별도 집계 쿼리를 새로 짜는
        대신 1건만 조회해 그 값을 재사용한다."""
        raw_repository = RawRepository(self._db, source)
        docs, total = raw_repository.find_many(skip=0, limit=1)
        last_collected_at = docs[0].get("last_seen_at") if docs else None
        return total, last_collected_at

    def _common_count(self, source: str) -> int:
        """`common_activities`에서 이 소스의 문서 수(병합되어 숨겨진 복제본 포함 — "이 소스가
        실제로 얼마나 정제 파이프라인까지 도달했는지"를 보는 운영 지표라 `include_merged=True`로
        전체를 센다)."""
        activity_repository = ActivityRepository(self._db)
        _, total = activity_repository.find_many(
            source=source, include_merged=True, skip=0, limit=1
        )
        return total

    def _last_crawl_job_status(self, source: str) -> str | None:
        """이 소스가 포함된 가장 최근 crawl job의 상태. `crawl_jobs.source`는 소스명 하나 또는
        "all"(전체 소스 실행)이다 — CrawlJobRepository에는 이 조회를 위한 메서드가 아직 없어
        (find_active_by_source()는 진행 중인 것만 본다) 여기서 직접 가볍게 쿼리한다."""
        doc = self._crawl_jobs_collection.find_one(
            {"source": {"$in": [source, "all"]}}, sort=[("created_at", -1)]
        )
        return doc.get("status") if doc else None

    def source_summary(self, source: str) -> dict:
        """소스 하나의 운영 상태 요약 하나를 계산한다."""
        config = self._source_config_repository.find_by_id(source)
        enabled = self._source_config_repository.is_enabled(source)
        policy_status = config.get("policy_status") if config else None
        raw_count, last_collected_at = self._raw_count_and_last_collected_at(source)
        common_count = self._common_count(source)
        last_crawl_job_status = self._last_crawl_job_status(source)
        return {
            "source": source,
            "enabled": enabled,
            "policy_status": policy_status,
            "raw_count": raw_count,
            "common_count": common_count,
            "last_collected_at": last_collected_at,
            "last_crawl_job_status": last_crawl_job_status,
        }

    def all_summaries(self, sources: list[str]) -> list[dict]:
        """`sources` 순서 그대로 각 소스의 요약을 계산해 반환한다 — 정렬 기준은 호출부
        (`src/collectors/registry.py`의 `SOURCE_REGISTRY` 순회 순서)가 정한다."""
        return [self.source_summary(source) for source in sources]
