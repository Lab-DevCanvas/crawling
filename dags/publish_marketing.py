"""수집·색인이 끝나면 **그날의 공고로 글을 만들어 올린다.**

배선만 둔다 — 실제 일은 저장소 코드와 비밀값이 있는 기계의 컨테이너가 한다. 명령을 만드는
자리는 `scripts/orchestration/marketing.py`, 글을 만드는 자리는
`scripts/marketing/run_round.py`다.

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

import logging
import pathlib
import sys

import pendulum
from airflow.sdk import dag, task

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from dags._assets import COLLECTION_ROUND  # noqa: E402
from dags._config import MarketingConfig, NotificationConfig  # noqa: E402
from scripts.orchestration.containers import (  # noqa: E402
    ContainerSpec,
    RemoteHost,
    entrypoint_record,
    round_failure_report,
    run_entrypoint,
)
from scripts.orchestration.marketing import (  # noqa: E402
    build_marketing_command,
    marketing_failure_reason,
)
from scripts.orchestration.notifications import (  # noqa: E402
    WebhookTarget,
    crash_alert,
    fail_with_alert,
)
from scripts.orchestration.trace import trace_for_run  # noqa: E402

logger = logging.getLogger(__name__)

CONFIG = MarketingConfig.from_environment()
ALERT = WebhookTarget(url=NotificationConfig.from_environment().webhook_url)
ON_CRASH = crash_alert(ALERT, logger)
CONTAINER = ContainerSpec(
    image=CONFIG.image,
    memory_limit=CONFIG.memory_limit,
    env_file=CONFIG.env_file,
    host=RemoteHost(project=CONFIG.project, zone=CONFIG.zone, name=CONFIG.vm_name),
    time_limit_seconds=int(CONFIG.timeout.total_seconds()),
)

DAG_ID = "publish_marketing"


@dag(
    dag_id=DAG_ID,
    description="수집·색인이 끝나면 그날의 공고로 플랫폼별 글을 만들어 올린다",
    # 시각이 아니라 수집 회차에 매달린다 — 색인과 나란히 깨어난다.
    schedule=[COLLECTION_ROUND],
    start_date=pendulum.datetime(2026, 12, 1, tz="UTC"),
    catchup=False,
    # **깨어난 상태로 태어난다.** 기본이 시험 실행이라 켜져 있어도 바깥에 아무것도 올라가지
    # 않는다 — 글이 만들어지는 것을 매일 보면서 문구를 다듬으라는 뜻이다.
    is_paused_upon_creation=False,
    max_active_runs=1,
    # 회차가 끝나지 않고 매달려 있으면 다음 회차가 영영 오지 않는다. 글 몇 편을 만드는 일이라
    # 넉넉히 잡아도 짧다.
    dagrun_timeout=CONFIG.timeout,
    tags=["marketing"],
    # 작업이 **예외로 죽을 때** 보내는 콜백. 판정 작업 안의 알림만으로는 그 경로가 비어 있다.
    default_args={"on_failure_callback": ON_CRASH},
)
def publish_marketing() -> None:
    # 작업 수준 상한을 **회차 상한과 같은 값**으로 둔다. 회차 상한만 있으면 작업이 매달린
    # 동안 워커 자리를 쥐고, 같은 자산으로 깨어난 색인 회차가 그 뒤에서 밀린다 — 회차는
    # 결국 상한에 걸려 빨간불이 되지만 "왜 늦었나"는 아무 곳에도 남지 않는다.
    #
    # 새 값을 만들지 않는 이유: 작업이 회차보다 길 수 없으므로 같은 값이 정확한 상한이고,
    # 글 몇 편을 만드는 데 실제로 얼마가 걸리는지의 관측값이 아직 없다.
    @task(execution_timeout=CONFIG.timeout)
    def publish() -> dict[str, object]:
        """회차를 돌리고 그 결과를 돌려준다."""
        trace_id = trace_for_run(DAG_ID, "")
        # 브레이크를 여기서 넘기지 않는다 — 회차가 자기 환경에서 읽는다(`_config.py` 참고).
        command = build_marketing_command(lookback_days=CONFIG.lookback_days)
        result = run_entrypoint(CONTAINER, command, trace_id=trace_id)
        logger.info(result.stdout[-CONFIG.kept_output :])
        return entrypoint_record(result, kept=CONFIG.kept_output)

    @task(execution_timeout=CONFIG.timeout)
    def verify(record: dict[str, object]) -> None:
        """회차가 제 일을 했는가.

        **몇 곳에 올렸는지는 보지 않는다** — 올리지 못하는 플랫폼이 있는 것이 지금의 정상이고,
        그 내역은 회차가 마케팅 채널로 따로 알린다. 여기서 보는 것은 "소재를 찾고 글을
        만들었는가"뿐이다.
        """
        fail_with_alert(
            ALERT,
            "마케팅 회차 실패",
            marketing_failure_reason(record),
            logger,
            # 사유 한 줄은 **무엇이** 실패했는지만 말한다. 회차가 남긴 출력에는 어느 플랫폼이
            # 어떤 말로 거절했는지가 들어 있고, 붙이지 않으면 기계에 접속해야 그것을 본다.
            report=round_failure_report(
                [record], what="마케팅 회차", filename="marketing-round-output.txt"
            ),
            trace_id=trace_for_run(DAG_ID, ""),
        )

    verify(publish())


publish_marketing()
