"""
정제 DAG — 수집·색인 사이에서 공고를 구조화한다. **지금은 꺼져 있다.**

**이 파일에는 배선만 둔다.** 실제로 하는 일은 `scripts/run_refinement.py`에, 값은
`dags/_config.py`에 있다. 이 디렉터리는 레이어 검사기(`src/`만 본다)에 걸리지 않으므로,
로직을 여기 두면 어느 검사도 닿지 않는 코드가 된다.

## 왜 돌지 않는 것을 만들어 두는가

정제는 모든 단계가 공급자 호출이고, 그 키가 이 저장소에 없다. 그래서 지금 켜면 **매 회차가
인증 오류로 실패한다.**

그렇다고 만들지 않으면 더 나쁘다. 지금은 "정제를 돌릴 수단이 없다"가 **어디에도 보이지
않는다** — 사람이 손으로 돌려야 하는 배치라는 사실을 아는 사람만 안다. 구조를 만들어 두고 꺼진
이유를 준비 상태 보고가 말하게 하면, 화면에 "이 단계가 있고, 왜 꺼져 있는지"가 남는다.

**실패를 쌓지 않는다.** 예정 실행을 두지 않고 사람이 눌렀을 때만 돈다. 키가 없는 채로 눌리면
첫 작업이 그 사실을 말하고 멈춘다 — 공급자 호출까지 가서 인증 오류로 죽는 것보다, 무엇이
없는지 말하고 끝나는 쪽이 고치는 사람에게 쓸모 있다.

## 수집 회차에 매달지 않는 이유

정제는 비용이 드는 호출이고 **되돌릴 수 없다**(이미 쓴 호출은 돌려받지 못한다). 수집마다 자동으로
돌면 그 비용이 사람의 결정 없이 발생한다. 켤 때가 되면 그 결정을 하고, 그때 수집 회차에 잇는
것도 선택지다 — 지금 그렇게 두면 켜는 순간 의도하지 않은 비용이 난다.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import pendulum
from airflow.sdk import dag, task

# 이유는 `dags/collect_sources.py`의 같은 줄에 있다.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dags._config import ROUND_MARGIN, NotificationConfig, RefinementConfig  # noqa: E402
from scripts.orchestration.containers import ContainerSpec, run_entrypoint  # noqa: E402
from scripts.orchestration.notifications import (  # noqa: E402
    WebhookTarget,
    crash_alert,
    fail_with_alert,
)

#: 경고를 작업 로그로 보낸다. 표준 출력에 적으면 작업 로그의 수준 구분이 사라진다.
logger = logging.getLogger(__name__)

CONFIG = RefinementConfig.from_environment()
ALERT = WebhookTarget(url=NotificationConfig.from_environment().webhook_url)
#: 작업이 **예외로 죽을 때** 보내는 콜백. 판정 작업 안의 알림만으로는 그 경로가 비어 있다.
ON_CRASH = crash_alert(ALERT, logger)
CONTAINER = ContainerSpec(
    image=CONFIG.image,
    memory_limit=CONFIG.memory_limit,
    env_file=CONFIG.env_file,
)


@dag(
    dag_id="refine_activities",
    description="수집한 공고를 구조화한다 — 공급자 키가 없어 꺼져 있다",
    # **예정 실행을 두지 않는다.** 호출이 비용이고 되돌릴 수 없다 — 사람이 눌렀을 때만 돈다.
    schedule=None,
    start_date=pendulum.datetime(2026, 10, 1, tz="UTC"),
    catchup=False,
    is_paused_upon_creation=True,
    max_active_runs=1,
    # 끝나지 않는 회차가 다음 회차를 영원히 막지 않게 스케줄러가 재는 상한을 둔다.
    dagrun_timeout=CONFIG.timeout + ROUND_MARGIN,
    # 작업이 예외로 죽으면 판정이 건너뛰어져 알림이 가지 않는다 — 그 경로를 덮는다.
    default_args={"on_failure_callback": ON_CRASH},
    tags=["refinement"],
)
def refine_activities() -> None:
    """정제 한 회차."""

    # 준비 상태를 묻는 것도 컨테이너다 — 상한을 같은 DAG의 본 작업과 같게 둔다.
    # 더 짧게 잡을 근거(관측값)가 아직 없고, 없는 것보다 느슨한 상한이 낫다:
    # 매달린 작업이 회차 전체를 쥐는 일은 이것으로 끊긴다.
    @task(retries=0, execution_timeout=CONFIG.timeout)
    def check_ready() -> None:
        """돌릴 수 있는 상태인지 먼저 본다.

        공급자 키가 없으면 **여기서 멈춘다.** 호출까지 가서 인증 오류로 죽는 것보다, 무엇이
        없는지 말하고 끝나는 쪽이 고치는 사람에게 쓸모 있다 — 인증 오류는 "키가 틀렸다"와
        "키가 없다"를 가르지 않는다.
        """
        result = run_entrypoint(CONTAINER, CONFIG.readiness_entrypoint)
        reason = (
            ""
            if result.exit_code == 0
            else f"정제를 돌릴 준비가 되지 않았다(종료 코드 {result.exit_code}) — 준비 상태 보고를 볼 것"
        )
        fail_with_alert(ALERT, "정제 준비 안 됨", reason, logger)

    @task(retries=0, execution_timeout=CONFIG.timeout)
    def refine() -> None:
        """정제 배치를 컨테이너 하나로 돌린다.

        재시도를 두지 않는다: 호출은 **이미 쓴 비용**이라 다시 돌리면 그만큼 또 든다. 다시
        돌릴 판단은 사람이 화면에서 한다.
        """
        result = run_entrypoint(CONTAINER, CONFIG.entrypoint)
        reason = "" if result.exit_code == 0 else f"정제가 종료 코드 {result.exit_code}로 끝났다"
        fail_with_alert(ALERT, "정제 실패", reason, logger)

    # 인자를 받지 않는 작업에는 **상위 작업을 인자로 넘기지 않는다** — 넘기면 DAG가 올라가지
    # 않는다(`too many positional arguments`). 순서만 필요할 때는 `>>`로 잇는다.
    check_ready() >> refine()


refine_activities()
