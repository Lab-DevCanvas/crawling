"""
평가 DAG — 변형 둘을 같은 질문으로 돌려 나란히 놓는다. **사람이 눌렀을 때만 돈다.**

**이 파일에는 배선만 둔다.** 실제로 하는 일은 `scripts/orchestration/evaluation.py`와 평가
진입점에, 값은 `dags/_config.py`에 있다. 질문은 **데이터베이스**의 정답집에서 온다.

## 이 DAG가 이 작업의 목적이다

파이프라인을 오케스트레이터로 옮기는 이유 중 하나는 **조합을 갈아끼워 비교할 수 있게 하는
것**이었다. 운영 조합은 그대로 돌면서 다른 조합을 시험하고, 둘을 같은 질문으로 견주는 자리가
여기다.

## 왜 예정 실행을 두지 않는가

질문마다 공급자 호출이 일어나고 그것이 비용이다. 예정 실행을 두면 **아무도 읽지 않는 비교표를
만들면서 돈이 든다.** 비교는 사람이 결정해서 보는 것이므로, 누를 때만 돈다.

## 판정하지 않는다

어느 쪽이 좋은지 이 DAG가 말하지 않는다. 검색 품질은 "정답과 같은가"로 재지 않고, 점수를 매기면
그 점수에 맞추는 평가가 된다. 다만 **의심할 이유 하나는 말한다** — 모든 질문에서 두 답이
똑같으면 조합이 실제로 갈리지 않았을 수 있고, 그것이 가장 알아채기 어려운 실패다.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import pendulum
from airflow.sdk import dag, task

# 이유는 `dags/collect_sources.py`의 같은 줄에 있다.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dags._config import ROUND_MARGIN, EvaluationConfig, NotificationConfig  # noqa: E402
from scripts.orchestration.containers import (  # noqa: E402
    ContainerSpec,
    RemoteHost,
    entrypoint_record,
    round_failure_report,
    run_entrypoint,
)
from scripts.orchestration.evaluation import (  # noqa: E402
    build_variant_command,
    evaluation_failure_reason,
)
from scripts.orchestration.notifications import (  # noqa: E402
    WebhookTarget,
    crash_alert,
    fail_with_alert,
)

#: 경고를 작업 로그로 보낸다. 표준 출력에 적으면 작업 로그의 수준 구분이 사라진다.
logger = logging.getLogger(__name__)

CONFIG = EvaluationConfig.from_environment()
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
    dag_id="evaluate_variants",
    description="변형 둘을 같은 질문으로 돌려 나란히 놓는다 — 사람이 눌렀을 때만 돈다",
    # **예정 실행을 두지 않는다.** 질문마다 공급자 호출이 비용이다.
    schedule=None,
    start_date=pendulum.datetime(2026, 10, 1, tz="UTC"),
    catchup=False,
    is_paused_upon_creation=True,
    max_active_runs=1,
    # 끝나지 않는 회차가 다음 회차를 영원히 막지 않게 스케줄러가 재는 상한을 둔다.
    dagrun_timeout=CONFIG.timeout + ROUND_MARGIN,
    # 작업이 예외로 죽으면 판정이 건너뛰어져 알림이 가지 않는다 — 그 경로를 덮는다.
    default_args={"on_failure_callback": ON_CRASH},
    # **회차마다 받는 값.** 화면에서 누를 때 조합 하나를 넣는 것이 기본 쓰임이다 — 여러 개를
    # 적으면 같은 질문으로 나란히 놓는다. 비워 두면 환경의 기본값으로 떨어지고, 그 사실을
    # 회차 로그가 말한다(무엇을 돌렸는지 모르는 회차를 만들지 않는다).
    params={
        "variants": list(CONFIG.variants),
        "dataset": "",
        "limit": 0,
    },
    tags=["evaluation"],
)
def evaluate_variants() -> None:
    """조합 시험 한 회차."""

    @task(retries=0, execution_timeout=CONFIG.timeout)
    def compare() -> dict[str, object]:
        """회차가 받은 조합을 같은 질문으로 돌린다.

        재시도를 두지 않는다: 호출은 **이미 쓴 비용**이라 다시 돌리면 그만큼 또 든다.
        """
        from airflow.sdk import get_current_context

        params = get_current_context()["params"]
        requested = tuple(str(name).strip() for name in params["variants"] if str(name).strip())
        if not requested:
            # 빈 목록을 조용히 기본값으로 바꾸지 않는다 — 무엇을 돌렸는지 모르는 회차가 된다.
            raise ValueError("돌릴 조합을 적지 않았다 — 회차를 누를 때 `variants`에 적을 것")
        logger.info("조합 시험 회차: %s", ", ".join(requested))
        command = build_variant_command(
            requested or CONFIG.variants,
            dataset=str(params["dataset"]).strip(),
            limit=int(params["limit"] or 0),
        )
        result = run_entrypoint(CONTAINER, command)
        return {
            **entrypoint_record(result, kept=CONFIG.kept_output),
            "variants": list(requested),
        }

    @task(retries=0)
    def verify(record: dict[str, object]) -> None:
        """비교가 **실제로 돌았는지** 판정한다 — 어느 쪽이 좋은지는 말하지 않는다."""
        fail_with_alert(
            ALERT,
            "변형 비교 실패",
            evaluation_failure_reason(record),
            logger,
            report=round_failure_report(
                [record], what="변형 비교", filename="variant-comparison-output.txt"
            ),
        )

    verify(compare())


evaluate_variants()
