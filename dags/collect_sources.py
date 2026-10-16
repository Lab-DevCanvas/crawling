"""
수집 DAG — 소스마다 컨테이너 하나로 돌리고, 요약을 작업 이력에 남긴다.

**이 파일에는 배선만 둔다.** 무엇을 어떤 순서로 돌리는지, 주기와 재시도가 얼마인지만 적고, 실제로
하는 일은 `scripts/orchestration/containers.py`에 있다. 그 규칙이 있는 이유: 이 디렉터리는 레이어
검사기(`src/`만 본다)에도 걸리지 않으므로, 로직을 여기 두면 어느 검사도 닿지 않는 코드가 생긴다.

## 시간대를 UTC로 고정한다

기계의 시간대가 UTC이고 지금 쓰는 cron 시각도 UTC 기준이다. 여기서 다른 시간대를 적으면 수집
시각이 아홉 시간 옮겨지는데, **아무것도 실패하지 않으면서** 수집 시점만 달라진다. 가장 늦게
발견되는 종류라서 값을 고정하고 테스트로 묶는다.

## 소스 목록을 파싱 시점에 읽지 않는다

목록은 작업이 돌 때 컨테이너에 물어서 얻는다. 파싱되는 최상위 코드에서 목록을 읽으면 DAG를
읽을 때마다 컨테이너가 떠야 하고, 파싱은 자주 일어난다.
"""

from __future__ import annotations

import json

import pendulum
from airflow.sdk import dag, task

from scripts.orchestration.containers import (
    ContainerSpec,
    collect_source,
    list_sources,
    summarize_records,
)

#: 수집이 도는 시각(UTC). 기존 cron과 **같은 시각**으로 둔다 — 바꾸면 이 작업의 결과와 수집량
#: 변화가 섞여 무엇이 원인인지 가릴 수 없다.
SCHEDULE_UTC = "0 3,9 * * *"

#: 이 DAG가 쓰는 컨테이너 값. 여기 한 곳에서만 선언한다 — 읽는 곳을 더 두면 "오케스트레이터가
#: 아는 값"과 "저장소가 아는 값"이 갈려 어느 쪽이 쓰였는지 모르게 된다.
CONTAINER = ContainerSpec(
    image="taco-infocroll-api",
    memory_limit="400m",
    env_file=".env",
)


@dag(
    dag_id="collect_sources",
    description="소스마다 컨테이너 하나로 수집하고 요약을 작업 이력에 남긴다",
    schedule=SCHEDULE_UTC,
    # 시간대는 이 값에서 파생된다 — 따로 넘기는 인자가 없다. 여기를 다른 시간대로 적으면 수집
    # 시각이 통째로 옮겨지면서 아무것도 실패하지 않으므로, 파생 결과를 테스트가 확인한다.
    start_date=pendulum.datetime(2026, 10, 1, tz="UTC"),
    catchup=False,
    max_active_runs=1,
    tags=["collection"],
    default_args={"retries": 1, "retry_delay": pendulum.duration(minutes=10)},
)
def collect_sources() -> None:
    """수집 한 회차."""

    @task
    def sources() -> list[str]:
        """수집할 소스 이름. 빈 목록은 실패로 본다."""
        return list_sources(CONTAINER)

    @task(retries=0)
    def collect(source: str) -> dict[str, object]:
        """소스 하나 — 컨테이너 하나, 메모리 상한.

        재시도를 두지 않는다: 메모리 상한에 걸려 죽은 수집은 다시 돌려도 같은 자리에서 죽고,
        그 사이 다른 소스의 몫까지 쓴다. 다시 돌릴 판단은 사람이 화면에서 한다.
        """
        return collect_source(CONTAINER, source).as_record()

    @task(trigger_rule="all_done")
    def record(records: list[dict[str, object]]) -> dict[str, object]:
        """요약을 작업 이력에 남긴다.

        `all_done`인 이유: 어떤 소스가 실패해도 요약은 남아야 한다. 기본 규칙이면 앞 작업 하나가
        실패하는 순간 이 작업이 건너뛰어지고, **실패한 수집이 이력에 아예 나타나지 않는다.**
        """
        summary = summarize_records(records)
        run_summary(summary)
        return summary

    record(collect.expand(source=sources()))


def run_summary(summary: dict[str, object]) -> None:
    """요약 기록을 컨테이너 안에서 실행한다.

    저장소에 쓰는 일도 컨테이너를 거친다 — 오케스트레이터 환경에는 저장소 드라이버가 없다.
    """
    from scripts.orchestration.containers import build_command, run_subprocess

    run_subprocess(
        build_command(
            CONTAINER,
            "python",
            "scripts/record_pipeline_run.py",
            json.dumps(summary, ensure_ascii=False),
        )
    )


collect_sources()
