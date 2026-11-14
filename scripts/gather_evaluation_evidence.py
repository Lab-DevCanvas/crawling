"""평가에 쓸 증거를 저장소에서 모아 JSON 파일로 쓴다 — 수집·색인 두 파이프라인.

실행:
    python scripts/gather_evaluation_evidence.py --pipeline collection [--window-hours 30]
    python scripts/gather_evaluation_evidence.py --pipeline indexing --dry-run

## 역할과 경계

`scripts/evaluate_pipelines.py`는 증거 파일을 읽어 재고 판정만 한다. 그 파일을 만드는 쪽이 이
스크립트다. 모양은 그쪽 읽기 함수가 소비하는 것에 맞춘다 — collection은 `{"sources": [...]}`,
indexing은 `{"index": {...}}`. 정답집이 필요한 refinement·rag는 여기서 만들지 않는다.

**저장소는 읽기만 한다.** 리포지토리 클래스는 생성자에서 인덱스를 만들므로(쓰기) 쓰지 않고,
컬렉션을 직접 조회한다. 평가가 측정 대상을 바꾸면 안 되기 때문이다.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from pymongo.database import Database  # noqa: E402

from scripts.env_file import load_env_file  # noqa: E402
from src.collectors.registry import SOURCE_REGISTRY  # noqa: E402
from src.infra.db import get_batch_db  # noqa: E402
from src.infra.repositories.search_index_repository import SearchIndexRepository  # noqa: E402
from src.shared.config import get_settings  # noqa: E402
from src.shared.config.required_fields import SourceFields, load_required_fields  # noqa: E402

PIPELINES = ("collection", "indexing")

#: 증거 창(시간). `scripts/verify_deployment.py`의 신선도 창과 같은 값 30이다.
#:
#: 값을 import하지 않고 다시 적은 이유: 그 파일은 import하는 순간 설정과 저장소 주소를 읽는
#: 배포 점검 진입점이라 평가 증거 수집이 끌고 오기엔 무겁다. 대신 두 값이 어긋나면 "점검은
#: 신선하다는데 평가는 낡았다"고 말하게 되므로, 바꿀 때는 그쪽 상수의 주석을 같이 본다.
DEFAULT_WINDOW_HOURS = 30

DEFAULT_OUTPUT_DIR = Path("evaluation") / "observations"

#: 한국 표준시. 게시일은 날짜만 오는 경우가 많고 그 날짜는 한국 날짜다.
_KST = timezone(timedelta(hours=9))
_FINISHED_STATUSES = ["completed", "partial", "failed"]
_DATE = re.compile(r"(\d{4})\D{0,2}(\d{1,2})\D{0,2}(\d{1,2})")


def _utc(value: datetime) -> datetime:
    """저장소가 시간대 없이 돌려주는 시각은 UTC다."""
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _round_row(record: Mapping[str, Any] | None, source: str) -> Mapping[str, Any]:
    """회차 기록에서 그 소스의 결과 행. `source="all"` 기록은 소스별 결과를 안에 갖는다."""
    if record is None:
        return {}
    result = record.get("result")
    if not isinstance(result, dict):
        return {}
    if record.get("source") == "all":
        inner = result.get("results")
        row = inner.get(source) if isinstance(inner, dict) else None
        return row if isinstance(row, dict) else {}
    return result


def listed_and_stored(row: Mapping[str, Any]) -> tuple[int, int]:
    """결과 행 -> (listed, stored). 이름이 두 계열이라 여기서 한 번만 맞춘다.

    - stored: 실제로 저장된 수. 수동 실행 행은 `raw_count`, 오케스트레이터가 남긴 행은
      `collected`(수집 진입점이 내보낸 건수)다. `raw_count`가 있으면 그것을 쓴다.
    - listed: 이번 회차의 상세 수집 대상 수 `targets`. 오케스트레이터 행에는 `targets`가
      없으므로 "저장된 것 + 상세를 받지 못한 것(`failed` 또는 `failed_items`)"으로 복원한다.
      한도로 미룬 항목(`deferred`)은 대상이 아니라서 넣지 않는다.
      상세 단계가 없는 소스는 `targets`가 0인데 저장은 있으므로 `listed`는 `stored` 아래로
      내려가지 않게 한다 — 안 그러면 저장이 있는 소스가 0건 소스로 세어진다.
    기록이 없거나 실패해 결과가 비면 둘 다 0이다. 0건은 지표가 일부러 세는 신호라 빼지 않는다.
    """
    stored = next(
        (n for key in ("raw_count", "collected") if (n := _int(row.get(key))) is not None), 0
    )
    failed = next(
        (n for key in ("failed", "failed_items") if (n := _int(row.get(key))) is not None), 0
    )
    targets = _int(row.get("targets"))
    listed = targets if targets is not None else stored + failed
    return max(listed, stored), stored


def _filled(value: object) -> bool:
    return value is not None and value != "" and value != [] and value != {}


def _parse_posted(value: object) -> datetime | None:
    """게시일 문자열(YYYYMMDD, YYYY-MM-DD, YYYY.MM.DD, ISO 일시 모두)을 KST 자정으로."""
    if not isinstance(value, str):
        return None
    found = _DATE.search(value)
    if not found:
        return None
    try:
        year, month, day = (int(part) for part in found.groups())
        return datetime(year, month, day, tzinfo=_KST)
    except ValueError:
        return None


def _duplicates(db: Database, source: str) -> int:
    """소스 식별자가 겹친 문서 수. 원장에는 `source_native_id`의 유일 인덱스가 있어 정상이면 0.

    **0은 "유일 인덱스가 지켜졌다"는 뜻이지 "재지 않았다"가 아니다.** 인덱스가 깨진 환경에서만
    0이 아닌 값이 나오고, 그때가 이 지표가 울려야 하는 때다.
    """
    pipeline: list[dict[str, Any]] = [
        {"$group": {"_id": "$source_native_id", "n": {"$sum": 1}}},
        {"$match": {"n": {"$gt": 1}}},
    ]
    return sum(group["n"] - 1 for group in db[f"raw_{source}"].aggregate(pipeline))


def observe_source(
    db: Database, source: str, fields: SourceFields, *, since: datetime
) -> dict[str, Any]:
    """소스 하나의 관측. 기록이 없어도 항목은 만든다 — 소스를 조용히 빼지 않는다."""
    record = db["crawl_jobs"].find_one(
        {"source": {"$in": [source, "all"]}, "status": {"$in": _FINISHED_STATUSES}},
        sort=[("created_at", -1)],
    )
    listed, stored = listed_and_stored(_round_row(record, source))

    wanted = {name: 1 for name in (*fields.required, "first_collected_at")}
    if fields.posted_field:
        wanted[fields.posted_field] = 1
    filled = dict.fromkeys(fields.required, 0)
    inspected = 0
    lags: list[float] = []
    for doc in db[f"raw_{source}"].find({"last_seen_at": {"$gte": since}}, wanted):
        inspected += 1
        for name in fields.required:
            filled[name] += _filled(doc.get(name))
        collected = doc.get("first_collected_at")
        posted = _parse_posted(doc.get(fields.posted_field)) if fields.posted_field else None
        # 이 창에 처음 수집된 문서만 지연에 낸다 — 오래전에 수집된 문서까지 넣으면 매 회차
        # 같은 낡은 지연이 반복해서 표본이 된다.
        if posted and isinstance(collected, datetime) and _utc(collected) >= since:
            hours = (_utc(collected) - posted).total_seconds() / 3600
            lags.append(round(max(hours, 0.0), 2))
    # 채움률의 분모는 **들여다본 문서 수**다. 저장 수로 자르면(창 안 문서가 더 많을 때 그렇게
    # 된다) 분자와 분모가 다른 집합이 되어 필드 결함이 1.0으로 보고된다.
    return {
        "source": source,
        "listed": listed,
        "stored": stored,
        "inspected": inspected,
        "required_fields": list(fields.required),
        "filled": dict(filled),
        "duplicates": _duplicates(db, source),
        "freshness_lag_hours": lags,
    }


def gather_collection(
    db: Database, declaration: Mapping[str, SourceFields], *, now: datetime, window_hours: float
) -> dict[str, Any]:
    since = now - timedelta(hours=window_hours)
    return {
        "sources": [
            observe_source(db, source, declaration[source], since=since)
            for source in sorted(SOURCE_REGISTRY)
        ]
    }


def gather_indexing(db: Database, indexed: int) -> dict[str, Any]:
    """색인 증거. collected는 변경 outbox의 공고 수(색인되어야 하는 것), indexed는 검색이 보는 수.

    `lag_minutes`는 비운다: 색인 저장소는 공고별 "검색 가능해진 시각"을 남기지 않는다. 있는
    것처럼 지어내면 지연 지표가 아무것도 재지 않으면서 값을 갖는다.
    """
    collected = db["search_sync_events"].count_documents({"kind": "event"})
    return {"index": {"collected": collected, "indexed": indexed, "lag_minutes": []}}


def _count_indexed() -> int:
    """검색 색인이 볼 수 있는 공고 수. 벡터 저장소(읽기 전용 조회)."""
    from scripts.variant_cli import index_settings_or_exit

    settings = get_settings()
    index = index_settings_or_exit(settings.search_variant)
    store = SearchIndexRepository(
        settings.ai_postgres_dsn,
        settings.search_index_generation,
        index.model,
        index.dimension,
        # 선언이 말하는 전략을 **넘긴다.** 넘기지 않으면 다른 전략으로 만든 세대를
        # 가리키게 되어, 세대 대조가 어긋난다.
        index.chunker,
    )
    return store.indexed_document_count()


def _write(path: Path, document: Mapping[str, Any]) -> None:
    """증거를 쓴다. **모은 시각을 함께 싣는다.**

    싣지 않으면 몇 주 묵은 파일로도 관문이 통과하고, 그 초록은 "나빠지지 않았다"가 아니라
    "지금을 보지 않았다"가 된다. 판정하는 쪽이 그 시각으로 낡음을 거절한다.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def main(
    argv: list[str] | None = None,
    *,
    index_counter: Callable[[], int] | None = None,
) -> int:
    load_env_file()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pipeline", required=True, choices=PIPELINES)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--window-hours", type=float, default=DEFAULT_WINDOW_HOURS)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    pipeline: str = args.pipeline
    output: Path = args.output or DEFAULT_OUTPUT_DIR / f"{pipeline}.json"
    declaration = load_required_fields()

    if args.dry_run:
        print(f"[gather] 출력 경로: {output}")
        print(f"[gather] 창: 최근 {args.window_hours:g}시간")
        print(f"[gather] 소스 {len(SOURCE_REGISTRY)}개: {', '.join(sorted(SOURCE_REGISTRY))}")
        if pipeline == "collection":
            print('[gather] 모양: {"sources": [{source, listed, stored, required_fields, ...}]}')
            for name in sorted(declaration):
                print(f"[gather]   {name}: 필수 {', '.join(declaration[name].required)}")
        else:
            print('[gather] 모양: {"index": {collected, indexed, lag_minutes}}')
        print("[gather] --dry-run: 저장소를 읽지 않았고 파일을 쓰지 않았다")
        return 0

    db = get_batch_db()
    if pipeline == "collection":
        document = gather_collection(
            db, declaration, now=datetime.now(UTC), window_hours=args.window_hours
        )
    else:
        document = gather_indexing(db, (index_counter or _count_indexed)())
    _write(output, {**document, "gathered_at": datetime.now(UTC).isoformat()})
    print(f"[gather] {pipeline} 증거를 썼다 -> {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
