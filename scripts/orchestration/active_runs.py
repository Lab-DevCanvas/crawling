"""실행 중인 회차를 출력한다 — 오케스트레이터를 교체해도 되는지 배포가 묻는 자리.

실행법:
    python scripts/orchestration/active_runs.py <메타데이터 저장소 경로>

로직 위치: 이 파일. 메타데이터 저장소를 읽기 전용으로 열어 회차 식별자를 한 줄에 하나씩 출력한다.
없으면 아무것도 출력하지 않는다. 저장소가 없으면(처음 배포) 실행 중인 회차도 없다.

왜 `airflow` 명령을 쓰지 않는가: 그 명령은 프로세스 하나에 200MB를 쓴다. 메모리 상한 안에서 도는
컨테이너에 그만큼 얹는 것이 OOM의 직접 원인이었다(2026-10-31).
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ACTIVE_RUNS_SQL = "SELECT dag_id, run_id FROM dag_run WHERE state IN ('running', 'queued')"


def active_runs(database: Path) -> list[str]:
    """실행 중이거나 대기 중인 회차. 저장소가 없으면 빈 목록."""
    if not database.is_file():
        return []
    connection = sqlite3.connect(f"file:{database.as_posix()}?mode=ro", uri=True)
    try:
        return [f"{dag_id}/{run_id}" for dag_id, run_id in connection.execute(ACTIVE_RUNS_SQL)]
    finally:
        connection.close()


def main() -> int:
    for run in active_runs(Path(sys.argv[1])):
        print(run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
