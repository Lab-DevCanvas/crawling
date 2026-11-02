"""오케스트레이터 진입점의 구성 — 줄인 구성요소가 되살아나면 메모리 여유가 사라진다."""

from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "deploy" / "airflow" / "run-components.sh"


def _commands() -> list[str]:
    return [
        line.strip()
        for line in SCRIPT.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def test_only_the_needed_components_are_started():
    started = sorted(line for line in _commands() if line.startswith("airflow "))

    assert started == [
        "airflow api-server &",
        "airflow dag-processor &",
        "airflow db migrate",
        "airflow scheduler --skip-serve-logs &",
    ]


@pytest.mark.parametrize("component", ["standalone", "triggerer"])
def test_the_removed_components_stay_removed(component):
    assert not any(component in line for line in _commands())


def test_the_worker_pool_stays_small():
    """기본값 32면 수집이 한 번에 하나만 도는데도 작업자를 32개 미리 띄운다."""
    assert "export AIRFLOW__CORE__PARALLELISM=2" in _commands()


def test_one_dead_component_ends_the_container():
    """반쪽만 살아 있으면 화면은 열리는데 회차가 돌지 않는다."""
    assert any(line.startswith("wait -n") for line in _commands())
