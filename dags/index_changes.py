"""
색인 DAG — 수집이 끝나면 바뀐 공고를 벡터 저장소에 반영하고 검증 결과와 무관하게 검증 종료 후 공개 캐시를 교체한다.

**이 파일에는 배선만 둔다.** 색인과 캐시 실행은 `scripts/orchestration/indexing.py`와
`scripts/orchestration/containers.py`에, 값은
`dags/_config.py`에 있다. 이 디렉터리는 레이어 검사기(`src/`만 본다)에 걸리지 않으므로,
로직을 여기 두면 어느 검사도 닿지 않는 코드가 된다.

## 왜 시각이 아니라 수집에 매달리는가

상시 워커 방식은 짧은 주기로 변경 큐를 확인한다. 그 구조에는 두 가지가 없다:
회차의 경계가 없어 **"지금 색인이 돌고 있나"를 밖에서 알 수 없고**, 수집과 색인이 서로를
모르므로 **"이번 수집의 변경이 색인에 들어갔나"를 이어서 볼 수 없다.**

그래서 시각으로 깨우지 않고 **수집이 한 회차를 마쳤다는 사실**로 깨운다. 수집 → 색인이
화면에서 한 흐름으로 이어지고, 그것이 이 작업의 목표였다.

## 왜 수집의 판정이 아니라 기록에 매달리는가

수집 DAG에는 이력을 남기는 작업과 그 회차를 판정하는 작업이 따로 있다. 색인은 **기록** 쪽에
매단다 — 어떤 소스가 실패해 그 회차가 빨간불이 되어도, **성공한 소스가 만든 변경은 색인해야
한다.** 판정에 매달면 소스 하나의 실패가 나머지 소스의 변경까지 색인에서 빠뜨린다.

## 색인 자체는 재시도하지 않는다

재시도와 포기 판단은 작업 상태를 들고 있는 저장소가 소유한다. 이유와 옮기는 방법은
`dags/_config.py`의 `IndexConfig.task_retries`에 적혀 있다.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import pendulum
from airflow.providers.standard.operators.empty import EmptyOperator
from airflow.sdk import dag, get_current_context, task

# 이유는 `dags/collect_sources.py`의 같은 줄에 있다.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dags._assets import COLLECTION_ROUND  # noqa: E402
from dags._config import (  # noqa: E402
    CACHE_REFRESH_RETRIES,
    ROUND_MARGIN,
    CollectionConfig,
    IndexConfig,
    NotificationConfig,
)
from scripts.orchestration.containers import ContainerSpec  # noqa: E402
from scripts.orchestration.indexing import (  # noqa: E402
    ComposeTarget,
    RemoteHost,
    drain_index,
    index_advisories,
    index_failure_reason,
    index_failure_report,
    index_warning_reports,
    refresh_home,
)
from scripts.orchestration.notifications import (  # noqa: E402
    Severity,
    crash_alert,
    fail_with_alert,
    notify_incident,
)
from scripts.orchestration.trace import trace_for_run  # noqa: E402

#: 경고를 작업 로그로 보낸다. 표준 출력에 적으면 작업 로그의 수준 구분이 사라진다.
logger = logging.getLogger(__name__)

CONFIG = IndexConfig.from_environment()
COLLECTION = CollectionConfig.from_environment()
ALERT = NotificationConfig.from_environment().target()
#: 작업이 **예외로 죽을 때** 보내는 콜백. 판정 작업 안의 알림만으로는 그 경로가 비어 있다.
ON_CRASH = crash_alert(ALERT, logger)
HOST = RemoteHost(project=CONFIG.project, zone=CONFIG.zone, name=CONFIG.vm_name)
TARGET = ComposeTarget(
    directory=CONFIG.directory,
    compose_file=CONFIG.compose_file,
    project_name=CONFIG.compose_project,
    env_files=CONFIG.env_files,
    service=CONFIG.service,
    profile=CONFIG.profile,
)


#: 이 DAG의 이름 — 추적 식별자가 이것으로 시작한다. 글자로 두 번 적지 않는다(한쪽만 고쳐지면
#: 알림의 식별자와 기계 안의 식별자가 어긋나고, 그러면 손잡이가 아무것도 열지 못한다).
DAG_ID = "index_changes"


@dag(
    dag_id=DAG_ID,
    description="수집 후 변경 공고를 임베딩하고 검증이 끝나면 공개 캐시를 갱신한다",
    # 시각이 아니라 수집 회차에 매달린다 — 위 머리말 참고.
    schedule=[COLLECTION_ROUND],
    start_date=pendulum.datetime(2026, 10, 1, tz="UTC"),
    catchup=False,
    # **깨어난 상태로 태어난다.** 색인을 깨우는 자리가 이제 여기 하나다 — 배포가 상시 워커를
    # 띄우지 않고 내린다(`scripts/gcp_deploy_rag.sh`). 둘이 같은 큐를 보면 저장소 잠금이
    # 뒤쪽을 거절해 실패가 아닌 것이 매 회차 빨간불이 되므로, 그 배타는 기계가 지킨다
    # (`scripts/check_duplicate_schedule.py`).
    #
    # 바뀐 것: 색인 지연이 10초에서 **수집 회차마다 한 번**으로 늘어난다. 변경 색인과 캐시 갱신을
    # 같은 회차로 추적한다.
    is_paused_upon_creation=False,
    # 같은 큐를 두 회차가 동시에 보지 않는다. 저장소 잠금이 뒤쪽을 거절하므로 그 회차는
    # 실패로 끝나고, 실패가 아닌 것이 빨간불이 된다.
    max_active_runs=1,
    # 끝나지 않는 회차가 다음 회차를 영원히 막지 않게 스케줄러가 재는 상한을 둔다.
    dagrun_timeout=CONFIG.timeout * (CONFIG.task_retries + 1)
    + ROUND_MARGIN
    + COLLECTION.source_timeout * (CACHE_REFRESH_RETRIES + 1),
    # 작업이 예외로 죽으면 판정이 건너뛰어져 알림이 가지 않는다 — 그 경로를 덮는다.
    default_args={"on_failure_callback": ON_CRASH},
    tags=["indexing"],
)
def index_changes() -> None:
    """색인 한 회차."""

    @task(retries=CONFIG.task_retries, execution_timeout=CONFIG.timeout)
    def index() -> dict[str, object]:
        """큐가 빌 때까지 색인 회차를 돌린다 — 벡터 저장소가 있는 기계에서.

        실패를 예외로 올리지 않고 결과로 돌려준다: 몇 건을 처리한 뒤 실패한 것과 한 건도
        처리하지 못한 것은 다른 상황이고, 예외로 바꾸면 그 수치를 잃는다. 판정은 `verify`가 한다.
        """
        return drain_index(
            HOST,
            TARGET,
            max_new_per_day=CONFIG.max_new_per_day,
            max_passes=CONFIG.max_passes,
            # 같은 글자가 그 기계의 컨테이너 로그와 감사 기록에도 찍힌다 — 알림 하나로 양쪽을
            # 찾을 수 있게 하는 손잡이다.
            trace_id=trace_for_run(DAG_ID, get_current_context()["run_id"]),
        ).as_record()

    @task(retries=0)
    def verify(record: dict[str, object]) -> None:
        """이 회차가 성공인지 판정한다.

        이 작업이 없으면 **색인이 전부 실패해도 화면이 초록이다** — 색인 실패는 작업 상태
        테이블에 남고 다음 시도가 예약되므로 그 자체로는 아무것도 멈추지 않는다. 수집에서
        겪은 것과 같은 부류다.

        큐에 남은 것이 있는 것은 실패가 아니라 **다음 회차가 이어서 할 일**이므로, 빨간불로
        바꾸지 않고 로그로 남긴다. 한 건의 일시 실패도 같다 — 왜 그것이 빨간불이 아닌지와
        무엇이 그 자리를 대신 지키는지는 `index_failure_reason`이 소유한다.
        """
        for advisory in index_advisories(record):
            logger.warning(advisory)
        trace_id = trace_for_run(DAG_ID, get_current_context()["run_id"])
        # 포기한 작업은 기다려도 더 돌려도 저절로 색인되지 않는다 — 로그만 남기면 아무도
        # 보지 않으므로 알림까지 보낸다. 빨간불로는 바꾸지 않는다(이유는 그 함수에 있다).
        #
        # 보고로 보내는 이유: 이 한 통에 네 겹이 들어온다(포기 사유·회차 전체 사유·경고·수치).
        # 상자에는 본론만 남기고 나머지는 첨부로 간다 — 무엇을 어디에 둘지는 그 함수가 갖는다.
        # 작업 로그에는 전문을 그대로 적는다(여기에는 상자 상한이 없다).
        for title, report in index_warning_reports(
            record, context=(f"추적: {trace_id}", f"회차: {DAG_ID}")
        ):
            logger.warning(report.full)
            notify_incident(ALERT, title, report, Severity.WARNING, trace_id=trace_id)
        # 순서는 `fail_with_alert`가 지킨다. 보고를 함께 넘기는 이유: 사유 한 줄("종료 코드
        # 1로 끝났다")만으로는 고칠 곳을 알 수 없고, 그 기계에서 터진 역추적은 실행 출력에
        # 들어 있다 — 그것이 첨부로 함께 나간다.
        fail_with_alert(
            ALERT,
            "색인 회차 실패",
            index_failure_reason(record),
            logger,
            report=index_failure_report(record, context=(f"추적: {trace_id}", f"회차: {DAG_ID}")),
            trace_id=trace_id,
        )

    @task(
        trigger_rule="all_done",
        retries=CACHE_REFRESH_RETRIES,
        retry_delay=pendulum.duration(minutes=1),
        execution_timeout=COLLECTION.source_timeout,
    )
    def refresh_cache() -> None:
        """색인 기계의 사전 계산 결과와 공개 후보를 API 기계에서 함께 갱신한다."""
        refresh_home(
            HOST,
            TARGET,
            spec=ContainerSpec(
                image=COLLECTION.image,
                memory_limit=COLLECTION.memory_limit,
                env_file=COLLECTION.env_file,
                host=RemoteHost(
                    project=COLLECTION.project, zone=COLLECTION.zone, name=COLLECTION.vm_name
                ),
                time_limit_seconds=COLLECTION.container_time_limit_seconds,
            ),
            trace_id=trace_for_run(DAG_ID, get_current_context()["run_id"]),
        )

    verified = verify(index())
    refreshed = refresh_cache()
    verified >> refreshed
    # Airflow는 마지막 작업으로 회차를 판정한다. 캐시 성공으로 검증 실패를 가리지 않는다.
    complete = EmptyOperator(task_id="complete")
    verified >> complete
    refreshed >> complete


index_changes()
