"""
자동 수정 DAG — 기계용 이벤트로 깨어나 진단·수정·시험·병합·배포·검증까지 한 바퀴 돈다.

**이 파일에는 배선만 둔다.** 판정은 `src/core/services/repair/`가, 회차의 일은
`scripts/repair_round.py`가, 부르는 순서는 `scripts/orchestration/auto_repair.py`가, 값은
`dags/_config.py`가 소유한다. 이 디렉터리는 레이어 검사기(`src/`만 본다)에 걸리지 않으므로
로직을 여기 두면 어느 검사도 닿지 않는 코드가 된다.

## 왜 자산이 아니라 시각으로 깨우는가

다른 DAG는 앞 DAG가 **성공했다는 사실**로 깨어난다(`dags/_assets.py`). 이 고리를 깨우는 것은
반대로 실패이고, 작업 자산은 성공에서만 갱신된다. 실패에서 자산을 갱신하게 만들려면 실패를
성공으로 끝내는 작업을 하나 두어야 하는데, 그러면 **화면에서 그 회차가 초록으로 보인다** — 고치는
장치가 고장을 가리게 된다.

그래서 짧은 주기로 깨어나 발행된 이벤트가 있는지 본다. 없으면 아무것도 하지 않고 끝난다.

## 왜 한 회차에 한 이벤트만 보는가

재진입 상한은 **한 고장에 대한** 횟수다(`src/core/services/repair/budget.py`). 한 회차가 여러
고장을 집으면 그 상한이 뜻을 잃는다 — 다섯 개를 집어 각각 두 번씩 돌면 열 번이다. 남은 것은 다음
회차가 집고, 주기가 짧으므로 밀리지 않는다.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import pendulum
from airflow.sdk import dag, get_current_context, task

# 이유는 `dags/collect_sources.py`의 같은 줄에 있다.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dags._config import NotificationConfig, RepairConfig  # noqa: E402
from scripts.orchestration import auto_repair as loop  # noqa: E402
from scripts.orchestration.notifications import (  # noqa: E402
    WebhookTarget,
    crash_alert,
)
from scripts.orchestration.trace import trace_for_run  # noqa: E402

logger = logging.getLogger(__name__)

CONFIG = RepairConfig.from_environment()
ALERT = WebhookTarget(url=NotificationConfig.from_environment().webhook_url)
# `publish=False`: 고리 자신의 실패를 기계 이벤트로 발행하지 않는다. 발행하면 다음 회차가
# 자기 집행부를 수리 대상으로 집는다 — 사람에게 가는 알림은 그대로 나간다.
ON_CRASH = crash_alert(ALERT, logger, publish=False)

DAG_ID = "auto_repair"

#: 회차를 부르는 데 필요한 값. 배선이 값을 고르지 않고 그대로 넘긴다.
LAUNCH = loop.Launch(
    workspace=CONFIG.workspace,
    event_ledger=CONFIG.event_ledger,
    event_marker=CONFIG.event_marker,
    big_model=CONFIG.big_model,
    small_model=CONFIG.small_model,
    model_timeout=CONFIG.model_timeout,
    image=CONFIG.image,
    container=CONFIG.container,
    round_input=f"{CONFIG.io_dir}/round-input.json",
    settle_input=f"{CONFIG.io_dir}/settle-input.json",
    attempt_file=CONFIG.attempt_file,
    accepted_file=CONFIG.accepted_file,
    republish_file=CONFIG.republish_file,
    vm=CONFIG.vm,
    zone=CONFIG.zone,
    project=CONFIG.project,
    python=CONFIG.python,
)


@dag(
    dag_id=DAG_ID,
    description="오류 이벤트로 깨어나 진단·수정·시험·배포·검증까지 돈다",
    # 시각으로 깨우는 이유는 머리말에 있다. 설계가 "시각을 가리지 않고 바로" 돌기로 정했으므로
    # 시간대를 비워 두지 않는다 — 이벤트가 없으면 아무것도 하지 않고 끝난다.
    schedule="*/10 * * * *",
    start_date=pendulum.datetime(2026, 12, 1, tz="UTC"),
    catchup=False,
    # **멈춘 상태로 태어난다.** 다른 DAG와 다른 이유: 이 고리는 저장소를 고치고 배포까지 한다.
    # 배포된 그 순간부터 돌기 시작하면 사람이 "지금 켜도 되는가"를 판단할 자리가 없다.
    is_paused_upon_creation=True,
    # 두 회차가 같은 작업 복사본을 고치면 서로의 변경을 덮는다.
    max_active_runs=1,
    dagrun_timeout=CONFIG.timeout * 4,
    default_args={"on_failure_callback": ON_CRASH},
    tags=["repair"],
)
def auto_repair() -> None:
    """고리 한 회차."""

    @task(retries=0, execution_timeout=CONFIG.timeout)
    def wake() -> dict[str, object]:
        """발행된 이벤트가 있는지 본다."""
        return loop.announce(ALERT, logger, loop.next_event(LAUNCH))

    @task(retries=0, execution_timeout=CONFIG.timeout)
    def repair(state: dict[str, object]) -> dict[str, object]:
        """진단·수정·시험까지 한 바퀴 — 저장소 환경에서 도는 회차를 부른다."""
        trace_id = trace_for_run(DAG_ID, get_current_context()["run_id"])
        return loop.announce(ALERT, logger, loop.attempt_round(LAUNCH, state, trace_id))

    @task(retries=0, execution_timeout=CONFIG.timeout)
    def deploy_and_verify(state: dict[str, object]) -> dict[str, object]:
        """배포하고 검증한다 — 둘을 나누지 않는 이유는 그 함수에 있다."""
        return loop.announce(ALERT, logger, loop.deploy_and_verify(LAUNCH, state))

    @task(retries=0, execution_timeout=CONFIG.timeout)
    def settle(state: dict[str, object]) -> None:
        """멈출지, 다시 들어갈지, 되돌릴지 — 판정은 회차 쪽이 한다."""
        loop.announce(ALERT, logger, loop.settle(LAUNCH, state))

    settle(deploy_and_verify(repair(wake())))


auto_repair()
