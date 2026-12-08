"""
파이프라인 평가 DAG — 선언된 파이프라인을 하나씩 재고 판정한다. **사람이 눌렀을 때만 돈다.**

**이 파일에는 배선만 둔다.** 파이프라인 선택·명령 조립·결과 판정은
`scripts/orchestration/evaluation.py`에, 값은 `dags/_config.py`에, 재고 판정하는 일은
`scripts/evaluate_pipelines.py`에 있다. 설계와 근거는 `docs/evaluation-design.md` 6.1절이 소유한다.

## 왜 DAG 하나에 매핑된 작업인가

파이프라인마다 파일을 두면 거의 같은 배선이 여러 벌이 되고 각각 등록을 요구한다. 목록이 선언
파일의 데이터이므로, 새 파이프라인은 선언에 한 줄을 더하면 이 DAG가 그대로 돈다.

## 왜 예정 실행을 두지 않는가

예산 경로는 공급자 호출이 비용이다. 예정 실행을 두면 아무도 읽지 않는 평가에 돈이 든다.

## 실패는 값으로 돌려준다

한 파이프라인의 실패가 다른 파이프라인의 결과를 가져가면 **어느 것이 나빠졌는지** 알 수 없다.
그래서 매핑된 작업은 종료 코드를 값으로 돌려주고, 마지막 작업이 이름을 들어 판정한다.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import pendulum
from airflow.sdk import dag, get_current_context, task

# 이유는 `dags/collect_sources.py`의 같은 줄에 있다.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dags._config import NotificationConfig, PipelineEvaluationConfig  # noqa: E402
from scripts.orchestration.containers import (  # noqa: E402
    ContainerSpec,
    RemoteHost,
    round_failure_report,
    run_entrypoint,
)
from scripts.orchestration.evaluation import (  # noqa: E402
    DEFAULT_BUDGET,
    DEFAULT_PIPELINES,
    PIPELINE_LIST_COMMAND,
    declared_pipelines,
    pipeline_command,
    pipeline_record,
    pipelines_failure_reason,
    select_pipelines,
)
from scripts.orchestration.notifications import (  # noqa: E402
    WebhookTarget,
    crash_alert,
    fail_with_alert,
)

#: 경고를 작업 로그로 보낸다. 표준 출력에 적으면 작업 로그의 수준 구분이 사라진다.
logger = logging.getLogger(__name__)

CONFIG = PipelineEvaluationConfig.from_environment()
ALERT = WebhookTarget(url=NotificationConfig.from_environment().webhook_url)
#: 작업이 **예외로 죽을 때** 보내는 콜백. 판정 작업 안의 알림만으로는 그 경로가 비어 있다.
ON_CRASH = crash_alert(ALERT, logger)
CONTAINER = ContainerSpec(
    image=CONFIG.image,
    memory_limit=CONFIG.memory_limit,
    env_file=CONFIG.env_file,
    # **다른 기계에서 돈다.** 비워 두면 오케스트레이터가 자기 안에서 컨테이너를 띄우려 들고,
    # 그 기계에는 도커도 이미지도 없다 — 회차가 `docker.sock`을 찾다 죽는다. 어느 기계이고
    # 왜 그 기계인지는 `dags/_config.py`의 `RoundMachine`이 소유한다.
    host=RemoteHost(
        project=CONFIG.machine.project,
        zone=CONFIG.machine.zone,
        name=CONFIG.machine.vm_name,
    ),
    # 단계마다 컨테이너가 다르다. 증거를 쓴 쪽과 재는 쪽이 같은 파일을 봐야 하므로, 그 자리는
    # 컨테이너 밖에 있어야 한다 — 붙이지 않으면 `--rm`과 함께 사라진다.
    mounts=CONFIG.machine.mounts,
    sudo=CONFIG.machine.sudo,
    network=CONFIG.machine.network,
)


@dag(
    dag_id="evaluate_pipelines",
    description="선언된 파이프라인을 하나씩 재고 판정한다 — 사람이 눌렀을 때만 돈다",
    # **예정 실행을 두지 않는다.** 예산 경로는 공급자 호출이 비용이다.
    schedule=None,
    start_date=pendulum.datetime(2026, 10, 1, tz="UTC"),
    catchup=False,
    is_paused_upon_creation=True,
    max_active_runs=1,
    dagrun_timeout=CONFIG.round_timeout,
    # 비어 있으면 선언된 파이프라인 전부다. 이름을 주면 그것만 돈다.
    #
    # `budget`의 기본이 꺼짐인 이유: 예산 경로는 공급자 호출이 비용이고, 버튼 한 번이 그것을
    # 파이프라인 수만큼 쓰면 안 된다. 켜는 것은 사람이 그 회차에서 결정한다.
    params={"pipelines": DEFAULT_PIPELINES, "budget": DEFAULT_BUDGET},
    default_args={"on_failure_callback": ON_CRASH},
    tags=["evaluation"],
)
def evaluate_pipelines() -> None:
    """평가 한 회차."""

    # 선언을 묻는 호출도 컨테이너다 — 매달리면 워커 자리를 쥔 채 회차 상한까지 간다.
    # 값은 같은 DAG의 판정 작업과 같게 둔다(관측값이 아직 없다).
    @task(retries=0, execution_timeout=CONFIG.timeout)
    def pipelines() -> list[str]:
        """이번 회차에 돌 파이프라인 이름. 선언을 컨테이너에 묻는다."""
        listed = run_entrypoint(CONTAINER, PIPELINE_LIST_COMMAND)
        requested = get_current_context()["params"]["pipelines"]
        return select_pipelines(declared_pipelines(listed.stdout), requested)

    @task(retries=0, max_active_tis_per_dag=1, execution_timeout=CONFIG.timeout)
    def evaluate(pipeline: str) -> dict[str, object]:
        """파이프라인 하나. 실패를 예외로 올리지 않고 값으로 돌려준다.

        재시도를 두지 않는다: 예산 경로의 호출은 이미 쓴 비용이라 다시 돌리면 또 든다.
        한 번에 하나씩 도는 이유: 같은 이미지·같은 공급자 한도를 나눠 쓴다.
        """
        budget = bool(get_current_context()["params"]["budget"])
        command = pipeline_command(pipeline, CONFIG.observations_dir, budget=budget)
        result = run_entrypoint(CONTAINER, command)
        return pipeline_record(pipeline, result.exit_code, result.stdout, CONFIG.kept_output)

    @task(trigger_rule="all_done", retries=0)
    def summarize(records: list[dict[str, object]], expected: list[str]) -> None:
        """어느 파이프라인이 나빠졌는지 이름으로 말하고, 하나라도 그렇다면 실패시킨다.

        `all_done`인 이유: 한 파이프라인이 실패해도 나머지의 결과가 화면에 남아야 한다.
        기본 규칙이면 앞 작업 하나의 실패로 이 작업이 건너뛰어지고 요약이 사라진다.
        """
        fail_with_alert(
            ALERT,
            "파이프라인 평가 실패",
            pipelines_failure_reason(records, expected),
            logger,
            report=round_failure_report(
                records, what="파이프라인 평가", filename="pipeline-evaluation-output.txt"
            ),
        )

    names = pipelines()
    summarize(evaluate.expand(pipeline=names), expected=names)


evaluate_pipelines()
