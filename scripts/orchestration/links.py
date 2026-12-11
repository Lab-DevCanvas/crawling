"""자동화 보고에 실을 **찾아갈 자리**를 만든다.

역할/범위: 주소 조각(뿌리 주소 + 식별자)을 받아 알림에 들어갈 `Link`를 만든다. 주소를 **읽지
않는다** — 환경을 읽는 자리는 오케스트레이터 쪽은 `dags/_config.py`, 컨테이너 쪽은
`get_settings()` 하나씩이고, 이 모듈은 받은 값만 조립한다.

## 왜 링크가 알림의 일부인가

알림만 보고 "무슨 작업이 무슨 내용으로 진행됐는지" 파악한다는 목표는, 요약으로 끝나지 않는다 —
의심이 들면 **실행 기록 자체**를 봐야 한다. 그 한 걸음이 "주소를 찾아 로그인해서 찾아 들어가기"면
아무도 하지 않고, 그러면 요약이 맞는지 아무도 확인하지 않는다.

## 왜 주소가 없을 때 지우지 않는가

링크가 없는 이유는 둘이다 — 그 작업에 그런 기록이 **없다**(손으로 돌린 회차에는 n8n 실행이 없다),
또는 주소 **설정이 빠졌다**. 조용히 지우면 둘이 같아 보이고, 빠진 설정을 아무도 고치지 않는다.
"""

from __future__ import annotations

from scripts.orchestration.notifications import Link

#: 주소 설정이 비었을 때 알림에 적는 말. 무엇을 넣어야 하는지까지 적는다 — "주소 없음"만으로는
#: 받는 사람이 어디를 고쳐야 할지 모른다.
ABSENT_TEMPLATE = "주소 설정이 비어 있다({key}를 비밀값 저장소에 넣으면 링크가 붙는다)"


def _joined(base: str, path: str) -> str:
    return f"{base.strip().rstrip('/')}/{path.lstrip('/')}" if base.strip() else ""


def airflow_run(base_url: str, *, dag_id: str, run_id: str) -> Link:
    """Airflow의 그 회차 화면."""
    url = (
        _joined(base_url, f"dags/{dag_id}/runs/{run_id}")
        if dag_id and run_id
        else _joined(base_url, f"dags/{dag_id}")
        if dag_id
        else ""
    )
    return Link(
        label="Airflow 회차",
        url=url,
        absent=ABSENT_TEMPLATE.format(key="AIRFLOW_BASE_URL") if not base_url.strip() else "",
    )


def n8n_execution(base_url: str, *, execution_id: str) -> Link:
    """n8n의 그 실행 기록. 손으로 돌린 회차에는 실행이 없으므로 **줄을 쓰지 않는다.**"""
    if not execution_id:
        return Link(label="n8n 실행", url="", absent="")
    return Link(
        label="n8n 실행",
        url=_joined(base_url, f"executions/{execution_id}"),
        absent=ABSENT_TEMPLATE.format(key="N8N_BASE_URL") if not base_url.strip() else "",
    )


def repo_file(base_url: str, *, path: str, revision: str = "") -> Link:
    """저장소의 그 파일. 리비전을 알면 **그때의** 내용으로 간다.
    리비전을 모르면 `HEAD`를 가리킨다 — **그때 돈 코드가 아니라 지금의 코드다.** 발행 회차는
    리비전을 받지 못한다(깨우는 쪽이 배포 리비전을 알지 못한다), 그래서 그 알림의 저장소
    링크는 "지금 이 파일"로 읽어야 한다.
    """
    where = f"tree/{revision}/{path}" if revision else f"tree/HEAD/{path}"
    return Link(
        label="저장소",
        url=_joined(base_url, where),
        absent=ABSENT_TEMPLATE.format(key="REPO_BASE_URL") if not base_url.strip() else "",
    )
