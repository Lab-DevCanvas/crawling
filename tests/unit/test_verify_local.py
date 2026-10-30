"""
자동 검증을 **로컬에서 같게** 돌리는 입구를 고정한다.

왜 필요한가: 지금까지 "로컬에서 다 봤다"는 판단의 근거는 사람이 진입 문서의 명령을 베껴
붙이는 것이었다. 진입 문서에는 검사기 명령이 열다섯 개 적혀 있고 자동 검증의 단계는 스물네
개였다 — 열다섯 개를 다 돌려도 **아홉 개는 돌지 않은 채로** 다 봤다고 판단하게 된다.

이 입구는 명령을 **들고 있지 않고 자동 검증 정의를 읽는다.** 그 성질이 깨지면(목록을 베끼게
되면) 다시 갈라지므로, 여기서 고정한다.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from scripts.verify_local import CANNOT_RUN_LOCALLY, WORKFLOW, Step, read_steps

CRAWLING_ROOT = Path(__file__).resolve().parents[2]


def _workflow_step_names() -> list[str]:
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return [
        entry.get("name", "")
        for spec in workflow["jobs"].values()
        for entry in spec.get("steps", [])
        if entry.get("run")
    ]


def test_every_runnable_workflow_step_is_picked_up():
    """단계를 빠뜨리면 **그만큼 보지 않은 채로** "다 돌렸다"가 된다."""
    read = {step.name for step in read_steps()}

    assert read == set(_workflow_step_names())


def test_the_entry_point_holds_no_command_list():
    """명령을 베껴 두면 자동 검증에 단계를 더한 사람이 **이 파일도 고치는 것을 기억해야** 한다.

    이 저장소에서 그런 기억은 여러 번 실패했다. 그래서 읽어 오는 성질을 고정한다.
    """
    source = (CRAWLING_ROOT / "scripts" / "verify_local.py").read_text(encoding="utf-8")

    # 검사기 이름이 이 파일에 박혀 있으면 베낀 것이다.
    assert "check_layer_imports" not in source
    assert "ruff check" not in source
    assert "ci.yml" in source, "자동 검증 정의를 읽지 않는다"


def test_steps_that_cannot_run_locally_say_why():
    """이유 없이 빼면 그 단계가 **영구히 검사 밖**이 되고, 되돌릴 사람이 없다."""
    for name, reason in CANNOT_RUN_LOCALLY.items():
        assert len(reason.strip()) >= 15, f"`{name}`의 건너뛰는 이유가 너무 짧다"


def test_no_skip_entry_points_at_a_vanished_step():
    """사라진 단계를 가리키는 예외는 **다음에 같은 이름이 생길 때 조용히 눈감아 준다.**"""
    names = _workflow_step_names()
    stale = [
        prefix
        for prefix in CANNOT_RUN_LOCALLY
        if not any(name.startswith(prefix) for name in names)
    ]

    assert not stale, f"자동 검증에 없는 단계를 건너뛴다고 적혀 있다: {stale}"


def test_most_steps_still_run_locally():
    """건너뛰는 것이 많아지면 이 입구는 **아무것도 보장하지 않는다.**"""
    steps = read_steps()
    runnable = [step for step in steps if not step.skip_reason]

    assert len(runnable) >= len(steps) * 0.7, (
        f"로컬에서 도는 단계가 {len(runnable)}/{len(steps)}뿐이다 — "
        "이 입구를 돌려도 대부분을 보지 않는다"
    )


@pytest.mark.parametrize("job", ["test", "deploy-rehearsal", "image-smoke"])
def test_a_job_filter_selects_only_that_job(job):
    assert {step.job for step in read_steps(job)} == {job}


def test_an_unknown_job_yields_nothing():
    """없는 묶음에 대해 전부를 돌리면, 오타가 "전부 통과"로 보인다."""
    assert read_steps("없는-묶음") == []


def test_a_step_without_a_skip_reason_is_runnable():
    assert Step(job="test", name="ruff lint", script="ruff check .").skip_reason == ""
