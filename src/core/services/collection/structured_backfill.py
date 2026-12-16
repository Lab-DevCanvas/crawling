"""기존 공통 문서의 빈 구조화 필드를 저장된 원본으로 채운다. 저장소는 주입받는다."""

from collections import Counter
from collections.abc import Callable, Iterable
from typing import Protocol

from src.core.services.collection.schema_mapping import normalize_item


class StructuredFieldRepository(Protocol):
    def fill_structured_fields(self, normalized: dict, *, dry_run: bool) -> str: ...


def backfill_structured_fields(
    source: str,
    raw_items: Iterable[dict],
    activities: StructuredFieldRepository,
    *,
    dry_run: bool,
    report: Callable[[dict], None],
) -> dict:
    """원본마다 공통 필드를 다시 만들어 빈 값만 채운다. 한 건의 실패는 기록하고 계속한다.
    이미 채운 문서는 `unchanged`가 되므로 중단된 뒤 처음부터 다시 실행해도 된다."""
    counts: Counter[str] = Counter()
    last_id = ""
    for item in raw_items:
        last_id = str(item["source_native_id"])
        try:
            normalized = normalize_item(source, item)
            if normalized is None:
                raise ValueError("미등록 소스")
            # 저장된 식별자를 그대로 쓴다. 대체 식별자를 다시 계산하면 다른 문서를 가리킬 수 있다.
            status = activities.fill_structured_fields(
                {**normalized, "source_native_id": last_id}, dry_run=dry_run
            )
        except Exception as error:  # noqa: BLE001 — 한 건이 나머지를 막지 않게 기록하고 계속한다
            status = "failed"
            report({"source": source, "native_id": last_id, "error": type(error).__name__})
        counts[status] += 1
    return {"source": source, "dry_run": dry_run, "after": last_id, **counts}
