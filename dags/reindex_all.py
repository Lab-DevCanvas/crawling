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
from airflow.sdk import dag, get_current_context, task

# 이유는 `dags/collect_sources.py`의 같은 줄에 있다.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# 긴 원격 작업 전용 연산자. **평범한 원격 실행과 다른 점**: 작업을 분리(detached)해 띄우고
# 감시를 triggerer에 넘기므로 여섯 시간이 걸려도 워커 자리를 붙들지 않고, 오케스트레이터가
# 죽었다 살아나도 종료코드 파일로 다시 붙는다.
from airflow.providers.ssh.operators.ssh_remote_job import (  # noqa: E402
    SSHRemoteJobOperator,
)

from dags._config import ROUND_MARGIN, IndexConfig, NotificationConfig  # noqa: E402
from scripts.orchestration.indexing import (  # noqa: E402
    ComposeTarget,
    RemoteHost,
    build_reindex_argv,
    round_choice_refusal,
)
from scripts.orchestration.notifications import (  # noqa: E402
    WebhookTarget,
    crash_alert,
)
from scripts.orchestration.remote import as_remote_shell  # noqa: E402

#: 경고를 작업 로그로 보낸다. 표준 출력에 적으면 작업 로그의 수준 구분이 사라진다.
logger = logging.getLogger(__name__)

CONFIG = IndexConfig.from_environment()
ALERT = WebhookTarget(url=NotificationConfig.from_environment().webhook_url)
#: 작업이 **예외로 죽을 때** 보내는 콜백. 판정 작업 안의 알림만으로는 그 경로가 비어 있다.
ON_CRASH = crash_alert(ALERT, logger)
HOST = RemoteHost(project=CONFIG.project, zone=CONFIG.zone, name=CONFIG.vm_name)

#: 전수 색인을 돌릴 대상 — **그 일을 위해 만들어진 서비스**다(메모리 상한과 원장 접속 기본값이
#: 그 일에 맞춰져 있다). 증분 색인이 쓰는 서비스와 다르다.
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
    # 끝나지 않는 회차가 다음 회차를 영원히 막지 않게 스케줄러가 재는 상한을 둔다.
    dagrun_timeout=CONFIG.reindex_timeout + ROUND_MARGIN,
    # 작업이 예외로 죽으면 판정이 건너뛰어져 알림이 가지 않는다 — 그 경로를 덮는다.
    default_args={"on_failure_callback": ON_CRASH},
    # **회차마다 받는 값.** 자르는 방식이 다른 조합은 벡터가 달라 같은 세대에 섞을 수 없다 —
    # 그런 조합을 시험하려면 그 조합으로 만든 **새 세대**가 필요하고, 그것을 만드는 일이 이
    # 회차다. 비워 두면 그 기계의 설정(운영 세대)을 그대로 다시 만든다.
    #
    # 만들기만 한다. 검색이 어느 세대를 보는지 바꾸는 일은 **사람이** 한다 — 시험용 세대가
    # 만들어지자마자 운영 검색에 서면, 비교하려고 돌린 회차가 운영을 바꿔 버린다.
    #
    # 기본값이 비어 있는 것은 "그 기계의 설정을 쓴다"는 뜻이 **아니다.** 값은 렌더링으로
    # 끼우므로 명령을 만드는 시점에는 비었는지 알 수 없고, 비운 채로 돌리면 그 기계의 세대
    # 이름을 빈 값으로 덮는다 — 그래서 아래 첫 작업이 빈 값을 거절한다.
    params={"variant": "", "generation": ""},
    tags=["indexing"],
)
def reindex_all_dag() -> None:
    """전수 색인 한 회차 — 세대 하나를 처음부터 만든다."""

    @task(task_id="choices", retries=0)
    def choices() -> None:
        """회차가 고른 조합·세대가 비어 있지 않은지 본다 — **돌리기 전에** 거절한다.

        왜 명령을 만드는 쪽이 아니라 여기서 보는가: 그 값은 렌더링으로 끼워지므로 명령을 만드는
        시점에는 템플릿 글자가 들어 있어 늘 "채워진" 모양이다. 비었는지 아는 자리는 회차가
        시작된 뒤뿐이고, 판정 자체는 `scripts/orchestration/indexing.py`가 소유한다.
        """
        params = get_current_context()["params"]
        refusal = round_choice_refusal(
            str(params.get("variant", "")), str(params.get("generation", ""))
        )
        if refusal:
            raise ValueError(refusal)

    # 전수 색인은 **연산자가 돌린다.**
    #
    # 직접 돌리던 때와 달라지는 것:
    #   - 여섯 시간 동안 **워커 자리를 붙들지 않는다**(감시를 triggerer가 맡는다).
    #   - 오케스트레이터가 중간에 죽어도 원격 작업은 분리돼 돌고, 되살아난 뒤 **다시 붙는다** —
    #     전에는 그 작업이 아무도 보지 않는 채로 계속 돌았다.
    #   - 실패를 결과로 감싸지 않고 **그 자리에서 빨간불**이 된다. 그래서 따로 판정하는 작업이
    #     필요 없다.
    reindex = SSHRemoteJobOperator(
        task_id="reindex",
        ssh_conn_id=CONFIG.ssh_conn_id,
        # 회차가 고른 조합·세대를 **렌더링으로** 끼운다. 이 연산자는 `command`를 템플릿으로
        # 읽으므로(`tests/dags/test_dag_parsing.py`가 그 사실을 고정한다) 회차마다 값이 바뀐다.
        # 템플릿이 아니라면 그 글자가 그대로 셸에 가고, 배치가 모르는 조합 이름을 **거절한다** —
        # 조용히 엉뚱한 세대를 만드는 것보다 그쪽이 낫다.
        # 이 연산자는 한 줄짜리 명령을 받으므로 인자 목록을 **울타리를 지나** 한 줄로 바꾼다
        # (`as_remote_shell`). 템플릿 조각은 울타리의 금지 글자를 갖지 않아 통과하고, 인용이
        # 그 조각을 한 인자로 묶으므로 렌더링 뒤에도 한 인자로 남는다 — 값에 공백이 섞여도
        # 두 인자로 쪼개지지 않는다.
        command=as_remote_shell(
            build_reindex_argv(
                BATCH,
                max_new_chunks=CONFIG.reindex_max_new_chunks,
                batch_limit=CONFIG.reindex_batch_limit,
                variant="{{ params.variant }}",
                generation="{{ params.generation }}",
            )
        ),
        # 제한 시간을 **여기 한 곳**에만 둔다. 작업 쪽과 연산자 쪽에 각각 두면 같은 것에 숫자가
        # 둘이 되고, 한쪽만 올린 날 더 작은 쪽이 조용히 이긴다.
        timeout=int(CONFIG.reindex_timeout.total_seconds()),
        # 문서가 명시를 권한다 — 자동 판별은 원격 셸이 달라지는 날 어긋난다.
        remote_os="posix",
        # 성공한 회차의 작업 폴더만 치운다. 실패한 회차는 남겨 둬야 사람이 들여다볼 수 있다.
        cleanup="on_success",
        retries=0,
    )

    # 거절을 **앞에** 둔다. 뒤에 두면 이미 돌기 시작한 전수 색인을 되돌릴 수 없다.
    choices() >> reindex

    # 상시 워커를 다루는 작업은 없다. 전에는 **멈추고 다시 켜는** 작업이 앞뒤에 있었는데, 색인을
    # 깨우는 자리가 수집 회차 DAG로 옮겨져 그 워커가 더 이상 없다. 그대로 뒀다면 이 회차가
    # 끝날 때마다 워커를 **되살려** 다음 배포가 되돌리는 상태를 만들었다.
    #
    # 겹침은 저장소 잠금이 막는다 — 변경 색인 회차와 이 회차가 같은 세대를 함께 건드리면 뒤에
    # 온 쪽이 거절된다. 그 회차는 빨간불이 되지만 데이터는 지켜진다. 긴 전수 색인을 돌리는
    # 동안에는 변경 색인 DAG를 화면에서 멈추는 쪽이 조용하다.


reindex_all_dag()
