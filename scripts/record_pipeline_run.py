"""
수집 실행의 요약을 작업 이력에 남긴다.

사용법:
    python scripts/record_pipeline_run.py '<요약 JSON>'

## 왜 이 스크립트가 따로 있는가

오케스트레이터는 이 저장소의 의존성을 갖지 않는다(`scripts/orchestration/__init__.py` 참고).
그래서 저장소에 쓰는 일도 **컨테이너 안에서** 해야 하고, 그 진입점이 이것이다.

## 왜 기존 작업 이력에 남기는가

오케스트레이터는 자기 화면에 실행 이력을 갖는다. 그런데 운영 대시보드가 내보내는 "마지막 수집
상태"는 작업 이력 컬렉션을 읽고, 지금 그 값은 **사람이 수동으로 부른 것만** 반영한다 — 예정
실행은 거기 한 번도 나타나지 않았다. 요약을 여기에도 남기면 예정 실행과 수동 실행이 같은 자리에
보인다.

남기지 못해도 **수집을 실패로 만들지 않는다.** 수집은 이미 끝났고, 기록 실패는 기록의 문제다 —
그것 때문에 수집 결과를 버리면 실패를 두 번 만든다.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from src.infra.db import get_db  # noqa: E402
from src.infra.repositories.crawl_job_repository import CrawlJobRepository  # noqa: E402

USAGE = "사용법: python scripts/record_pipeline_run.py '<요약 JSON>'"

#: 작업 이력에서 "소스 하나가 아니라 전체 수집"을 뜻하는 이름. 수동 트리거가 쓰는 값과 같다 —
#: 대시보드가 그 값을 이미 전체 수집으로 읽으므로, 다른 이름을 쓰면 예정 실행만 보이지 않는다.
ALL_SOURCES = "all"


def record(summary: dict[str, object]) -> str:
    """요약을 작업 이력 하나로 남기고 그 식별자를 돌려준다.

    실패한 소스가 있으면 **실패로 남긴다.** 성공으로 남기면 대시보드가 초록으로 보이는 동안
    어떤 소스는 며칠째 비어 있을 수 있다.
    """
    repository = CrawlJobRepository(get_db())
    job_id = repository.create(ALL_SOURCES)
    repository.mark_running(job_id)

    failed = summary.get("failed_sources")
    if isinstance(failed, list) and failed:
        repository.mark_failed(job_id, f"실패한 소스: {', '.join(str(name) for name in failed)}")
    else:
        repository.mark_completed(job_id, dict(summary))
    return job_id


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        summary = json.loads(args[0])
    except ValueError as exc:
        print(f"[record_pipeline_run] 요약을 읽을 수 없다: {exc}", file=sys.stderr)
        return 2
    if not isinstance(summary, dict):
        print("[record_pipeline_run] 요약은 객체여야 한다", file=sys.stderr)
        return 2

    try:
        job_id = record(summary)
    except Exception as exc:  # noqa: BLE001 - 기록 실패가 수집 결과를 버리게 하지 않는다
        print(f"[record_pipeline_run] 기록하지 못했다: {exc}", file=sys.stderr)
        return 1
    print(f"[record_pipeline_run] 작업 이력 {job_id}에 남겼다")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
