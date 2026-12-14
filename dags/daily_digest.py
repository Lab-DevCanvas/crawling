"""
하루 요약 DAG — **어제 무슨 일이 있었는가**를 한 장으로 보낸다.

**이 파일에는 배선만 둔다.** 세고 글을 만드는 일은 `scripts/daily_digest.py`에, 값은
`dags/_config.py`에 있다. 이 디렉터리는 레이어 검사기(`src/`만 본다)에 걸리지 않으므로,
로직을 여기 두면 어느 검사도 닿지 않는 코드가 된다.

## 왜 성공도 알리는가

실패만 알리면 **조용한 채널이 두 가지를 뜻한다**: 아무 일도 없었다, 또는 알리는 길이 고장났다.
이 저장소는 뒤쪽을 실제로 겪었다 — 받는 쪽이 보내는 쪽의 이름을 막아 모든 알림이 거절당하는
동안, 채널이 비어 있어서 사람은 "알릴 일이 없었다"로 읽었다.

하루 한 장이 오면 **그 장이 오지 않는 것 자체가 신호**가 된다.

## 왜 수집·색인 기계에서 세는가

감사 원장은 저장소에 있고, 오케스트레이터는 이 저장소의 의존성을 쓸 수 없어 그 원장을 읽지
못한다(`requirements-airflow.txt`). 그래서 세는 일은 컨테이너 안에서 돌고, 이 파일은 깨우기만
한다 — 다른 모든 배치와 같은 모양이다.

수집 쪽 컨테이너 값을 그대로 쓰는 이유: 같은 기계, 같은 이미지, 같은 환경파일이다. 같은 값을
읽는 설정 묶음을 하나 더 만들면 환경변수 이름이 두 벌이 되고, 한쪽만 고친 날 요약이 다른
원장을 센다.

## 왜 예정 실행을 두는가

세는 일만 한다 — 외부 모델을 부르지 않고 저장소를 한 번 집계한다. 비용이 드는 회차(조합 시험)와
다르게 시계에 맡겨도 된다.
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
    ROUND_MARGIN,
    CollectionConfig,
    MarketingConfig,
    NotificationConfig,
)
from scripts.orchestration.containers import ContainerSpec, run_entrypoint  # noqa: E402
from scripts.orchestration.incidents import digest_and_prune  # noqa: E402
from scripts.orchestration.marketing import (  # noqa: E402
    MARKETING_STATE_CONTAINER,
    MARKETING_STATE_HOST,
    watch_failure_reason,
    watch_flags,
)
from scripts.orchestration.notifications import (  # noqa: E402
    Severity,
    WebhookTarget,
    crash_alert,
    fail_with_alert,
    notify,
)
from scripts.orchestration.remote import RemoteHost  # noqa: E402
from scripts.orchestration.trace import trace_for_run  # noqa: E402

#: 경고를 작업 로그로 보낸다. 표준 출력에 적으면 작업 로그의 수준 구분이 사라진다.
logger = logging.getLogger(__name__)

#: 이 DAG의 이름 — 추적 식별자가 이것으로 시작한다. 글자로 두 번 적지 않는다.
DAG_ID = "daily_digest"

#: 요약을 만드는 진입점. 컨테이너 안에서 돈다.
DIGEST_ENTRYPOINT = ("python", "scripts/daily_digest.py")

#: 발행이 **아무 말도 하지 않았는지** 보는 진입점.
#:
#: 이 DAG에 둔 이유: 발행은 n8n이 돌리고 재시도까지 n8n이 맡으므로, 회차가 **아예 돌지 못한**
#: 경우에는 회차 코드가 돌지 않아 아무도 말하지 않는다. 그 침묵은 하루 단위로 보는 것이
#: 맞고(발행은 하루 한 번 올릴 거리가 생긴다), 하루 단위로 모아 말하는 자리가 여기다.
#:
#: 쪽지가 **수집 기계에** 남으므로 그 기계에서 읽는다 — 오케스트레이터 기계에는 그 파일이 없다.
SILENCE_ENTRYPOINT = ("python", "scripts/marketing/check_silence.py")

#: KST 07:00 — 하루 두 번 도는 수집(KST 12:00·18:00)이 모두 끝난 뒤이고, 사람이 아침에 그
#: 장을 먼저 보게 되는 시각이다. 밤중에 보내면 아침까지 다른 알림에 밀려 내려간다.
SCHEDULE_UTC = "0 22 * * *"

CONFIG = CollectionConfig.from_environment()
ALERT = WebhookTarget(url=NotificationConfig.from_environment().webhook_url)
#: 작업이 **예외로 죽을 때** 보내는 콜백. 요약을 못 보낸 것은 요약이 없는 것과 같다.
ON_CRASH = crash_alert(ALERT, logger)
CONTAINER = ContainerSpec(
    image=CONFIG.image,
    memory_limit=CONFIG.memory_limit,
    env_file=CONFIG.env_file,
    host=RemoteHost(project=CONFIG.project, zone=CONFIG.zone, name=CONFIG.vm_name),
)

#: 침묵을 보는 컨테이너. 회차가 쪽지를 남기는 자리를 **같은 경로로** 붙인다 — 어긋나면
#: 쪽지가 없는 것으로 읽혀 매일 거짓 침묵이 울리고, 그 알림은 곧 무시된다.
SILENCE_CONTAINER = ContainerSpec(
    image=CONFIG.image,
    memory_limit=CONFIG.memory_limit,
    env_file=CONFIG.env_file,
    host=RemoteHost(project=CONFIG.project, zone=CONFIG.zone, name=CONFIG.vm_name),
    mounts=((MARKETING_STATE_HOST, MARKETING_STATE_CONTAINER),),
)


@dag(
    dag_id=DAG_ID,
    description="지난 하루의 회차·실패를 한 장으로 요약해 보낸다",
    schedule=SCHEDULE_UTC,
    start_date=pendulum.datetime(2026, 11, 1, tz="UTC"),
    catchup=False,
    # **깨어난 상태로 태어난다.** 요약이 오지 않는 것을 신호로 삼기로 했으니, 멈춘 채로
    # 태어나면 그 신호가 처음부터 없다 — 그러면 "조용한 채널"의 뜻이 다시 둘이 된다.
    is_paused_upon_creation=False,
    max_active_runs=1,
    dagrun_timeout=CONFIG.source_timeout + ROUND_MARGIN,
    default_args={"on_failure_callback": ON_CRASH},
    tags=["observability"],
)
def daily_digest() -> None:
    """요약 한 장."""

    # 간격을 **적어 둔다.** 적지 않으면 Airflow 기본값(5분)에 기대게 되고, 그 기본값은 판을
    # 올릴 때 조용히 바뀐다 — 이 경로는 이미 실제로 재시도가 일어난 자리다. 5분으로 적는 이유는
    # 지금 동작을 그대로 두기 위함이고(바꾸는 것은 값이 아니라 **값의 소유자**다), 수집 쪽
    # 10분보다 짧은 것이 맞다: 이쪽은 웹훅 한 번이고 수집 한 회차보다 훨씬 짧다.
    @task(
        retries=1,
        retry_delay=pendulum.duration(minutes=5),
        execution_timeout=CONFIG.source_timeout,
    )
    def send() -> None:
        """감사 원장을 세어 한 장을 보낸다.

        실패를 알림으로도 올리는 이유: 요약을 못 보낸 것은 **요약이 없는 것과 같다.** 작업만
        빨갛게 두면 그 사실을 화면을 여는 사람만 알고, 요약은 화면을 열지 않는 사람을 위한
        것이다.
        """
        trace_id = trace_for_run(DAG_ID, get_current_context()["run_id"])
        result = run_entrypoint(CONTAINER, DIGEST_ENTRYPOINT)
        reason = (
            ""
            if result.exit_code == 0
            else f"하루 요약을 보내지 못했다(종료 코드 {result.exit_code})"
        )
        fail_with_alert(
            ALERT, "하루 요약 실패", reason, logger, trace_id=trace_id, dag=DAG_ID, task="send"
        )

    # 이 작업은 **이 기계의 파일**을 읽는다(사고 이력). 컨테이너로 보내지 않는 이유: 이력이
    # 오케스트레이터 기계에 있고, 보내려면 그 파일을 매번 실어 보내야 한다.
    #
    # 앞 작업과 잇지 않는다. 요약을 못 보낸 날에도 **되돌아온 고장은 말해야** 하고, 오히려
    # 그런 날일수록 그렇다.
    @task(retries=1, retry_delay=pendulum.duration(minutes=5))
    def recurring() -> dict[str, object]:
        """되돌아온 고장을 한 통으로 말한다 — 말할 것이 있을 때만.

        이 자리가 비어 있었다. 같은 작업이 며칠 연속 실패해도 알림은 **그날의 사고 하나**로만
        왔고, 사람은 열 통을 열 개의 고장으로 읽었다.
        """
        trace_id = trace_for_run(DAG_ID, get_current_context()["run_id"])
        # 묵은 줄을 버리는 일도 **이 자리가** 한다. 적는 쪽은 아무 때나 여러 작업이 동시에
        # 하므로 거기서 파일을 다시 쓰면 동시에 쓴 줄을 잃는다 — 읽기와 버리기의 순서까지
        # 포함해 그 규칙은 `digest_and_prune()`이 소유한다(이 파일은 배선만 둔다).
        lines, dropped = digest_and_prune()
        logger.info("보존 기간을 넘긴 사고 %d줄을 버렸다", dropped)
        if not lines:
            logger.info("되돌아온 고장 없음 — 보내지 않는다")
            return {"streaks": 0, "sent": False, "pruned": dropped}
        delivery = notify(ALERT, "되돌아온 고장", lines, Severity.WARNING, trace_id=trace_id)
        logger.info("되돌아온 고장 %d줄, 보내기 %s", len(lines) - 1, delivery.name)
        return {"streaks": len(lines) - 1, "sent": True, "pruned": dropped}

    # 상한을 수집 한 소스와 같이 둔다 — 쪽지 하나를 읽는 일이므로 그보다 길 수 없고,
    # 상한이 없으면 기계가 응답하지 않는 날 워커 자리를 회차 상한까지 쥔다.
    @task(
        retries=1,
        retry_delay=pendulum.duration(minutes=5),
        execution_timeout=CONFIG.source_timeout,
    )
    def marketing_silence() -> None:
        """발행이 제때 보고했는지 본다. 보고했으면 아무것도 보내지 않는다.

        요약(`send`)과 **나란히** 둔다: 요약을 못 보냈다고 침묵 감시를 건너뛰면, 하루가
        조용한 날에 그 조용함의 뜻이 다시 둘이 된다(아무 일 없었다 / 둘 다 죽었다).
        """
        trace_id = trace_for_run(DAG_ID, get_current_context()["run_id"])
        # 아직 켜지 않았으면 감시도 조용히 끝낸다 — 깨우는 작업이 건너뛰는 것과 같은 이유다.
        # 그 판단과 "감시 자체가 죽었는가"는 둘 다 `scripts/orchestration/marketing.py`가
        # 소유한다(이 파일은 배선만 둔다).
        trigger = MarketingConfig.from_environment()
        # 깃발은 진입점 **안에** 이어 붙인다 — `run_entrypoint`는 명령을 낱개 인자로 받지 않고
        # 하나의 열로 받는다(다른 DAG의 호출부도 모두 그 모양이다).
        result = run_entrypoint(
            SILENCE_CONTAINER,
            (
                *SILENCE_ENTRYPOINT,
                *watch_flags(
                    url=trigger.n8n_webhook_url, secret=trigger.n8n_webhook_secret
                ),
            ),
        )
        logger.info(result.stdout[-2000:])
        fail_with_alert(
            ALERT,
            "침묵 감시가 돌지 못했다",
            watch_failure_reason(result.exit_code),
            logger,
            trace_id=trace_id,
        )

    send()
    marketing_silence()
    recurring()


daily_digest()
