"""
RAG 증거 수집 DAG — 정답집 질문을 **실제 검색에 돌려** 증거 파일을 만든다. 사람이 누를 때만 돈다.

**이 파일에는 배선만 둔다.** 실제로 하는 일은 `scripts/gather_rag_evidence.py`에, 명령 조립은
`scripts/orchestration/evaluation.py`에, 값은 `dags/_config.py`에 있다.

## 파이프라인 3단의 두 번째 단이다

생성 → **검색 테스트** → 지표 측정. 이 단이 비어 있던 동안 `evaluate_pipelines`의 RAG 회차는
증거 파일을 열지 못해 끝났다(종료 코드 2).

## 왜 재는 일과 가르는가

모으는 일과 재는 일을 가르면 **같은 증거에서 같은 판정이 다시 나온다.** 합치면 한 시간 뒤에
같은 회차를 돌렸을 때 증거 자체가 달라져 판정이 왜 그랬는지 재현할 길이 없다. 그 판단은
`scripts/evaluate_pipelines.py`의 머리말이 소유한다.

## 조합을 회차마다 갈아끼운다

`variant`를 비워 두면 그 기계가 지금 쓰는 조합으로 돈다. 이름을 주면 그 조합으로 **운영을
건드리지 않고** 증거를 만든다 — 조합을 견주는 것이 이 평가의 목적이고, 그 비교는 같은 질문에
같은 정답집으로 재야 성립한다.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import pendulum
from airflow.sdk import dag, get_current_context, task

# 이유는 `dags/collect_sources.py`의 같은 줄에 있다.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dags._config import NotificationConfig, RagEvidenceConfig  # noqa: E402
from scripts.orchestration.containers import (  # noqa: E402
    ContainerSpec,
    RemoteHost,
    entrypoint_record,
    round_failure_report,
    run_entrypoint,
)
from scripts.orchestration.evaluation import (  # noqa: E402
    build_rag_evidence_command,
    stage_failure_reason,
)
from scripts.orchestration.notifications import (  # noqa: E402
    WebhookTarget,
    crash_alert,
    fail_with_alert,
)

#: 경고를 작업 로그로 보낸다. 표준 출력에 적으면 작업 로그의 수준 구분이 사라진다.
logger = logging.getLogger(__name__)

CONFIG = RagEvidenceConfig.from_environment()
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
    dag_id="gather_rag_evidence",
    description="정답집 질문을 실제 검색에 돌려 RAG 증거를 만든다 — 사람이 눌렀을 때만 돈다",
    # **예정 실행을 두지 않는다.** 질문마다 검색 호출이 비용이다.
    schedule=None,
    start_date=pendulum.datetime(2026, 11, 1, tz="UTC"),
    catchup=False,
    is_paused_upon_creation=True,
    max_active_runs=1,
    dagrun_timeout=CONFIG.timeout,
    default_args={"on_failure_callback": ON_CRASH},
    # `gating_only`의 기본이 **켜짐**인 이유: 지표판 전용 질문은 조합을 고르는 데 쓰이지
    # 않으므로, 그 질문의 검색 호출은 매 회차에 낼 비용이 아니다. 지표판까지 채우려면 그
    # 회차에서 끄는 것이 사람의 결정이다.
    params={"variant": "", "limit": 0, "gating_only": True},
    tags=["evaluation", "rag"],
)
def gather_rag_evidence() -> None:
    """증거 수집 한 회차."""

    @task(retries=0, execution_timeout=CONFIG.timeout)
    def gather() -> dict[str, object]:
        """수집 진입점을 컨테이너에서 돌린다.

        재시도를 두지 않는다: 질문마다 검색을 부르므로 **이미 쓴 비용**이다.
        """
        params = get_current_context()["params"]
        command = build_rag_evidence_command(
            variant=str(params["variant"]),
            limit=int(params["limit"] or 0),
            gating_only=bool(params["gating_only"]),
        )
        logger.info("RAG 증거 수집: %s", " ".join(command))
        result = run_entrypoint(CONTAINER, command)
        # 두 출력을 모두 싣는 일은 `entrypoint_record`가 한다 — 실패 사유는 보통 표준
        # 오류로 나오고, 그것을 빠뜨리면 알림이 "출력 없음"이라고 말한다.
        return entrypoint_record(result, kept=CONFIG.kept_output)

    @task(retries=0)
    def verify(record: dict[str, object]) -> None:
        """수집이 **모든 질문을 돌았는지** 판정한다.

        일부 질문이 빠진 회차를 통과시키면, 그 반쪽 증거로 판정이 돌고 그 판정은 덮개가
        줄어든 것을 품질 하락으로 보고한다.
        """
        fail_with_alert(
            ALERT,
            "RAG 증거 수집 실패",
            stage_failure_reason("RAG 증거 수집", record),
            logger,
            report=round_failure_report(
                [record], what="RAG 증거 수집", filename="rag-evidence-output.txt"
            ),
        )

    verify(gather())


gather_rag_evidence()
