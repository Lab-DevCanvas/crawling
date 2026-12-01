"""
전수 색인 DAG — 세대 하나를 처음부터 다시 색인한다. **사람이 눌렀을 때만 돈다.**

**이 파일에는 배선만 둔다.** 실제로 하는 일은 `scripts/orchestration/indexing.py`에, 값은
`dags/_config.py`에 있다.

## 왜 DAG로 두는가 — 값을 정하고 나서 돌린다

이 회차는 작업이 **둘**이다: 이 회차가 쓸 조합·세대를 정하고(`choices`), 그 뒤에 전수 색인을
돌린다(`reindex`). 워커를 다루는 작업은 없다 — 아래 꼬리말에 그 이유가 있다.

**비워 두고 눌러도 된다.** 평범한 쓰임은 "지금 돌고 있는 그대로 다시 만든다"이고, 그때 사람이
그 기계의 조합·세대 이름을 외워 적게 하면 틀린 이름을 적은 회차가 엉뚱한 세대를 만든다. 그래서
회차 설정이 비면 첫 작업이 **그 기계가 지금 쓰는 값을 읽어 채운다.** 설정에 값이 있으면 그 값이
이긴다.

**빈 덮어쓰기는 보내지 않는다.** 조합·세대는 환경 덮어쓰기로 그 기계에 넘어가는데, 빈 값으로
덮으면 그 기계의 설정이 가려지고 가려진 자리에서 배치가 읽는 것은 **코드 기본값**이다 — 운영
세대는 다시 만들어지지 않은 채 이름 없는 세대가 하나 생기고 회차는 초록으로 끝난다. 그래서
첫 작업이 정한 두 값은 **결코 비지 않고**, 그 기계에서 읽지 못해 정할 수 없으면 **거절한다.**
정하는 일과 거절의 조건은 `scripts/orchestration/indexing.py`의 `round_choice`가 소유한다.

정한 값은 XCom으로 넘기고 명령이 그것을 렌더링으로 받는다. 회차 설정을 그대로 렌더링하던 때와
다른 점은 하나다 — 그 자리에 **빈 값이 들어갈 수 없다.**

순서를 뒤집을 수 없게 두는 이유: 전수 색인은 여섯 시간이 걸리고 되돌릴 수 없다. 값을 정하는
일이 뒤에 있으면 이미 돌기 시작한 회차를 멈출 방법이 없다.

겹침은 **저장소 잠금**이 막는다. 전에는 전수 배치가 잠금을 잡지 않아, 둘이 겹치면 전수가 세대
행을 지우고 다시 넣는 사이 증분이 써 넣은 공고가 사라지고 그 공고의 작업은 이미 완료로 마감돼
**다시 색인되지 않았다** — 아무것도 실패하지 않고 검색 결과만 낡는다. 지금은 두 진입점이 같은
잠금을 잡으므로 뒤쪽이 거절된다. 거절은 조용한 덮어쓰기보다 낫지만, 거절당한 전수 색인은
"했다"고 믿기 쉽다 — 그래서 긴 전수 색인을 돌리는 동안에는 변경 색인 DAG를 화면에서 멈추는
쪽이 조용하다.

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
    round_choice,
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

#: 첫 작업이 정한 값을 명령에 끼우는 템플릿 조각. 글자를 두 번 적지 않으려고 여기 둔다.
#:
#: **회차 설정(`params`)을 직접 읽지 않는다.** 그 값은 비어 있을 수 있고, 빈 값이 덮어쓰기로
#: 나가면 그 기계의 설정이 가려져 코드 기본값의 세대를 만든 회차가 초록으로 끝난다. 첫 작업이
#: 내보낸 표에는 그 자리가 **결코 비지 않는다.**
#:
#: **조각 안에서 큰따옴표를 쓴다.** 명령은 울타리를 지나 한 줄로 바뀌면서 작은따옴표로 인용되고,
#: 그 인용은 조각 안의 작은따옴표를 `'"'"'`로 바꿔 **템플릿 식을 깨뜨린다**(렌더링이 그 자리에서
#: 실패하거나 엉뚱한 글자가 남는다). 큰따옴표는 작은따옴표 인용 안에서 그대로 살아남는다.
CHOICE_TASK = "choices"
CHOSEN_VARIANT = f'{{{{ ti.xcom_pull(task_ids="{CHOICE_TASK}")["variant"] }}}}'
CHOSEN_GENERATION = f'{{{{ ti.xcom_pull(task_ids="{CHOICE_TASK}")["generation"] }}}}'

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
    # 회차다.
    #
    # 만들기만 한다. 검색이 어느 세대를 보는지 바꾸는 일은 **사람이** 한다 — 시험용 세대가
    # 만들어지자마자 운영 검색에 서면, 비교하려고 돌린 회차가 운영을 바꿔 버린다.
    #
    # 기본값이 비어 있는 것은 "그 기계가 지금 쓰는 값을 쓴다"는 뜻이다 — 아래 첫 작업이 그
    # 값을 그 기계에서 읽어 채운다. 빈 값이 그대로 덮어쓰기로 나가는 일은 없다.
    params={"variant": "", "generation": ""},
    tags=["indexing"],
)
def reindex_all_dag() -> None:
    """전수 색인 한 회차 — 세대 하나를 처음부터 만든다."""

    @task(task_id=CHOICE_TASK, retries=0)
    def choices() -> dict[str, str]:
        """이 회차가 쓸 조합·세대를 정한다 — **돌리기 전에.**

        회차 설정이 이기고, 비어 있으면 그 기계가 지금 쓰는 값을 읽어 채운다. 정하지 못하면
        거절한다 — 그 자리에서 넘어가면 빈 덮어쓰기가 나가고, 그것이 그 기계의 설정을 가려
        코드 기본값의 세대를 만든다(머리말).

        왜 명령을 만드는 쪽이 아니라 여기서 정하는가: 회차 설정은 렌더링으로 끼워지므로 명령을
        만드는 시점에는 템플릿 글자가 들어 있어 늘 "채워진" 모양이다. 비었는지 아는 자리는
        회차가 시작된 뒤뿐이고, 정하는 일과 거절의 조건은
        `scripts/orchestration/indexing.py`가 소유한다.

        재시도를 두지 않는다: 읽어 오는 값은 10분 뒤에도 같고, 못 읽는 사유(묶음이 없거나
        설정을 읽을 수 없는 상태)도 그 사이에 저절로 낫지 않는다.
        """
        params = get_current_context()["params"]
        chosen = round_choice(
            HOST,
            BATCH,
            variant=str(params.get("variant", "")),
            generation=str(params.get("generation", "")),
        )
        # 무엇으로 돌았는지가 **작업 로그에 남아야** 한다. 비워 두고 누른 회차는 화면만 보면
        # 어느 세대를 다시 만들었는지 알 수 없다.
        logger.info("이 회차가 쓸 조합·세대: %s", chosen)
        return chosen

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
        # 첫 작업이 **정한** 조합·세대를 렌더링으로 끼운다. 회차 설정(`params`)을 그대로
        # 읽지 않는 이유: 그 값은 비어 있을 수 있고, 빈 값이 덮어쓰기로 나가면 그 기계의 설정이
        # 가려져 코드 기본값의 세대를 만든 회차가 초록으로 끝난다. 첫 작업이 내보낸 값은
        # **결코 비지 않는다**(`scripts/orchestration/indexing.py`의 `round_choice`).
        #
        # 이 연산자는 `command`를 템플릿으로 읽으므로(`tests/dags/test_dag_parsing.py`가 그 사실을
        # 고정한다) 회차마다 값이 바뀐다. 템플릿이 아니라면 그 글자가 그대로 셸에 가고, 배치가
        # 모르는 조합 이름을 **거절한다** — 조용히 엉뚱한 세대를 만드는 것보다 그쪽이 낫다.
        # 이 연산자는 한 줄짜리 명령을 받으므로 인자 목록을 **울타리를 지나** 한 줄로 바꾼다
        # (`as_remote_shell`). 템플릿 조각은 울타리의 금지 글자를 갖지 않아 통과하고, 인용이
        # 그 조각을 한 인자로 묶으므로 렌더링 뒤에도 한 인자로 남는다 — 값에 공백이 섞여도
        # 두 인자로 쪼개지지 않는다.
        command=as_remote_shell(
            build_reindex_argv(
                BATCH,
                max_new_chunks=CONFIG.reindex_max_new_chunks,
                batch_limit=CONFIG.reindex_batch_limit,
                variant=CHOSEN_VARIANT,
                generation=CHOSEN_GENERATION,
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
