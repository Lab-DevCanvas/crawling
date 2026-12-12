"""배포가 **기계의 디스크를 지키는지** 본다 — 보관 정책과 사후 확인이 세 기계에 다 걸렸는가.

## 왜 이 파일이 필요한가

2026-12-12 오케스트레이터 기계가 84%였다. 보관 설정은 journal을 묶고 있었지만 journald가 같은
줄을 syslog로도 넘겨, 그 상한 **밖에서** 두 번째 사본이 310M까지 자랐다. 그리고 지난 릴리스가
서른두 벌 남아 있었다. 둘 다 "조용히 쌓이는 것"이고, 디스크가 차면 배포는 빌드 중에 실패한다 —
그 실패는 원인을 '빌드'로 보이게 해 디스크를 의심하지 않게 만든다.

그래서 **값이 아니라 배선을 지킨다**: 세 배포가 보관 정책을 올리는지, 끝나고 디스크를 읽는지,
그리고 두 번째 사본이 다시 생길 수 없는지. 지워도 아무것도 깨지지 않는 종류의 줄들이라 사람의
기억으로는 남지 않는다.
"""

from __future__ import annotations

import pytest

from dags._config import REPO_ROOT

READY = REPO_ROOT / "scripts" / "gcp_vm_ready.sh"
DEPLOYS = (
    REPO_ROOT / "scripts" / "gcp_deploy.sh",
    REPO_ROOT / "scripts" / "gcp_deploy_airflow.sh",
    REPO_ROOT / "scripts" / "gcp_deploy_rag.sh",
)


def _text(path) -> str:
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize("script", DEPLOYS, ids=lambda path: path.name)
def test_every_deploy_applies_the_retention_policy(script) -> None:
    body = _text(script)
    assert "gcp_vm_ready.sh" in body, "보관 정책을 소유한 파일을 읽지 않는다"
    assert "LOG_RETENTION_REMOTE_COMMAND" in body, "보관 정책을 기계에 올리지 않는다"


@pytest.mark.parametrize("script", DEPLOYS, ids=lambda path: path.name)
def test_every_deploy_reads_the_disk_when_it_is_done(script) -> None:
    assert "require_disk_headroom" in _text(script), (
        "배포가 끝나고 디스크를 읽지 않는다 — 가득 차는 것을 다음 배포의 빌드 실패로만 알게 된다"
    )


def test_the_retention_policy_caps_the_journal_and_keeps_a_second_copy_from_growing() -> (
    None
):
    policy = _text(READY)
    assert "SystemMaxUse=" in policy, "journal 크기 상한이 없다"
    assert "MaxRetentionSec=" in policy, "journal 보관 기간이 없다"
    # 이것이 2026-12-12에 디스크를 채운 바로 그 구멍이다: 상한 밖의 두 번째 사본.
    assert "ForwardToSyslog=no" in policy, (
        "journald가 같은 줄을 syslog로도 넘기면 상한 밖에서 사본이 자란다"
    )


def test_the_orchestrator_deploy_keeps_only_a_few_past_releases() -> None:
    body = _text(REPO_ROOT / "scripts" / "gcp_deploy_airflow.sh")
    assert "releases/*/" in body and "rm -rf" in body, (
        "지난 릴리스를 정리하지 않는다 — 배포마다 쌓인다"
    )
