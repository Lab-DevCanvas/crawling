"""
워크플로가 **언제 돌고, 무엇과 겹치지 않는지** 고정한다.

이 저장소의 자동화는 네 갈래로 돈다. 그 사이의 순서는 어느 파일에도 모여 있지 않고 각 파일의
방아쇠와 묶음 이름으로만 표현된다 — **한쪽만 고쳐도 아무것도 실패하지 않는다.** 실제로 살아 있는
서버를 검증하는 워크플로가 배포와 같은 묶음에 없어서, 둘이 겹칠 수 있는 상태였다.

겹치면 결과는 둘 중 하나다: 교체 중이라 응답이 없어 **없는 고장을 알리며 이슈를 열거나**, 교체
전이라 옛 컨테이너가 응답해 **초록을 준다.** 어느 쪽도 검증이 아니다.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_DIR = CRAWLING_ROOT / ".github" / "workflows"

#: 관문 워크플로의 이름. 배포는 이것이 성공했을 때만 돈다.
GATE = "CI"

#: 배포와 **같은 묶음에 있어야** 하는 워크플로들 — 살아 있는 서버를 건드리거나 읽는 것들.
#: 살아 있는 서버를 건드리는 워크플로. 비밀값 갱신도 여기 든다 — 배포가 환경파일을 쓰는 중에
#: 같은 파일을 쓰면 그 기계의 환경파일이 두 실행의 반쪽이 섞인 상태가 될 수 있다.
SERIALIZED_WITH_DEPLOY = ("deploy-gcp.yml", "server-verify.yml", "secrets-refresh.yml")


def _workflow(name: str) -> dict:
    path = WORKFLOW_DIR / name
    assert path.is_file(), f"{name}이 없다 — 이 확인이 공회전한다"
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    # `on:`은 YAML에서 참으로 읽힌다.
    loaded["triggers"] = loaded.get(True, loaded.get("on"))
    return loaded


def test_the_deploy_waits_for_the_gate():
    """관문이 깨진 커밋이 서버에 올라가면 안 된다."""
    deploy = _workflow("deploy-gcp.yml")
    trigger = deploy["triggers"]["workflow_run"]

    assert trigger["workflows"] == [GATE]
    assert trigger["branches"] == ["main"]


def test_the_deploy_runs_only_when_the_gate_passed():
    """`completed`는 실패도 포함한다 — 성공을 따로 요구하지 않으면 깨진 커밋이 배포된다."""
    source = (WORKFLOW_DIR / "deploy-gcp.yml").read_text(encoding="utf-8")

    assert "workflow_run.conclusion == 'success'" in source


def test_a_deploy_started_by_hand_still_needs_a_passed_gate():
    """키만 바꾼 뒤 다시 띄우는 길이 관문을 우회하는 길이 되면 안 된다."""
    deploy = _workflow("deploy-gcp.yml")
    job = deploy["jobs"]["deploy"]
    first = job["steps"][0]

    assert "workflow_dispatch" in deploy["triggers"]
    assert "github.ref == 'refs/heads/main'" in job["if"]
    assert first["if"] == "github.event_name == 'workflow_dispatch'"
    assert "workflows/ci.yml/runs?head_sha=$GITHUB_SHA&status=success" in first["run"]
    assert "exit 1" in first["run"]
    assert deploy["permissions"]["actions"] == "read"


@pytest.mark.parametrize("name", SERIALIZED_WITH_DEPLOY)
def test_everything_that_touches_the_live_server_shares_one_group(name):
    """묶음 이름이 다르면 **둘은 서로를 모른 채 함께 돈다.**"""
    workflow = _workflow(name)
    concurrency = workflow.get("concurrency")

    assert concurrency, f"{name}에 묶음이 없다 — 배포와 겹칠 수 있다"
    assert concurrency["group"] == "deploy-gcp", (
        f"{name}의 묶음이 배포와 다르다 — 겹침을 막지 못한다"
    )


@pytest.mark.parametrize("name", SERIALIZED_WITH_DEPLOY)
def test_a_queued_run_is_not_cancelled(name):
    """취소하면 배포가 중간에 끊기거나 검증이 사라진다 — 둘 다 조용한 실패다."""
    workflow = _workflow(name)

    assert workflow["concurrency"]["cancel-in-progress"] is False


def test_the_verification_also_runs_right_after_a_deploy():
    """시계에만 맡기면 **방금 올린 것**이 실제로 서 있는지 최대 하루 뒤에 알게 된다."""
    verify = _workflow("server-verify.yml")
    trigger = verify["triggers"].get("workflow_run")

    assert trigger, "배포 뒤에 돌지 않는다"
    deploy_name = yaml.safe_load((WORKFLOW_DIR / "deploy-gcp.yml").read_text(encoding="utf-8"))[
        "name"
    ]
    assert trigger["workflows"] == [deploy_name], (
        "가리키는 워크플로 이름이 배포의 실제 이름과 다르다 — 영원히 켜지지 않는 방아쇠다"
    )


def test_a_recovered_server_closes_its_issue():
    """열린 채 남으면 다음 고장이 새 이슈가 아니라 이미 고쳐진 이슈의 댓글로 묻힌다."""
    steps = [
        step for job in _workflow("server-verify.yml")["jobs"].values() for step in job["steps"]
    ]
    closing = next(step for step in steps if 'state: "closed"' in str(step.get("with", {})))
    opening = next(step for step in steps if "issues.create({" in str(step.get("with", {})))

    assert closing["if"] == "success()"
    assert opening["if"] == "failure()"
    assert "server-verify-failure" in closing["with"]["script"]


def test_one_commit_gets_one_verdict():
    """한 커밋에 CI 판정은 **하나다.**

    전에는 `push`가 모든 가지를 보아서, PR이 열린 가지의 커밋마다 판정이 둘이었다. 같은
    검사 이름이 한쪽에서 초록, 다른 쪽에서 빨강으로 보이면 "전부 통과했는가"에 사람도
    기계도 답할 수 없다 — 실제로 커밋 `71b717c`에서 그 상태가 되었다. 비용이 두 배인 것은
    그다음 문제다(비공개 저장소라 분이 과금된다).

    가지의 커밋은 `pull_request`가 본다. 아직 PR을 열지 않은 가지는 검사받지 않지만, PR을
    여는 순간 한꺼번에 검사받고 PR 없이는 `main`에 닿을 길이 없다.
    """
    ci = _workflow("ci.yml")

    assert ci["triggers"]["push"]["branches"] == ["main"]
    assert "pull_request" in ci["triggers"], (
        "PR의 합친 결과를 보지 않으면 가지의 커밋은 아무 검사도 받지 않는다"
    )


def test_ci_does_not_throw_away_the_run_that_deploys():
    """`main`의 실행은 버리지 않는다 — 그 성공이 배포를 깨운다.

    버린 실행은 **배포가 일어나지 않은 상태**를 만들고, 아무것도 실패하지 않았으므로 그것을
    말해 주는 알림이 없다. 서버만 옛 코드로 서 있게 된다.
    """
    group = _workflow("ci.yml")["concurrency"]

    assert "github.ref" in group["group"], "갈라 두지 않으면 다른 가지끼리 서로를 버린다"
    assert "refs/heads/main" in str(group["cancel-in-progress"])
