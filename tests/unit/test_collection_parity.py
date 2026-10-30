"""
수집 경로 둘이 **같은 것을 실행하는지** 보는 검사를 고정한다.

전환 뒤에 "수집 결과가 전과 같다"를 말할 근거가 필요하다. 수집 대상 사이트의 내용은 계속
바뀌므로 오늘 cron으로 돌린 것과 오늘 DAG로 돌린 것을 비교하면, 차이가 생겼을 때 **그것이 우리
변경 때문인지 사이트 변경 때문인지 가릴 수 없다.**

두 경로는 수집을 직접 하지 않고 같은 이미지의 같은 진입점을 컨테이너로 띄운다. 그래서 비교할
것은 **그 명령이 같은가**이고, 그것이 실제 위험 지점이다 — 상한이 빠지거나, 스왑 차단이
사라지거나, 다른 환경파일을 보거나, 진입점이 달라지는 것.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.checks.collection_parity import (
    SHELL_SCRIPT,
    ParityError,
    check_repo,
    default_mismatches,
    shell_command,
    shell_defaults,
    wiring_command,
    wiring_defaults,
)

CRAWLING_ROOT = Path(__file__).resolve().parents[2]


def _script() -> str:
    return (CRAWLING_ROOT / SHELL_SCRIPT).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 저장소의 지금 상태
# ---------------------------------------------------------------------------
def test_the_two_paths_run_the_same_command_today():
    """지금 통과해야 한다 — 통과하지 않으면 전환의 전제가 이미 깨져 있다."""
    assert check_repo(CRAWLING_ROOT) == []


def test_the_comparison_is_not_trivially_empty():
    """비교할 것이 없으면 이 검사는 아무것도 막지 않는다.

    토큰 목록이 비거나 너무 짧으면 셸을 읽어내지 못한 것이고, 그 상태에서도 두 쪽이 같아
    **통과한다.** 그래서 읽어낸 것이 실제 명령 모양인지 확인한다.
    """
    command = shell_command(_script())

    assert command[:2] == ["docker", "run"]
    assert command[-2:] == ["scripts/run_collectors.py", "linkareer"]
    assert len(command) >= 10


def test_the_shell_defaults_are_read():
    defaults = shell_defaults(_script())

    assert set(defaults) >= {"IMAGE_NAME", "ENV_FILE", "COLLECTOR_MEMORY_LIMIT"}


# ---------------------------------------------------------------------------
# 모양 축 — 인자가 빠지거나 더해지는 것
# ---------------------------------------------------------------------------
def test_the_memory_guards_are_in_both_commands():
    """상한과 스왑 차단은 **기계가 통째로 멈춘 사고의 결과물**이다. 한쪽에서 빠지면 그 사고의
    조건이 돌아온다."""
    for command in (shell_command(_script()), wiring_command(_script())):
        assert any(token.startswith("--memory=") for token in command)
        assert any(token.startswith("--memory-swap=") for token in command)


def test_a_dropped_argument_in_the_shell_is_reported(tmp_path):
    script = _script().replace('  --memory-swap="$COLLECTOR_MEMORY_LIMIT"\n', "")
    (tmp_path / "cron").mkdir()
    (tmp_path / SHELL_SCRIPT).write_text(script, encoding="utf-8")

    violations = check_repo(tmp_path)

    assert any("다른 명령을 만든다" in violation for violation in violations)


def test_an_unreadable_shell_is_refused(tmp_path):
    """읽어내지 못한 것을 "같다"로 넘기면 검사가 조용히 꺼진다."""
    (tmp_path / "cron").mkdir()
    (tmp_path / SHELL_SCRIPT).write_text("echo 아무것도 없음\n", encoding="utf-8")

    with pytest.raises(ParityError, match="찾지 못했다"):
        check_repo(tmp_path)


# ---------------------------------------------------------------------------
# 값 축 — 값이 함께 흘러가는 것
# ---------------------------------------------------------------------------
def test_the_value_axis_catches_drift_the_shape_axis_cannot():
    """모양 비교는 셸의 값을 받아 쓰므로 **값이 함께 흘러가면 통과한다.**

    실제로 셸의 이미지 이름을 바꿔 봤는데 통과했고, 그래서 이 축을 더했다.
    """
    drifted = dict(wiring_defaults(), image="다른이미지")

    mismatches = default_mismatches(_script(), drifted)

    assert len(mismatches) == 1
    assert "IMAGE_NAME" in mismatches[0]


def test_the_memory_limit_default_must_agree():
    drifted = dict(wiring_defaults(), memory_limit="40g")

    assert any("COLLECTOR_MEMORY_LIMIT" in m for m in default_mismatches(_script(), drifted))


def test_only_the_last_part_of_the_env_path_is_compared():
    """배선은 절대 경로로 만들고 셸은 상대 경로를 쓴다 — 가리키는 파일은 같다."""
    absolute = dict(wiring_defaults(), env_file="/어딘가/깊은/곳/.env")

    assert default_mismatches(_script(), absolute) == []


def test_a_different_env_file_name_is_reported():
    """같은 이름이 아니면 **다른 파일을 보는 것**이고, 그러면 다른 저장소에 수집한다."""
    other = dict(wiring_defaults(), env_file="/어딘가/.env.other")

    assert any("ENV_FILE" in m for m in default_mismatches(_script(), other))


def test_a_value_missing_on_either_side_is_reported():
    """한쪽에서 읽지 못한 것을 "같다"로 넘기면 그 값은 비교 대상에서 조용히 빠진다."""
    assert any("읽지 못했다" in m for m in default_mismatches(_script(), {}))


# ---------------------------------------------------------------------------
# 전환이 끝난 뒤
# ---------------------------------------------------------------------------
def test_without_the_shell_there_is_no_constraint(tmp_path):
    """셸을 지운 뒤에도 제약이 남으면 전환이 끝나지 않는다."""
    assert check_repo(tmp_path) == []
