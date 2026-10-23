"""
전수 색인 DAG — 세대 하나를 처음부터 다시 색인한다. **사람이 눌렀을 때만 돈다.**

**이 파일에는 배선만 둔다.** 실제로 하는 일은 `scripts/orchestration/indexing.py`에, 값은
`dags/_config.py`에 있다.

## 왜 DAG로 두는가 — 순서를 틀릴 수 없게

지금은 사람이 세 동작을 손으로 한다: **상시 색인 워커를 멈추고, 전수 색인을 돌리고, 워커를 다시
켠다.** 멈추지 않고 돌리면 둘이 같은 세대를 동시에 쓴다.

전에는 **전수 배치가 잠금을 잡지 않았다.** 그래서 둘이 겹치면 전수가 세대 행을 지우고 다시
넣는 사이 증분이 써 넣은 공고가 사라지고, 그 공고의 작업은 이미 완료로 마감돼 **다시 색인되지
않았다.** 아무것도 실패하지 않고 검색 결과만 낡는다. 지금은 두 진입점이 저장소의 같은 잠금을
잡으므로 뒤쪽이 **거절된다** — 거절은 조용한 덮어쓰기보다 낫다. 이 작업은 그래도 먼저 워커를
멈춘다: 거절당한 전수 색인은 "했다"고 믿기 쉽다.

더 나쁜 것은 마지막 동작이다. 다시 켜는 것을 잊으면 **색인이 조용히 멈춘다** — 아무것도
실패하지 않고, 수집은 계속 돌고, 검색 결과만 점점 낡는다.

그 순서를 DAG 안에 넣으면 세 동작이 한 회차가 되고, 다시 켜는 작업은 `all_done`으로 둬서
**전수 색인이 실패해도 돈다.** 손으로 할 때 가장 잊기 쉬운 자리를 기계가 맡는다.

## 왜 예정 실행을 두지 않는가

전수 색인은 **모든 공고를 다시 임베딩한다** — 비용이 가장 큰 작업이고 되돌릴 수 없다. 예정
실행을 두면 그 비용이 사람의 결정 없이 발생한다. 그래서 눌렀을 때만 돈다.

## 왜 색인 DAG와 합치지 않는가

증분 색인은 **수집 회차에 매달려** 자동으로 돌고, 전수 색인은 사람이 결정해서 돈다. 한 DAG에
두면 그 차이가 사라져, 자동으로 도는 경로에 전수 색인이 끼어들 수 있다.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import pendulum
from airflow.sdk import dag, task

# 이유는 `dags/collect_sources.py`의 같은 줄에 있다.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dags._config import IndexConfig, NotificationConfig  # noqa: E402
from scripts.orchestration.indexing import (  # noqa: E402
    ComposeTarget,
    RemoteHost,
    reindex_all,
    reindex_failure_reason,
    set_worker,
    worker_failure_reason,
)
from scripts.orchestration.notifications import (  # noqa: E402
    WebhookTarget,
    crash_alert,
    fail_with_alert,
)

#: 경고를 작업 로그로 보낸다. 표준 출력에 적으면 작업 로그의 수준 구분이 사라진다.
logger = logging.getLogger(__name__)

CONFIG = IndexConfig.from_environment()
ALERT = WebhookTarget(url=NotificationConfig.from_environment().webhook_url)
#: 작업이 **예외로 죽을 때** 보내는 콜백. 판정 작업 안의 알림만으로는 그 경로가 비어 있다.
ON_CRASH = crash_alert(ALERT, logger)
HOST = RemoteHost(project=CONFIG.project, zone=CONFIG.zone, name=CONFIG.vm_name)
#: 워커를 멈추고 켜는 대상 — 증분 색인이 도는 서비스다.
WORKER = ComposeTarget(
    directory=CONFIG.directory,
    compose_file=CONFIG.compose_file,
    project_name=CONFIG.compose_project,
    env_files=CONFIG.env_files,
    service=CONFIG.service,
    profile=CONFIG.profile,
)

#: 전수 색인을 돌릴 대상 — **그 일을 위해 만들어진 서비스**다(위 `WORKER`와 다르다).
BATCH = ComposeTarget(
    directory=CONFIG.directory,
    compose_file=CONFIG.compose_file,
    project_name=CONFIG.compose_project,
    env_files=CONFIG.env_files,
    service=CONFIG.reindex_service,
    profile=CONFIG.reindex_profile,
)


@dag(
    dag_id="reindex_all",
    description="세대 하나를 처음부터 다시 색인한다 — 사람이 눌렀을 때만 돈다",
    # **예정 실행을 두지 않는다.** 모든 공고를 다시 임베딩하는 비용이고 되돌릴 수 없다.
    schedule=None,
    start_date=pendulum.datetime(2026, 10, 1, tz="UTC"),
    catchup=False,
    is_paused_upon_creation=True,
    max_active_runs=1,
    # 작업이 예외로 죽으면 판정이 건너뛰어져 알림이 가지 않는다 — 그 경로를 덮는다.
    default_args={"on_failure_callback": ON_CRASH},
    tags=["indexing"],
)
def reindex_all_dag() -> None:
    """전수 색인 한 회차 — 멈추고, 돌리고, 다시 켠다."""

    @task(retries=0)
    def stop_worker() -> None:
        """상시 색인 워커를 멈춘다.

        멈추지 않고 돌리면 둘이 같은 세대를 쓰고, 저장소 잠금이 전수 색인을 거절한다 —
        **거절당한 채로 "했다"고 믿는 상태**가 된다.
        """
        fail_with_alert(
            ALERT,
            "색인 워커 정지 실패",
            worker_failure_reason(set_worker(HOST, WORKER, running=False), running=False),
            logger,
        )

    @task(retries=0, execution_timeout=CONFIG.reindex_timeout)
    def reindex() -> dict[str, object]:
        """전수 색인을 돌린다.

        실패를 예외로 올리지 않고 결과로 돌려준다 — 그래야 다음 작업이 워커를 다시 켤 수
        있다. 판정은 `verify`가 한다.
        """
        return reindex_all(
            HOST,
            BATCH,
            max_new_chunks=CONFIG.reindex_max_new_chunks,
            batch_limit=CONFIG.reindex_batch_limit,
        ).as_record()

    @task(trigger_rule="all_done", retries=0)
    def start_worker() -> None:
        """워커를 다시 켠다 — **전수 색인이 실패해도 돈다.**

        `all_done`인 이유: 손으로 할 때 가장 잊기 쉬운 자리다. 기본 규칙이면 전수 색인이
        실패하는 순간 이 작업이 건너뛰어지고 **색인이 조용히 멈춘다** — 아무것도 실패하지
        않고 수집은 계속 돌고 검색 결과만 점점 낡는다.
        """
        # 올리는 이유: 워커가 꺼진 상태로 남는 것은 **조용히 넘길 수 없다.**
        fail_with_alert(
            ALERT,
            "색인 워커가 꺼진 상태로 남았다",
            worker_failure_reason(set_worker(HOST, WORKER, running=True), running=True),
            logger,
        )

    @task(trigger_rule="all_done", retries=0)
    def verify(record: dict[str, object]) -> None:
        """전수 색인 자체가 성공했는지 판정한다 — **워커를 되살린 뒤에** 돈다.

        순서가 중요하다. 먼저 판정하면 실패 시 이 회차가 끝나고 **워커가 꺼진 채로 남는다.**
        """
        fail_with_alert(ALERT, "전수 색인 실패", reindex_failure_reason(record), logger)

    # 순서: 멈춤 → 전수 색인 → **워커 복구** → 판정.
    #
    # 판정을 마지막에 두는 이유: 먼저 판정하면 실패 시 이 회차가 끝나고 **워커가 꺼진 채로
    # 남는다.** 복구가 `all_done`인 이유는 그 작업의 머리말에 있다.
    # 인자를 받지 않는 작업에는 **상위 작업을 인자로 넘기지 않는다** — 넘기면 DAG가 올라가지
    # 않는다(`too many positional arguments`). 순서만 필요할 때는 `>>`로 잇는다.
    stopped = stop_worker()
    outcome = reindex()
    restarted = start_worker()
    checked = verify(outcome)
    stopped >> outcome >> restarted >> checked


reindex_all_dag()
