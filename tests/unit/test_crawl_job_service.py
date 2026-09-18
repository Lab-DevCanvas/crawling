"""
CrawlJobService(src/api/services/crawl_job_service.py) 최소 테스트 — mongomock으로 검증한다.

역할/범위: create_job()의 검증 분기(미등록 source → UnknownCrawlSourceError, 이미 진행 중인 job →
CrawlJobAlreadyRunningError)를 서비스 계층에서 직접 확인한다. `tests/api/test_crawl_jobs.py`는
TestClient가 BackgroundTasks를 요청-응답 사이클 안에서 동기 실행해버려(docstring 참고) POST 응답
시점에 이미 job이 "completed"로 넘어가 있다 — "아직 pending/running인 job"을 재현하려면 이렇게
execute_job()을 호출하지 않고 create_job()만 두 번 호출하는 서비스 레벨 테스트가 필요하다.

`UnknownCrawlSourceError`는 API 계층 전용 예외다(src/core/services/crawl_runner.py의 `UnknownSourceError`를
그대로 상속하지 않는 이유는 `src/api/services/crawl_job_service.py` 모듈 docstring 참고) — 이
파일은 `src.api.services.crawl_job_service`에서 직접 import한다.
"""

import mongomock
import pytest

from src.api.services.crawl_job_service import (
    CrawlJobAlreadyRunningError,
    CrawlJobService,
    UnknownCrawlSourceError,
)
from src.infra.repositories.crawl_job_repository import CrawlJobRepository


@pytest.fixture
def service():
    db = mongomock.MongoClient()["test_crawl_job_service"]
    return CrawlJobService(db, CrawlJobRepository(db))


def test_create_job_rejects_unknown_source(service):
    with pytest.raises(UnknownCrawlSourceError):
        service.create_job("no-such-source")


def test_create_job_rejects_duplicate_trigger_for_same_source(service):
    first = service.create_job("linkareer")

    with pytest.raises(CrawlJobAlreadyRunningError) as exc_info:
        service.create_job("linkareer")

    assert exc_info.value.source == "linkareer"
    assert exc_info.value.existing_job_id == first["_id"].__str__()


def test_create_job_allows_different_sources_concurrently(service):
    service.create_job("linkareer")
    # 다른 source는 막히지 않아야 한다 — 가드는 "같은 source" 기준. bokjiro/youthcenter는 API 키가
    # 있어야 build_collectors()에 등록되므로(.env 없는 환경에선 SKIP되어 "미등록 소스" 취급됨)
    # API 키가 필요 없는 소스로 고정한다.
    job = service.create_job("campuspick")
    assert job["source"] == "campuspick"


def test_create_job_allows_retrigger_after_previous_job_finishes(service):
    first = service.create_job("linkareer")
    service._repository.mark_running(str(first["_id"]))
    service._repository.mark_completed(str(first["_id"]), {"item_count": 1})

    # 이전 job이 끝났으면 같은 source를 다시 트리거할 수 있어야 한다.
    second = service.create_job("linkareer")
    assert second["source"] == "linkareer"
