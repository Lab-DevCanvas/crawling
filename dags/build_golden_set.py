"""
골든셋 생성 DAG — 질문·후보·라벨을 만들어 데이터베이스에 담는다. **사람이 눌렀을 때만 돈다.**

**이 파일에는 배선만 둔다.** 실제로 하는 일은 `scripts/build_golden_set.py`에, 명령 조립은
`scripts/orchestration/evaluation.py`에, 값은 `dags/_config.py`에 있다.

## 파이프라인 3단의 첫 단이다

생성 → 검색 테스트 → 지표 측정이 세 단이고, 이 DAG가 첫 단이다. 셋을 한 DAG에 합치지 않는
이유: 합치면 "골든셋이 바뀌어서 숫자가 움직인 것"과 "검색이 바뀌어서 움직인 것"을 가릴 수
없다. 셋을 이어서 돌리고 싶으면 `evaluate_rag_suite`가 그 일을 한다.

## 왜 예정 실행을 두지 않는가

질문당 후보 수만큼 공급자 호출이 일어나고 그것이 비용이다. 예정 실행을 두면 **사람의 결정
없이** 무료 한도가 소진되고, 그 한도는 평가 회차와 나눠 쓴다.

## 질문만 담는 길을 둔다

`questions_only`를 켜면 공급자 호출이 **0**이다. 질문 문구를 고치고 표에 반영하는 일은 흔하고,
그 일에 라벨 뽑기 비용을 함께 내게 하면 사람이 문구 고치기를 미루게 된다.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import pendulum
from airflow.sdk import dag, get_current_context, task

# 이유는 `dags/collect_sources.py`의 같은 줄에 있다.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dags._config import GoldenSetConfig, NotificationConfig  # noqa: E402
from scripts.orchestration.containers import (  # noqa: E402
    ContainerSpec,
    RemoteHost,
    entrypoint_record,
    round_failure_report,
    run_entrypoint,
)
from scripts.orchestration.evaluation import (  # noqa: E402
    build_golden_command,
    stage_failure_reason,
)
from scripts.orchestration.notifications import (  # noqa: E402
    WebhookTarget,
    crash_alert,
    fail_with_alert,
)

#: 경고를 작업 로그로 보낸다. 표준 출력에 적으면 작업 로그의 수준 구분이 사라진다.
logger = logging.getLogger(__name__)

CONFIG = GoldenSetConfig.from_environment()
ALERT = WebhookTarget(url=NotificationConfig.from_environment().webhook_url)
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
    dag_id="build_golden_set",
    description="골든셋(질문·후보·라벨)을 만들어 담는다 — 사람이 눌렀을 때만 돈다",
    # **예정 실행을 두지 않는다.** 질문당 후보 수만큼 공급자 호출이 비용이다.
    schedule=None,
    start_date=pendulum.datetime(2026, 11, 1, tz="UTC"),
    catchup=False,
    is_paused_upon_creation=True,
    max_active_runs=1,
    dagrun_timeout=CONFIG.timeout,
    default_args={"on_failure_callback": ON_CRASH},
    # `questions_only`의 기본이 **켜짐**인 이유: 이 DAG를 처음 누르는 사람이 의도 없이 무료
    # 한도를 소진하지 않게 한다. 라벨까지 만들려면 그 회차에서 끄는 것이 사람의 결정이다.
    params={
        "limit": 0,
        "candidates": CONFIG.candidates,
        "questions_only": True,
        "dry_run": False,
    },
    tags=["evaluation", "golden"],
)
def build_golden_set() -> None:
    """골든셋 생성 한 회차."""

    @task(retries=0, execution_timeout=CONFIG.timeout)
    def build() -> dict[str, object]:
        """생성 진입점을 컨테이너에서 돌린다.

        재시도를 두지 않는다: 호출은 **이미 쓴 비용**이라 다시 돌리면 그만큼 또 든다. 그리고
        진입점이 멱등하므로(사람이 손댄 것은 건너뛰고 기계 라벨만 덮는다) 반쯤 끝난 회차를
        사람이 다시 눌러도 앞에서 만든 것이 사라지지 않는다.
        """
        params = get_current_context()["params"]
        command = build_golden_command(
            limit=int(params["limit"] or 0),
            candidates=int(params["candidates"] or 0),
            questions_only=bool(params["questions_only"]),
            dry_run=bool(params["dry_run"]),
        )
        logger.info("골든셋 생성: %s", " ".join(command))
        result = run_entrypoint(CONTAINER, command)
        # 두 출력을 모두 싣는 일은 `entrypoint_record`가 한다 — 실패 사유는 보통 표준
        # 오류로 나오고, 그것을 빠뜨리면 알림이 "출력 없음"이라고 말한다.
        return entrypoint_record(result, kept=CONFIG.kept_output)

    @task(retries=0)
    def verify(record: dict[str, object]) -> None:
        """생성이 **끝까지 돌았는지** 판정한다.

        일부 질문이 빠진 회차도 실패로 본다 — 반쪽짜리 골든셋이 정상으로 보이면 그 골든셋으로
        잰 숫자가 덮개가 줄어든 것을 품질로 보고한다.
        """
        fail_with_alert(
            ALERT,
            "골든셋 생성 실패",
            stage_failure_reason("골든셋 생성", record),
            logger,
            # 사유 한 줄은 **무엇이** 실패했는지만 말한다. 왜 실패했는지는 그 기계가 남긴
            # 출력에 있고, 붙이지 않으면 알림을 받고도 기계에 접속해야 한다.
            report=round_failure_report(
                [record], what="골든셋 생성", filename="golden-set-output.txt"
            ),
        )

    verify(build())


build_golden_set()
