"""수집·색인이 끝나면 **그날의 공고로 글을 만들어 올린다.**

배선만 둔다 — 이 DAG는 **n8n을 깨우고 그 회차의 결과를 확인한다.** 실제 일(소재 고르기·글 만들기·올리기)은
저장소 코드가 하고, 그 코드를 돌리고 실패하면 다시 돌리는 일은 n8n이 한다. 명령을 만드는 자리는
`scripts/orchestration/marketing.py`, 글을 만드는 자리는 `scripts/marketing/run_round.py`다.

## 왜 여기서 회차를 돌리지 않는가

글 몇 편을 올리는 일은 가볍다. 그 가벼운 일에 오케스트레이터 워커 자리를 쥐게 하면, 같은 자산으로
깨어난 색인 회차가 그 뒤에서 밀린다. 그래서 무거운 일(수집·색인)은 Airflow가, 가벼운 일(발행)은
n8n이 맡는다.

재시도도 n8n이 한다. n8n은 요청을 받자마자 200으로 답하므로 깨운 것만으로는 발행이 됐는지 알 수
없다. 그래서 `confirm` 작업이 회차가 남긴 기록을 읽어, 실패했거나 제한 시간 안에 결과가 없으면 작업을
실패로 끝내고 알림과 자동 수정 이벤트를 보낸다. 기다리는 동안 워커를 차지하지 않도록 확인할 때만
실행되는 센서로 둔다.

## 왜 색인 DAG에 붙이지 않고 따로 두는가

둘의 실패가 서로를 막으면 안 된다. 마케팅이 글을 못 올려도 색인은 끝나야 하고, 색인이 밀려도
마케팅은 어제 공고로 쓸 수 있다. 같은 자산에 매달아 **나란히** 깨운다.

## 브레이크는 이 파일에 없다

`MARKETING_DRY_RUN`은 **회차 컨테이너가 자기 환경에서 읽는다.** 이 DAG가 읽어 넘기면 그 값이
오케스트레이터 기계의 환경에 사는 셈이 되어, 브레이크를 푸는 일이 오케스트레이터 재시작을
요구한다 — 비밀값 저장소에 값을 넣는 것만으로 켜지지 않는다.

기본이 시험 실행인 것은 그대로다. 꺼 둔 채 틀리면 글이 안 올라갈 뿐이지만, 켜 둔 채 틀리면
**잘못된 글이 바깥에 올라가 되돌릴 수 없다.**
"""

from __future__ import annotations

import json
import logging
import pathlib
import sys
import urllib.error
import urllib.request
from datetime import timedelta

import pendulum
from airflow.sdk import dag, get_current_context, task

# `airflow.exceptions`가 아니라 **`airflow.sdk.exceptions`**에서 받는다. 앞의 자리는 사용
# 중단이고 다음 판에서 없어진다 — 기계의 작업 로그가 매 회차 그 경고를 적고 있었다
# (2026-12-10에 실제로 확인했다). 없어지는 날 이 DAG는 **파싱부터** 실패한다.
from airflow.sdk.exceptions import AirflowSkipException

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from dags._assets import COLLECTION_ROUND  # noqa: E402
from dags._config import (  # noqa: E402
    ROUND_MARGIN,
    CollectionConfig,
    MarketingConfig,
    NotificationConfig,
)
from scripts.orchestration.marketing import (  # noqa: E402
    TRIGGER_TIMEOUT_SECONDS,
    confirm_round,
    trigger_failure_reason,
    trigger_is_unset,
    trigger_payload,
)
from scripts.orchestration.notifications import (  # noqa: E402
    WebhookTarget,
    crash_alert,
    fail_with_alert,
)
from scripts.orchestration.remote import RemoteHost  # noqa: E402
from scripts.orchestration.trace import trace_for_run  # noqa: E402

logger = logging.getLogger(__name__)

CONFIG = MarketingConfig.from_environment()
#: 발행 회차가 실행되고 기록을 남기는 기계 — 수집 컨테이너와 같은 기계다.
COLLECTOR = CollectionConfig.from_environment()
ROUND_HOST = RemoteHost(project=COLLECTOR.project, zone=COLLECTOR.zone, name=COLLECTOR.vm_name)
ALERT = WebhookTarget(url=NotificationConfig.from_environment().webhook_url)
ON_CRASH = crash_alert(ALERT, logger)

DAG_ID = "publish_marketing"

#: 깨우는 작업의 상한. 깨우는 일은 한 번의 HTTP 호출이다.
TRIGGER_TIMEOUT = timedelta(seconds=60)

#: 결과를 확인하는 간격과, 한 번 확인하는 작업의 상한.
CONFIRM_INTERVAL = timedelta(minutes=2)
CONFIRM_POKE_TIMEOUT = timedelta(minutes=3)


@dag(
    dag_id=DAG_ID,
    description="수집이 끝나면 그날의 공고로 글을 만드는 회차를 n8n에게 깨운다",
    # 시각이 아니라 수집 회차에 매달린다 — 색인과 나란히 깨어난다.
    schedule=[COLLECTION_ROUND],
    start_date=pendulum.datetime(2026, 12, 1, tz="UTC"),
    catchup=False,
    # **깨어난 상태로 태어난다.** 기본이 시험 실행이라 켜져 있어도 바깥에 아무것도 올라가지
    # 않는다 — 글이 만들어지는 것을 매일 보면서 문구를 다듬으라는 뜻이다.
    is_paused_upon_creation=False,
    max_active_runs=1,
    # 회차가 끝나지 않으면 다음 회차가 시작되지 않는다.
    dagrun_timeout=CONFIG.timeout + ROUND_MARGIN,
    tags=["marketing"],
    # 작업이 **예외로 죽을 때** 보내는 콜백. 판정 작업 안의 알림만으로는 그 경로가 비어 있다.
    default_args={"on_failure_callback": ON_CRASH},
)
def publish_marketing() -> None:
    # 깨우는 일은 짧다 — 상한을 회차 상한과 같이 두면, n8n이 응답하지 않는 날 워커 자리가
    # 이십 분 묶인다. 그 자리는 색인 회차가 기다리는 자리다.
    @task(execution_timeout=TRIGGER_TIMEOUT)
    def wake() -> None:
        """n8n의 발행 워크플로를 한 번 깨운다."""
        if trigger_is_unset(url=CONFIG.n8n_webhook_url, secret=CONFIG.n8n_webhook_secret):
            # 아직 켜지 않았다. **건너뛴다** — 실패로 두면 키를 넣기 전까지 매일 빨간불이
            # 켜지고, 사람이 이미 아는 사실을 매일 알리는 신호는 곧 무시된다.
            raise AirflowSkipException("발행 트리거가 아직 설정되지 않았다(비밀값 두 개)")
        blocked = trigger_failure_reason(
            url=CONFIG.n8n_webhook_url, secret=CONFIG.n8n_webhook_secret
        )
        # **진짜 회차 식별자를 쓴다.** 빈 글자를 넘기면 추적 식별자가 모든 회차에서 같은
        # 값이 되고(해시의 입력이 같으므로), 알림에 붙는 Airflow 주소도 없는 회차를
        # 가리킨다 — 둘 다 조용히 틀리므로 알림을 믿고 쓸 수 없게 된다.
        run_id = str(get_current_context()["run_id"])
        trace_id = trace_for_run(DAG_ID, run_id)
        fail_with_alert(ALERT, "마케팅 발행을 깨울 수 없다", blocked, logger, trace_id=trace_id)
        payload = trigger_payload(
            run_id=run_id,
            lookback_days=CONFIG.lookback_days,
        )
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(  # noqa: S310 - 주소는 배포 환경이 넣는 값이다
            CONFIG.n8n_webhook_url,
            data=body,
            headers={
                "Content-Type": "application/json",
                # 머리말로 신분을 증명한다 — 주소를 아는 것만으로 발행이 돌지 않게.
                "X-Taco-Token": CONFIG.n8n_webhook_secret,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(  # noqa: S310
                request, timeout=TRIGGER_TIMEOUT_SECONDS
            ) as answer:
                logger.info("n8n이 받았다: %s", answer.status)
        except (urllib.error.URLError, OSError) as error:
            fail_with_alert(
                ALERT,
                "마케팅 발행을 깨우지 못했다",
                f"n8n 웹훅 호출이 실패했다: {type(error).__name__}: {error}",
                logger,
                trace_id=trace_id,
            )

    # `timeout`은 아래 판정이 먼저 끝나도록 한 번의 간격만큼 길게 둔다.
    @task.sensor(
        mode="reschedule",
        poke_interval=CONFIRM_INTERVAL.total_seconds(),
        timeout=(CONFIG.timeout + CONFIRM_INTERVAL * 2).total_seconds(),
        execution_timeout=CONFIRM_POKE_TIMEOUT,
    )
    def confirm() -> bool:
        """깨운 회차의 결과를 확인한다. 실패했으면 알리고 작업을 실패로 끝낸다."""
        run = get_current_context()["dag_run"]
        found = confirm_round(
            ROUND_HOST,
            str(run.run_id),
            waited=pendulum.now("UTC") - run.start_date,
            limit=CONFIG.timeout,
        )
        fail_with_alert(
            ALERT,
            "마케팅 발행이 실패했다",
            found.reason,
            logger,
            trace_id=trace_for_run(DAG_ID, str(run.run_id)),
            dag=DAG_ID,
            task="confirm",
            event=found.event,
        )
        return found.settled

    wake() >> confirm()


publish_marketing()
