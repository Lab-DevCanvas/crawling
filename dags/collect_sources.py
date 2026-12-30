"""
수집 DAG — 소스마다 컨테이너 하나로 **순차** 실행하고, 요약을 소스별 작업 이력으로 남긴다.

**이 파일에는 배선만 둔다.** 무엇을 어떤 순서로 돌리는지, 주기·재시도·동시 실행 수만 적고, 실제로
하는 일은 `scripts/orchestration/containers.py`에, 값은 `dags/_config.py`에 있다. 이 디렉터리는
레이어 검사기(`src/`만 본다)에 걸리지 않으므로, 로직을 여기 두면 어느 검사도 닿지 않는 코드가 된다.

## 실패가 반드시 빨간불이 되어야 한다

소스 수집은 실패해도 **결과로** 돌려준다 — 그래야 한 소스의 실패가 다음 소스를 막지 않고, 소스별
성공·실패를 전부 기록할 수 있다. 그런데 그렇게만 두면 모든 작업이 성공으로 끝나고 **화면이 전부
초록이 된다.** 실제로 그 상태였고, 열세 소스가 전부 실패해도 신호가 없었다.

그래서 기록을 남긴 **뒤에** 판정하는 작업을 따로 둔다. 순서가 중요하다 — 판정이 먼저 터지면
이력이 남지 않는다.

## 이 회차가 색인을 깨운다

이력을 남기는 작업이 자산(`dags/_assets.py`의 `COLLECTION_ROUND`)을 갱신하고, 색인 DAG가
그 자산을 보고 돈다. **판정이 아니라 기록에 매단 이유**는 색인 DAG 쪽 머리말에 있다 — 한 소스가
실패해 이 회차가 빨간불이 되어도 성공한 소스의 변경은 색인해야 한다.

## 시간대를 UTC로 고정한다

기계의 시간대가 UTC이고 지금 쓰는 cron 시각도 UTC 기준이다. 다른 시간대를 적으면 수집 시각이
아홉 시간 옮겨지는데 **아무것도 실패하지 않는다.** 시간대는 `start_date`에서 파생되므로 그 값으로
고정하고, 파생 결과를 테스트가 확인한다.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import pendulum
from airflow.sdk import dag, get_current_context, task

# 저장소 뿌리를 직접 넣는다. 오케스트레이터는 DAG 파일을 **경로로** 불러오고 저장소 뿌리를
# 모듈 검색 경로에 넣어 주지 않는다 — 밖에서 환경변수로 주는 방식에만 의지하면, 그 변수를
# 넣어 주는 자리가 없는 기계에서 **DAG가 목록에 아예 나타나지 않는다.** 그 상태는 수집이
# 멈춘 것을 알려 줄 주체까지 함께 사라진다.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dags._assets import COLLECTION_ROUND  # noqa: E402
from dags._config import CollectionConfig, CronMonitorConfig, NotificationConfig  # noqa: E402
from scripts.orchestration import remote, repair_events, trace
from scripts.orchestration.containers import (  # noqa: E402
    ContainerSpec,
    audit_posters,
    collect_source,
    collection_failure_report,
    failure_reason,
    list_sources,
    quality_reason,
    record_failure_reason,
    record_summary,
    retry_posters,
    summarize_records,
    warning_reasons,
)
from scripts.orchestration.cron_monitor import Schedule, dag_callbacks  # noqa: E402
from scripts.orchestration.notifications import (  # noqa: E402
    crash_alert,
    fail_with_alert,
)

#: 수집이 도는 시각(UTC). 기존 cron과 **같은 시각**으로 둔다 — 바꾸면 이 작업의 결과와 수집량
#: 변화가 섞여 무엇이 원인인지 가릴 수 없다. 테스트가 `cron/crontab.example`의 값과 맞춰 본다.
SCHEDULE_UTC = "0 3,9 * * *"

#: 경고를 작업 로그로 보낸다. 표준 출력에 적으면 작업 로그의 수준 구분이 사라진다.
logger = logging.getLogger(__name__)

CONFIG = CollectionConfig.from_environment()
ALERT = NotificationConfig.from_environment().target()
#: 회차가 시작할 때와 끝날 때 바깥 감시에 보내는 소식. 그 시각에 시작 소식이 없으면 **바깥이** 알린다 — 스케줄러가
#: 멈춘 날에는 우리 쪽 알림이 하나도 나가지 않기 때문이다. 스케줄은 위 값을 그대로 넘긴다.
ON_ROUND_STARTED, ON_ROUND_OK, ON_ROUND_FAILED = dag_callbacks(
    CronMonitorConfig.from_environment().target(),
    "collect-sources",
    Schedule(
        crontab=SCHEDULE_UTC,
        timezone="UTC",
        checkin_margin=30,
        max_runtime=int(CONFIG.round_timeout.total_seconds() // 60),
    ),
    logger,
)
CONTAINER = ContainerSpec(
    image=CONFIG.image,
    memory_limit=CONFIG.memory_limit,
    env_file=CONFIG.env_file,
    # 비어 있으면 이 기계에서 돈다 — 기계를 정하면 환경값 셋만 채운다(`dags/_config.py` 참고).
    host=remote.RemoteHost(project=CONFIG.project, zone=CONFIG.zone, name=CONFIG.vm_name),
    # 한 회차만 다른 조합으로 돌려 볼 때 쓰는 값. 비면 아무것도 덮지 않는다.
    overrides=CONFIG.overrides,
    time_limit_seconds=CONFIG.container_time_limit_seconds,
)


#: 이 DAG의 이름 — 추적 식별자가 이것으로 시작한다. 글자로 두 번 적지 않는다.
DAG_ID = "collect_sources"


@dag(
    dag_id=DAG_ID,
    description="소스마다 컨테이너 하나로 순차 수집하고 소스별 이력을 남긴다",
    schedule=SCHEDULE_UTC,
    # 시간대는 이 값에서 파생된다 — 따로 넘기는 인자가 없다.
    start_date=pendulum.datetime(2026, 10, 1, tz="UTC"),
    catchup=False,
    # 수집을 깨우는 자리는 이 DAG 하나다(`scripts/checks/duplicate_schedule.py`가 강제).
    is_paused_upon_creation=False,
    max_active_runs=1,
    dagrun_timeout=CONFIG.round_timeout,
    # 한 회차 안에서도 작업을 겹쳐 돌리지 않는다. 매핑된 소스 작업에도 따로 상한을 두지만,
    # 여기서 한 번 더 막는 이유는 **상한을 한 곳에서 지우면 다른 곳이 남아 있어야** 하기 때문이다.
    max_active_tasks=CONFIG.max_concurrent_sources,
    tags=["collection"],
    on_success_callback=ON_ROUND_OK,
    on_failure_callback=ON_ROUND_FAILED,
    default_args={
        "retries": 1,
        "retry_delay": pendulum.duration(minutes=10),
        # 작업마다 적으면 새 작업을 더할 때 빠뜨린다 — 기본값에 두어 전부 덮는다.
        "on_failure_callback": crash_alert(ALERT, logger),
    },
)
def collect_sources() -> None:
    """수집 한 회차."""

    @task(on_execute_callback=ON_ROUND_STARTED)
    def sources() -> list[str]:
        """수집할 소스 이름. 빈 목록은 실패로 본다."""
        return list_sources(CONTAINER)

    @task(
        retries=0,
        # 소스가 열셋이면 상한 400MB가 동시에 5.2GB가 된다 — 어느 기계에서도 배분을 넘기고,
        # 이 저장소에는 그렇게 기계가 통째로 멈춘 기록이 있다.
        max_active_tis_per_dag=CONFIG.max_concurrent_sources,
        execution_timeout=CONFIG.source_timeout,
    )
    def collect(source: str) -> dict[str, object]:
        """소스 하나 — 컨테이너 하나, 메모리 상한.

        재시도를 두지 않는다: 메모리 상한에 걸려 죽은 수집은 다시 돌려도 같은 자리에서 죽고,
        그 사이 다른 소스의 몫까지 쓴다. 다시 돌릴 판단은 사람이 화면에서 한다.

        실패를 예외로 올리지 않고 결과로 돌려주는 이유는 위 머리말에 있다 — 판정은 `verify`가 한다.
        """
        return collect_source(
            CONTAINER,
            source,
            trace_id=trace.trace_for_run(DAG_ID, get_current_context()["run_id"]),
        ).as_record()

    @task(trigger_rule="all_done", retries=0, outlets=[COLLECTION_ROUND])
    def record(records: list[dict[str, object]], expected: list[str]) -> dict[str, object]:
        """요약을 소스별 작업 이력으로 남긴다.

        `all_done`인 이유: 어떤 소스가 실패해도 이력은 남아야 한다. 기본 규칙이면 앞 작업 하나가
        실패하는 순간 이 작업이 건너뛰어지고 **실패한 수집이 이력에 아예 나타나지 않는다.**

        재시도를 두지 않는 이유: 이 작업은 같은 회차에 두 번 돌면 이력을 두 벌 만든다(회차를
        식별하는 열이 아직 없다). 두 벌이 생기면 화면이 **나중 것만** 읽어 앞의 것을 덮는다.
        """
        summary = summarize_records(
            records, expected=expected, round_id=get_current_context()["run_id"]
        )
        # **기록 실패를 요약에 싣는다.** 반환값을 버리면 저장소가 죽은 날 이력에 아무것도 남지
        # 않는데 회차는 초록이고, 대시보드는 낡은 값을 보여 준다. 판정은 `verify`가 한다 —
        # 여기서 올리면 이미 끝난 수집 결과가 작업 사이로 넘어가지 못한다.
        summary["record_exit_code"] = record_summary(CONTAINER, summary).exit_code
        return summary

    @task(retries=0)
    def verify(summary: dict[str, object]) -> None:
        """이 회차가 성공인지 판정한다 — **기록이 끝난 뒤에** 돈다.

        재시도를 두지 않는다: 판정은 이미 기록된 요약에서 계산하므로 **10분 뒤에도 같은
        결과가 나온다.** 물려받은 기본 재시도를 그대로 두면 빨간불이 그만큼 늦게 뜰 뿐이고,
        그 사이 회차는 "재시도 대기"로 남아 끝나지도 실패하지도 않는다. 실제로 그 상태를
        만들어 확인했다.

        이 작업이 없으면 소스가 전부 실패해도, 소스 목록을 얻지 못해 한 건도 수집하지 않아도
        화면이 초록이다. 실제로 그 상태였다.
        """
        # 빨간불로 바꾸지 않는 이유는 `warning_reasons`에 있다. 다만 **보이기는 해야 한다**.
        for reason in warning_reasons(summary):
            logger.warning(reason)
        # 보내고 나서 실패시키는 **순서는 부르는 쪽이 지키지 않는다** — 그 순서를 한 곳에
        # 두었다(`fail_with_alert`). 자리마다 적으면 자리마다 틀릴 수 있다.
        trace_id = trace.trace_for_run(DAG_ID, get_current_context()["run_id"])
        fail_with_alert(
            ALERT,
            "수집 회차 실패",
            failure_reason(summary) or "",
            logger,
            # 실패한 소스가 남긴 출력이 첨부로 함께 나간다 — 이름만 오던 알림으로는 그 소스의
            # 사이트가 바뀐 것인지, 인증이 끊긴 것인지, 상한에 걸려 죽은 것인지 가릴 수 없었다.
            report=collection_failure_report(
                summary, context=(f"추적: {trace_id}", f"회차: {DAG_ID}")
            ),
            trace_id=trace_id,
            dag=DAG_ID,
            # 사람에게 가는 문장과 **같은 사실**을 기계에도 보낸다. 이 경로가 없으면 수집 실패는
            # 예외가 아니라 결과로 돌아오므로 자동 수정 고리에 영원히 도달하지 않는다.
            event=repair_events.failure_event(summary),
        )
        # 기록 실패는 수집 실패와 **손 쓸 곳이 다르다**(저장소 쪽이다). 그래서 따로 올린다.
        fail_with_alert(
            ALERT, "수집 이력 기록 실패", record_failure_reason(summary), logger, trace_id=trace_id
        )

    @task(retries=0)
    def verify_quality(summary: dict[str, object]) -> None:
        """저장한 데이터가 소스별 최소 채움 비율을 지켰는지 판정한다.

        `verify`와 나눈 이유: 실패한 소스가 하나라도 있으면 `verify`는 거기서 끝나므로, 같은
        작업에 두면 다른 소스의 품질 문제가 알려지지 않는다.
        """
        fail_with_alert(
            ALERT,
            "수집 데이터 품질 저하",
            quality_reason(summary),
            logger,
            trace_id=trace.trace_for_run(DAG_ID, get_current_context()["run_id"]),
            dag=DAG_ID,
            event=repair_events.quality_event(summary),
        )

    @task(trigger_rule="all_done", retries=1, execution_timeout=CONFIG.source_timeout)
    def retry_ocr() -> None:
        # 소스별 수집을 반복하지 않고 본문 누락만 재확인한다.
        retry_posters(
            CONTAINER, trace_id=trace.trace_for_run(DAG_ID, get_current_context()["run_id"])
        )

    @task(trigger_rule="all_done", retries=1, execution_timeout=CONFIG.source_timeout)
    def verify_ocr() -> None:
        # 원본 지문이 같은 포스터만 다시 읽고 검증된 오자를 보충한다.
        audit_posters(
            CONTAINER, trace_id=trace.trace_for_run(DAG_ID, get_current_context()["run_id"])
        )

    names = sources()
    collected = collect.expand(source=names)
    summary = record(collected, expected=names)
    collected >> retry_ocr() >> verify_ocr() >> summary
    verify(summary)
    verify_quality(summary)


collect_sources()
