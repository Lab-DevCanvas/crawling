"""
collector 실행 + MongoDB 적재 재사용 로직 — `scripts/run_collectors.py`(cron 진입점)와
`src/api`(수동 크롤링 트리거 API, `routers/crawl_jobs.py`)가 공유하는 단일 지점.

역할/범위: "소스 하나를 어떻게 만들고 실행하고 저장하는지"는 이 파일에만 둔다. `scripts/
run_collectors.py`는 이 파일의 함수를 호출해 콘솔 출력만 담당하는 얇은 CLI 래퍼로 남고,
`src/api/services/crawl_job_service.py`는 같은 함수를 백그라운드 작업(BackgroundTasks)에서
호출한다(docs/collector-integration.md "수동 크롤링 트리거" 절 참고).

`src/api/`가 아니라 `src/core/services/`에 두는 이유: `scripts/run_collectors.py`가 API 서버 없이
단독 실행되므로, API 전용 모듈(`src/api/`)을 import하면 계층 경계가 흐려진다(mongodb-schema.md
"RawRepository / ActivityRepository" 절과 동일한 판단 기준). 이 모듈은 `src/api`를 import하지 않고,
`src/infra/repositories/`의 구체 repository와 `src/core/services/normalize.py`만 사용한다.

실패 처리: `run_source()`(단일 소스)는 collector 실패 시 예외를 그대로 던진다(호출부가 처리 —
`docs/coding-standards.md` §4 원칙). `run_all()`(전체 소스)은 기존 `scripts/run_collectors.py`와
동일하게 한 소스의 실패가 나머지를 막지 않도록 소스별로 예외를 흡수하고 실패 목록에 모은다.
"""

from pymongo.database import Database

from src.core.services.normalize import normalize_item
from src.infra.repositories.activity_repository import ActivityRepository
from src.infra.repositories.raw_repository import RawRepository
from src.infra.repositories.source_config_repository import SourceConfigRepository
from src.shared.config import get_settings


class UnknownSourceError(Exception):
    """`build_collectors()`가 모르는 source명이 요청됐을 때(오타 등)."""

    def __init__(self, source: str):
        self.source = source
        super().__init__(f"unknown collector source: {source}")


class SourceDisabledError(Exception):
    """`SourceConfig.enabled=False`로 운영자가 명시적으로 비활성화한 소스가 요청됐을 때
    (REQ-F-001 "비승인 소스가 수집 큐에 들어가지 않는다" 완료조건). `SourceConfig` 레코드 자체가
    없는 소스(아직 운영자가 등록하지 않은 기존 11개 소스 등)는 이 예외 대상이 아니다 —
    `SourceConfigRepository.is_enabled()` docstring 참고."""

    def __init__(self, source: str):
        self.source = source
        super().__init__(f"source is disabled by operator: {source}")


def build_collectors() -> dict[str, object]:
    """API 키가 필요 없는 collector는 그대로, 필요한 collector는 존재 여부 확인 후 조건부로 포함해
    `{source: collector 인스턴스}` 맵을 만든다. `scripts/run_collectors.py`의 기존 `_build_collectors()`를
    그대로 옮긴 것(동작 변경 없음) — 신규 collector 추가 시 여기 하나에만 등록하면 cron과 수동 트리거
    API 양쪽에 자동으로 반영된다."""
    from src.collectors.activity.allforyoung.allforyoung import AllforyoungCollector
    from src.collectors.activity.campuspick.campuspick_activity import CampuspickActivityCollector
    from src.collectors.activity.linkareer.linkareer_activity import LinkareerActivityCollector
    from src.collectors.contest.allcon.allcon import AllconCollector
    from src.collectors.contest.campuspick.campuspick import CampuspickCollector
    from src.collectors.contest.data_go_kr.data_go_kr import DataGoKrCollector
    from src.collectors.contest.linkareer.linkareer import LinkareerCollector
    from src.collectors.government_policy.bokjiro.bokjiro import BokjiroCollector
    from src.collectors.government_policy.youthcenter.youthcenter import YouthcenterCollector
    from src.collectors.job.jobkorea import JobkoreaCollector
    from src.collectors.job.saramin import SaraminCollector

    collectors: list = [
        LinkareerCollector(),
        AllconCollector(),
        CampuspickCollector(),
        DataGoKrCollector(),
        # 대외활동(공모전 제외) — common_activities에 category="activity"로 정규화 매핑됨(src/core/services/normalize.py).
        LinkareerActivityCollector(),
        CampuspickActivityCollector(),
        AllforyoungCollector(),
        SaraminCollector(),
        JobkoreaCollector(),
    ]

    settings = get_settings()

    bokjiro_key = settings.data_go_kr_service_key_decoding
    if bokjiro_key:
        collectors.append(BokjiroCollector(service_key=bokjiro_key))
    else:
        print("[crawl_runner] SKIP bokjiro: DATA_GO_KR_SERVICE_KEY_DECODING 없음")

    youthcenter_key = settings.youthcenter_api_key
    if youthcenter_key:
        collectors.append(YouthcenterCollector(api_key=youthcenter_key))
    else:
        print("[crawl_runner] SKIP youthcenter: YOUTHCENTER_API_KEY 없음")

    return {c.source: c for c in collectors}


def store_collector_result(db: Database, source: str, items: list[dict]) -> tuple[int, int]:
    """collector가 반환한 items를 raw_<source> + common_activities에 적재하고 (raw건수, common건수)를
    반환한다. 네트워크 호출(collector.run()) 없이 이 저장 로직만 mongomock으로 테스트할 수 있게
    분리해둔 것(tests/unit/test_run_collectors.py 참고)."""
    raw_count = RawRepository(db, source).upsert_many(items)
    normalized = [n for item in items if (n := normalize_item(source, item)) is not None]
    common_count = ActivityRepository(db).upsert_many(normalized)
    return raw_count, common_count


def run_source(db: Database, source: str) -> dict:
    """단일 소스 collector를 실행하고 적재까지 완료한 뒤 요약 dict를 반환한다.

    등록되지 않은 source면 `UnknownSourceError`, 운영자가 `SourceConfig`로 명시적으로
    비활성화한 소스면 `SourceDisabledError`(SourceConfig 레코드 자체가 없으면 대상 아님 —
    `SourceConfigRepository.is_enabled()` 참고). collector 실행이 재시도를 모두 소진하면
    `BaseCollector.run()`이 던지는 원본 예외를 그대로 던진다(swallow하지 않음 — 호출부인
    `CrawlJobService.execute_job()`이 잡아 작업 상태를 "failed"로 기록한다).
    """
    collectors = build_collectors()
    collector = collectors.get(source)
    if collector is None:
        raise UnknownSourceError(source)
    if not SourceConfigRepository(db).is_enabled(source):
        raise SourceDisabledError(source)

    items = collector.run(mode="today")  # type: ignore[attr-defined]
    raw_count, common_count = store_collector_result(db, source, items)
    return {"item_count": len(items), "raw_count": raw_count, "common_count": common_count}


def run_all(db: Database) -> dict:
    """전체 소스를 순차 실행한다. 한 소스가 실패해도 나머지는 계속 실행하고(`scripts/run_collectors.py`
    기존 동작과 동일), 소스별 성공 결과·실패 사유·(운영자가 비활성화해) 건너뛴 소스를 모아 반환한다."""
    results: dict[str, dict] = {}
    failures: dict[str, str] = {}
    skipped: list[str] = []
    source_configs = SourceConfigRepository(db)

    for source, collector in build_collectors().items():
        if not source_configs.is_enabled(source):
            skipped.append(source)
            continue
        try:
            items = collector.run(mode="today")  # type: ignore[attr-defined]
        except Exception as e:  # noqa: BLE001 — 한 소스 실패가 전체를 막지 않게 흡수
            failures[source] = str(e)
            continue

        raw_count, common_count = store_collector_result(db, source, items)
        results[source] = {"item_count": len(items), "raw_count": raw_count, "common_count": common_count}

    return {"results": results, "failures": failures, "skipped": skipped}
