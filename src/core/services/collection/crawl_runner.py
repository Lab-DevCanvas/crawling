"""
collector 실행 + 적재 재사용 로직 — `scripts/run_collectors.py`(cron 진입점)와
`src/api`(수동 크롤링 트리거 API, `routers/crawl_jobs.py`)가 공유하는 단일 지점.

역할/범위: "소스를 어떤 순서로 실행하고 무엇을 저장하는지"는 이 파일에만 둔다. "소스를 어떻게
만드는지"(=`build_collectors()`)는 collector 계층의 `src/collectors/factory.py`가 갖고 있고
여기서는 그대로 다시 내보내기만 한다 — 소스 목록이 레지스트리와 두 벌로 갈라지지 않게 하기
위함이다. `scripts/run_collectors.py`는 이 파일의 함수를 호출해 콘솔 출력만 담당하는 얇은 CLI
래퍼로 남고, `src/api/services/crawl_job_service.py`는 같은 함수를 백그라운드 작업
(BackgroundTasks)에서 호출한다(docs/collector-integration.md "수동 크롤링 트리거" 절 참고).

저장은 `CrawlStoragePort`(`src/core/ports/crawl_storage.py`)로만 한다 — 이 모듈은 MongoDB도,
구체 repository도 알지 않는다(도메인 계층은 저장 기술을 모른다는 규칙,
`scripts/check_layer_imports.py`가 강제). 구현체 조립은 `src/api/deps.py`(API 경로)와
`scripts/run_collectors.py`(배치 경로)가 하고, 둘 다 `src/infra/crawl_storage.py`의
`MongoCrawlStorage`를 넘긴다.

실패 처리: `run_source()`(단일 소스)는 collector 실패 시 예외를 그대로 던진다(호출부가 처리 —
`docs/error-handling-and-logging.md` §1 원칙). `run_all()`(전체 소스)은 한 소스의 실패가 나머지를 막지
않도록 소스별로 예외를 흡수하고 실패 목록에 모은다.

결과의 상태(`status`): 수집 결과(`CollectionOutcome.status`)를 그대로 쓰되, 저장이 실패하면 `FAILED`다.
저장 실패는 예외로 올리지 않고 결과로 돌려준다 — 몇 건을 수집했는지까지 함께 알아야 하기 때문이다.
저장을 다시 시도하는 일은 저장소 구현(`src/infra/retry.py`)의 몫이고, 수집은 다시 돌리지 않는다.
"""

import logging
from dataclasses import dataclass
from typing import cast

from src.collectors.base import BaseCollector
from src.collectors.factory import build_collectors
from src.collectors.outcome import STATUS_FAILED, CollectionOutcome, CollectorContext
from src.core.ports.crawl_storage import CrawlStoragePort
from src.core.services.collection.collected_content import SOURCE_CONTENT_FIELDS
from src.core.services.collection.field_contract import contract_violations
from src.core.services.collection.poster import PosterEnricher
from src.core.services.collection.schema_mapping import normalize_item
from src.core.services.refinement.dedup import find_same_source_repost_candidates
from src.shared.errors.crawl import SourceDisabledError, UnknownSourceError
from src.shared.secret_scrub import scrub

__all__ = ["build_collectors", "run_all", "run_source", "store_collector_result"]


@dataclass(frozen=True)
class StoredResult:
    """적재 결과. `quality_issues`는 최소 채움 비율에 미달한 필드의 사유다."""

    raw_count: int
    common_count: int
    quality_issues: list[str]


def _reuse_poster_text(storage: CrawlStoragePort, items: list[dict]) -> list[dict]:
    """인식이 빠진 회차에는 동일 공고·제목·포스터 목록의 기존 본문만 재사용한다."""
    missing = [
        str(item["source_job_id"])
        for item in items
        if item.get("source_job_id")
        and item.get("title")
        and item.get("body_image_urls")
        and not item.get("detail_text")
    ]
    if not missing:
        return items
    previous = storage.previous_items("saramin", missing)
    result = []
    for item in items:
        old = previous.get(str(item.get("source_job_id")))
        if (
            old
            and old.get("detail_text")
            and not item.get("detail_text")
            and (
                item.get("title") == old.get("title")
                and item.get("body_image_urls")
                and item["body_image_urls"] == old.get("body_image_urls")
            )
        ):
            item = {**item, "detail_text": old["detail_text"]}
        result.append(item)
    return result


def store_collector_result(
    storage: CrawlStoragePort,
    source: str,
    items: list[dict],
    *,
    posters: PosterEnricher | None = None,
) -> StoredResult:
    """collector가 반환한 items를 소스별 raw 저장소 + 공통 활동 저장소에 적재한다.
    같은 포스터의 기존 본문을 먼저 보존하고 OCR 결과를 원본과 공통 문서에 함께 반영한다.
    최소 채움 비율에 미달해도 저장은 한다 — 원본이 있어야 고친 뒤 다시 변환할 수 있다.
    네트워크 호출(collector.run()) 없이 이 저장 로직만 테스트할 수 있게 분리해둔
    것이다(tests/unit/test_crawl_runner.py 참고)."""
    if source == "saramin":
        items = _reuse_poster_text(storage, items)
    if posters:
        posters.enrich(source, items)
    raw_count = storage.store_raw_items(source, items)
    normalized = [n for item in items if (n := normalize_item(source, item)) is not None]
    field = SOURCE_CONTENT_FIELDS.get(source, (None, ()))[0]
    if field and normalized:
        missing = sum(
            not (doc.get("collected_content") or {}).get("description") for doc in normalized
        )
        if missing:
            logging.getLogger(__name__).warning(
                "missing collected description source=%s missing=%s total=%s",
                source,
                missing,
                len(normalized),
            )
    common_count = storage.store_activities(normalized)
    return StoredResult(raw_count, common_count, contract_violations(source, normalized))


def merge_reposts(storage: CrawlStoragePort, source: str) -> int:
    """이 소스가 같은 모집을 새 번호로 다시 올린 문서를 먼저 올라온 문서에 묶는다. 묶은 건수를 돌려준다.

    저장 직후에 하는 이유: 색인과 발행이 이 회차 뒤에 깨어나므로, 여기서 묶어 두면 둘 다 같은 공고를
    한 번만 본다.
    """
    candidates = find_same_source_repost_candidates(storage.repost_subjects(source))
    return sum(
        storage.merge_repost(
            one.primary_opportunity_id, one.duplicate_opportunity_id, confidence=one.similarity
        )
        for one in candidates
    )


def _summary(storage: CrawlStoragePort, outcome: CollectionOutcome, **fields: object) -> dict:
    """소스 하나의 결과 요약."""
    return {
        "item_count": len(outcome.items),
        "raw_count": 0,
        "common_count": 0,
        "status": outcome.status,
        "targets": outcome.targets,
        "failed": len(outcome.failed),
        "deferred": outcome.deferred,
        "storage_retries": storage.storage_retries(),
        "quality_issues": list(outcome.notes),
        "merged_reposts": 0,
    } | fields


def _collect_and_store(
    storage: CrawlStoragePort,
    source: str,
    collector: BaseCollector,
    posters: PosterEnricher | None = None,
) -> dict:
    """수집하고 저장해 요약을 돌려준다. 저장이 실패해도 예외가 아니라 `FAILED` 요약이다."""
    if collector.uses_collection_context:
        collector.prepare(
            CollectorContext(
                last_collected=storage.last_collected_at(source),
                quota_exhausted_today=storage.is_quota_exhausted_today(source),
            )
        )
    items = collector.run(mode="today")
    outcome = cast(CollectionOutcome, collector.outcome)
    try:
        stored = store_collector_result(storage, source, items, posters=posters)
        storage.store_failures(
            source,
            [
                {"native_id": f.native_id, "kind": f.kind.value, "reason": f.reason}
                for f in outcome.failed
            ],
        )
        if outcome.quota_exhausted:
            storage.mark_quota_exhausted(source)
    except Exception as e:  # noqa: BLE001 — 저장 실패를 결과로 남긴다(위 머리말)
        return _summary(storage, outcome, status=STATUS_FAILED, error=scrub(str(e)))
    issues = [*outcome.notes, *stored.quality_issues]
    merged = 0
    try:
        merged = merge_reposts(storage, source)
    except Exception as e:  # noqa: BLE001 — 수집과 저장은 이미 끝났다. 중복이 남은 것만 알린다
        issues.append(f"재게시 공고를 묶지 못했다: {type(e).__name__}: {scrub(str(e))}")
    return _summary(
        storage,
        outcome,
        raw_count=stored.raw_count,
        common_count=stored.common_count,
        quality_issues=issues,
        merged_reposts=merged,
    )


def run_source(
    storage: CrawlStoragePort, source: str, *, posters: PosterEnricher | None = None
) -> dict:
    """단일 소스 collector를 실행하고 적재까지 완료한 뒤 요약 dict를 반환한다.

    등록되지 않은 source면 `UnknownSourceError`, 운영자가 명시적으로 비활성화한 소스면
    `SourceDisabledError`(소스 설정 레코드 자체가 없으면 대상 아님 —
    `CrawlStoragePort.is_source_enabled()` 참고). collector 실행이 재시도를 모두 소진하면
    `BaseCollector.run()`이 던지는 원본 예외를 그대로 던진다(swallow하지 않음 — 호출부인
    `CrawlJobService.execute_job()`이 잡아 작업 상태를 "failed"로 기록한다).
    """
    collectors = build_collectors()
    collector = collectors.get(source)
    if collector is None:
        raise UnknownSourceError(source)
    if not storage.is_source_enabled(source):
        raise SourceDisabledError(source)

    return _collect_and_store(storage, source, cast(BaseCollector, collector), posters)


def run_all(storage: CrawlStoragePort, *, posters: PosterEnricher | None = None) -> dict:
    """전체 소스를 순차 실행한다. 한 소스가 실패해도 나머지는 계속 실행하고, 소스별 성공 결과·
    실패 사유·(운영자가 비활성화해) 건너뛴 소스를 모아 반환한다."""
    results: dict[str, dict] = {}
    failures: dict[str, str] = {}
    skipped: list[str] = []

    for source, collector in build_collectors().items():
        if not storage.is_source_enabled(source):
            skipped.append(source)
            continue
        try:
            summary = _collect_and_store(storage, source, cast(BaseCollector, collector), posters)
        except Exception as e:  # noqa: BLE001 — 한 소스 실패가 전체를 막지 않게 흡수
            failures[source] = scrub(str(e))
            continue

        if summary["status"] == STATUS_FAILED:
            failures[source] = summary.get("error") or "대상 항목을 하나도 받지 못했다"
            continue
        results[source] = summary

    return {"results": results, "failures": failures, "skipped": skipped}
