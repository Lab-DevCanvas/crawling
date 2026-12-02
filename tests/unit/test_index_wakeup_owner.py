"""색인을 깨우는 자리가 **하나이고, 그것이 수집 회차에 매달린 DAG인지** 본다.

이 확인을 Airflow 없이 도는 자리에 두는 이유: `tests/dags/`는 오케스트레이터가 깔린 환경에서만
돌고 개발기에서는 건너뛰어진다. 전환의 핵심은 "둘 중 어느 쪽이 깨우는가"이고, 그것을 개발기에서
확인할 수 없으면 바꿔 놓고도 바뀌었는지 모른다.

DAG 쪽의 모양(깨어 있는가, 무엇에 매달렸는가)은 `tests/unit/test_index_dag_contract.py`가 갖는다.
여기서 보는 것은 **배포 쪽**이다 — 배포가 다시 워커를 띄우거나, 남아 있는 것을 내리지 않는 것.
그 둘을 함께 보지 않으면 "DAG는 깼는데 워커도 돈다"가 통과한다.
"""

from __future__ import annotations

from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
RAG_DEPLOY = CRAWLING_ROOT / "scripts" / "gcp_deploy_rag.sh"


def _joined_lines(script: str) -> list[str]:
    """줄 이음(`\\`)을 **먼저 합친** 논리적 한 줄들.

    합치지 않으면 관문을 한 줄 바꿈으로 비켜 갈 수 있다 — `docker compose up -d \\` 다음 줄에
    서비스 이름을 쓰면, 줄 단위로 읽는 검사는 둘을 같은 줄에서 보지 못한다.
    """
    joined: list[str] = []
    buffer = ""
    for line in script.splitlines():
        buffer += line.rstrip()
        if buffer.endswith("\\"):
            buffer = buffer[:-1] + " "
            continue
        joined.append(" ".join(buffer.split()))
        buffer = ""
    if buffer:
        joined.append(" ".join(buffer.split()))
    return joined


def test_the_deploy_does_not_start_the_standing_worker():
    """배포가 다시 띄우면 둘이 같은 큐를 보고 DAG 회차가 매번 실패한다."""
    deploy = RAG_DEPLOY.read_text(encoding="utf-8")

    starts = [line for line in _joined_lines(deploy) if "up -d" in line and "sync-worker" in line]

    assert not starts, f"배포가 상시 워커를 띄운다: {starts}"


def test_the_gate_sees_a_start_split_across_lines():
    """관문이 줄 바꿈으로 비켜지지 않는지 **직접 확인한다.**

    확인하지 않으면 "막고 있다"는 말만 남는다 — 이 저장소에는 결함을 주입해도 통과하던 관문이
    실제로 있었다.
    """
    split = "docker compose up -d \\\n  sync-worker\n"

    assert any("up -d" in line and "sync-worker" in line for line in _joined_lines(split)), (
        "줄 이음을 합치지 않으면 이 꼴이 통과한다"
    )


def test_the_deploy_takes_the_standing_worker_down():
    """띄우지 않는 것만으로는 부족하다 — 전에 띄워 둔 것이 그 기계에 남아 있다."""
    deploy = RAG_DEPLOY.read_text(encoding="utf-8")

    assert "rm -sf sync-worker" in deploy, "남아 있는 상시 워커를 내리지 않는다"


def test_the_daily_embedding_cap_survives_the_switch(monkeypatch):
    """상한은 **상시 워커의 명령줄에 적혀 있던 값**이다 — 워커를 내리면 함께 사라질 수 있다.

    사라지면 비용이 수집량에 비례해 튀고, 그 사실은 청구서에서만 드러난다.

    환경을 비우고 보는 이유: 이 설정은 `Settings`가 아니라 **그 기계의 환경**을 직접 읽는다
    (오케스트레이터에는 `Settings`가 없다). 비우지 않으면 그 변수가 설정된 기계에서는 이 시험이
    **기본값이 아니라 그 기계의 값**을 재게 되고, 기본값이 사라져도 통과한다.
    """
    monkeypatch.delenv("INDEX_MAX_NEW_PER_DAY", raising=False)

    from dags._config import IndexConfig

    assert IndexConfig.from_environment().max_new_per_day == 500
