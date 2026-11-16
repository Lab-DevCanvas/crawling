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

import pytest

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
RAG_DEPLOY = CRAWLING_ROOT / "scripts" / "gcp_deploy_rag.sh"


def test_the_deploy_does_not_start_the_standing_worker():
    """배포가 다시 띄우면 둘이 같은 큐를 보고 DAG 회차가 매번 실패한다."""
    deploy = RAG_DEPLOY.read_text(encoding="utf-8")

    starts = [
        line.strip() for line in deploy.splitlines() if "up -d" in line and "sync-worker" in line
    ]

    assert not starts, f"배포가 상시 워커를 띄운다: {starts}"


def test_the_deploy_takes_the_standing_worker_down():
    """띄우지 않는 것만으로는 부족하다 — 전에 띄워 둔 것이 그 기계에 남아 있다."""
    deploy = RAG_DEPLOY.read_text(encoding="utf-8")

    assert "rm -sf sync-worker" in deploy, "남아 있는 상시 워커를 내리지 않는다"


@pytest.mark.parametrize("value", [500])
def test_the_daily_embedding_cap_survives_the_switch(value):
    """상한은 **상시 워커의 명령줄에 적혀 있던 값**이다 — 워커를 내리면 함께 사라질 수 있다.

    사라지면 비용이 수집량에 비례해 튀고, 그 사실은 청구서에서만 드러난다.
    """
    from dags._config import IndexConfig

    assert IndexConfig.from_environment().max_new_per_day == value
