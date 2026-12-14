"""기존 원본의 누락 상세와 공통 표시 내용을 보충한다. 외부 호출과 저장은 주입받는다."""

from collections.abc import Callable
from time import sleep

from src.collectors.period import judge_period, parse_period_range_text, today_kst
from src.core.ports.collected_content_backfill import DetailActivityRepository, DetailRawRepository
from src.core.services.collection.schema_mapping import normalize_item


def backfill_collected_content(
    source: str,
    raw: DetailRawRepository,
    activities: DetailActivityRepository,
    fetch_detail: Callable[[str], dict] | None,
    *,
    after: str,
    limit: int,
    delay: float,
    dry_run: bool,
    report: Callable[[dict], None],
) -> dict:
    """원본 보충 후 공통 문서를 보충한다. 중간 실패는 재실행해 복구하며 항목 실패를 감추지 않는다."""
    counts = {"scanned": 0, "filled": 0, "failed": 0}
    last_id = after
    requested = False
    for item in raw.detail_candidates(after=after, limit=limit):
        native_id = str(item["source_native_id"])
        last_id = native_id
        counts["scanned"] += 1
        try:
            needs_detail = (
                source == "jobkorea" and not item.get("positions") and not item.get("detail_text")
            ) or (source == "linkareer_activity" and "detail_text" not in item)
            if fetch_detail and needs_detail:
                if requested:
                    sleep(delay)
                requested = True
                patch = fetch_detail(native_id)
                if dry_run:
                    item = {
                        **item,
                        **{
                            k: v
                            for k, v in patch.items()
                            if not item.get(k) and v not in (None, "", [], {})
                        },
                    }
                else:
                    item = raw.fill_missing_details(native_id, patch)
            if (
                source == "youthcenter"
                and item.get("period_status") == "unknown"
                and not item.get("period_start")
                and not item.get("period_end")
            ):
                start, end = parse_period_range_text(item.get("raw_period_text"))
                if start and end and start <= end:
                    period_patch = judge_period(
                        start=start,
                        end=end,
                        today=today_kst(),
                        raw_period_text=item.get("raw_period_text"),
                    )
                    item = (
                        {**item, **period_patch}
                        if dry_run
                        else raw.fill_missing_details(native_id, period_patch)
                    )
            normalized = normalize_item(source, item)
            if normalized is None:
                raise ValueError("미등록 소스")
            status = activities.fill_collected_content(
                source, native_id, normalized["collected_content"], normalized, dry_run=dry_run
            )
            if status in ("filled", "would_fill"):
                counts["filled"] += 1
            elif status in ("common_missing", "conflict"):
                counts["failed"] += 1
            report({"source": source, "native_id": native_id, "status": status})
        except Exception as exc:
            counts["failed"] += 1
            report(
                {
                    "source": source,
                    "native_id": native_id,
                    "status": "failed",
                    "error": type(exc).__name__,
                }
            )
    return {**counts, "after": last_id, "dry_run": dry_run}
