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

    def store(native_id: str, item: dict, patch: dict) -> dict:
        """빈 자리를 채운 원본. 시험 실행이면 저장하지 않고 채운 모습만 만든다."""
        return _filled(item, patch) if dry_run else raw.fill_missing_details(native_id, patch)

    requested = False
    for item in raw.detail_candidates(after=after, limit=limit):
        native_id = str(item["source_native_id"])
        last_id = native_id
        counts["scanned"] += 1
        outcome = {"source": source, "native_id": native_id}
        try:
            if fetch_detail and _needs_detail(source, item):
                if requested:
                    sleep(delay)
                requested = True
                item = store(native_id, item, fetch_detail(native_id))
            if period := _period_from_text(source, item):
                # 이미 적힌 `unknown`을 바꾸는 것이라 빈 자리만 채우는 길로는 보이지 않는다.
                item = {**item, **period} if dry_run else store(native_id, item, period)
            normalized = normalize_item(source, item)
            if normalized is None:
                raise ValueError("미등록 소스")
            outcome["status"] = activities.fill_collected_content(
                source, native_id, normalized["collected_content"], normalized, dry_run=dry_run
            )
        except Exception as exc:
            outcome |= {"status": "failed", "error": type(exc).__name__}
        counts["filled"] += outcome["status"] in ("filled", "would_fill")
        counts["failed"] += outcome["status"] in ("common_missing", "conflict", "failed")
        report(outcome)
    return {**counts, "after": last_id, "dry_run": dry_run}


def _filled(item: dict, patch: dict) -> dict:
    empty: tuple = (None, "", [], {})
    return {**item, **{k: v for k, v in patch.items() if not item.get(k) and v not in empty}}


def _needs_detail(source: str, item: dict) -> bool:
    if source == "jobkorea":
        return not item.get("positions") and not item.get("detail_text")
    return source == "linkareer_activity" and "detail_text" not in item


def _period_from_text(source: str, item: dict) -> dict | None:
    """기간을 모르는 온통청년 정책에서 원문 기간을 다시 읽는다. 읽지 못하면 `None`이다."""
    if source != "youthcenter" or item.get("period_status") != "unknown":
        return None
    if item.get("period_start") or item.get("period_end"):
        return None
    text = item.get("raw_period_text")
    start, end = parse_period_range_text(text)
    if not start or not end or start > end:
        return None
    return judge_period(start=start, end=end, today=today_kst(), raw_period_text=text)
