"""
RAG 평가 묶음 DAG — **파이프라인 3단을 이어서** 돌린다. 사람이 누를 때만 돈다.

생성 → 검색 테스트 → 지표 측정. 셋은 각자의 DAG로도 돌 수 있고(`build_golden_set`,
`gather_rag_evidence`, `evaluate_pipelines`), 이 DAG는 그 셋을 **한 번 눌러** 순서대로
돌리는 자리다.

**이 파일에는 배선만 둔다.** 단계 선택과 실패 판정은 `scripts/orchestration/evaluation.py`에,
값은 `dags/_config.py`에 있다.

## 왜 세 DAG를 트리거하지 않고 명령을 직접 부르는가

다른 DAG를 깨우는 방식으로 엮으면 **실패가 어디서 났는지**가 두 겹이 된다 — 묶음 회차는
"트리거는 성공했다"로 끝나고 실제 실패는 다른 DAG의 회차에 있다. 알림을 받는 사람이 두 화면을
왕복해야 하고, 그 왕복이 한 번이라도 귀찮으면 알림이 읽히지 않는다. 그래서 같은 명령을 같은
컨테이너 규격으로 이 회차 안에서 부른다.

## 앞 단계가 실패하면 뒤를 돌리지 않는다

기본 규칙 그대로다. 골든셋이 반쪽인데 검색을 돌리면 그 회차의 숫자는 덮개가 줄어든 것을
품질로 보고하고, 증거가 없는데 판정을 돌리면 종료 코드 2로 끝난다 — 둘 다 **돈을 쓰고
아무것도 알아내지 못하는** 회차다.

## 단계를 고를 수 있다

`stages`에 적은 단계만 돈다. 비워 두면 셋 전부다. 골든셋은 그대로 두고 검색만 다시 돌리는
일이 흔하고(조합을 갈아끼울 때), 그때 생성까지 다시 도는 것은 순전히 낭비다.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import pendulum
from airflow.sdk import dag, get_current_context, task

# 이유는 `dags/collect_sources.py`의 같은 줄에 있다.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dags._config import (  # noqa: E402
    GoldenSetConfig,
    NotificationConfig,
    PipelineEvaluationConfig,
    RagEvidenceConfig,
)
from scripts.orchestration.containers import (  # noqa: E402
    ContainerSpec,
    RemoteHost,
    round_failure_report,
)
from scripts.orchestration.evaluation import (  # noqa: E402
    EVIDENCE_STAGE,
    GOLDEN_STAGE,
    JUDGE_STAGE,
    SUITE_STAGES,
    build_golden_command,
    build_rag_evidence_command,
    pipeline_command,
    run_suite_stage,
    suite_failure_reason,
)
from scripts.orchestration.notifications import (  # noqa: E402
    WebhookTarget,
    crash_alert,
    fail_with_alert,
)

#: 경고를 작업 로그로 보낸다. 표준 출력에 적으면 작업 로그의 수준 구분이 사라진다.
logger = logging.getLogger(__name__)

GOLDEN = GoldenSetConfig.from_environment()
EVIDENCE = RagEvidenceConfig.from_environment()
JUDGE = PipelineEvaluationConfig.from_environment()
ALERT = WebhookTarget(url=NotificationConfig.from_environment().webhook_url)
ON_CRASH = crash_alert(ALERT, logger)


def _spec(config) -> ContainerSpec:
    """그 단계의 컨테이너 사양.

    셋을 한 함수로 만드는 이유: 세 단계가 **같은 기계에서 같은 자리를 보고** 돌아야 한다. 따로
    적으면 한 단계만 다른 기계를 가리키게 되고, 그러면 증거를 쓴 쪽과 재는 쪽이 갈려 묶음이
    "증거를 읽지 못했다"로 끝난다 — 고칠 곳이 증거 수집으로 보이는, 가장 찾기 어려운 모양이다.
    """
    return ContainerSpec(
        image=config.image,
        memory_limit=config.memory_limit,
        env_file=config.env_file,
        host=RemoteHost(
            project=config.machine.project,
            zone=config.machine.zone,
            name=config.machine.vm_name,
        ),
        mounts=config.machine.mounts,
        sudo=config.machine.sudo,
        network=config.machine.network,
    )


GOLDEN_SPEC = _spec(GOLDEN)
EVIDENCE_SPEC = _spec(EVIDENCE)
JUDGE_SPEC = _spec(JUDGE)


@dag(
    dag_id="evaluate_rag_suite",
    description="골든셋 생성 → 검색 테스트 → 지표 측정을 이어서 돌린다 — 사람이 누를 때만",
    # **예정 실행을 두지 않는다.** 세 단계 모두 공급자 호출이 비용이다.
    schedule=None,
    start_date=pendulum.datetime(2026, 11, 1, tz="UTC"),
    catchup=False,
    is_paused_upon_creation=True,
    max_active_runs=1,
    dagrun_timeout=GOLDEN.timeout + EVIDENCE.timeout + JUDGE.round_timeout,
    default_args={"on_failure_callback": ON_CRASH},
    params={
        "stages": list(SUITE_STAGES),
        "variant": "",
        "limit": 0,
        "candidates": GOLDEN.candidates,
        # 생성의 기본이 **질문만**인 이유는 `build_golden_set`의 같은 줄에 있다.
        "questions_only": True,
        "gating_only": True,
        "budget": False,
    },
    tags=["evaluation", "rag", "suite"],
)
def evaluate_rag_suite() -> None:
    """세 단계를 이어서 돌리는 한 회차."""

    @task(retries=0, execution_timeout=GOLDEN.timeout)
    def golden() -> dict[str, object]:
        params = get_current_context()["params"]
        return run_suite_stage(
            GOLDEN_SPEC,
            build_golden_command(
                limit=int(params["limit"] or 0),
                candidates=int(params["candidates"] or 0),
                questions_only=bool(params["questions_only"]),
            ),
            stage=GOLDEN_STAGE,
            requested=params["stages"],
            kept=GOLDEN.kept_output,
        )

    @task(retries=0, execution_timeout=EVIDENCE.timeout)
    def evidence(previous: dict[str, object]) -> dict[str, object]:
        """증거를 모은다. 앞 단계의 결과를 **인자로 받아** 순서를 배선한다.

        값을 쓰지 않더라도 받는 이유: 받지 않으면 두 작업이 서로를 모르고 동시에 돌 수 있고,
        그러면 생성이 끝나기 전의 정답집으로 검색이 돈다.
        """
        params = get_current_context()["params"]
        return run_suite_stage(
            EVIDENCE_SPEC,
            build_rag_evidence_command(
                variant=str(params["variant"]),
                limit=int(params["limit"] or 0),
                gating_only=bool(params["gating_only"]),
            ),
            stage=EVIDENCE_STAGE,
            requested=params["stages"],
            kept=EVIDENCE.kept_output,
        )

    @task(retries=0, execution_timeout=JUDGE.timeout)
    def judge(previous: dict[str, object]) -> dict[str, object]:
        params = get_current_context()["params"]
        return run_suite_stage(
            JUDGE_SPEC,
            pipeline_command("rag", JUDGE.observations_dir, budget=bool(params["budget"])),
            stage=JUDGE_STAGE,
            requested=params["stages"],
            kept=JUDGE.kept_output,
        )

    @task(trigger_rule="all_done", retries=0)
    def summarize(records: list[dict[str, object]]) -> None:
        """어느 단계가 실패했는지 **이름으로** 말한다.

        `all_done`인 이유: 앞 단계가 실패해 뒤가 건너뛰어져도 요약은 남아야 한다. 기본 규칙이면
        이 작업도 건너뛰어져 알림이 가지 않고, 그러면 조용한 채널이 "아무 일도 없었다"와
        "회차가 깨졌다"를 함께 뜻한다.
        """
        fail_with_alert(
            ALERT,
            "RAG 평가 묶음 실패",
            suite_failure_reason(records),
            logger,
            report=round_failure_report(
                records, what="RAG 평가 묶음", filename="rag-suite-output.txt"
            ),
        )

    first = golden()
    second = evidence(first)
    third = judge(second)
    summarize([first, second, third])


evaluate_rag_suite()
