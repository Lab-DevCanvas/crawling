"""
배포가 세운 묶음과 색인 배선이 **같은 묶음에 같은 신원으로** 닿는지 보는 검사를 고정한다.

경로 대조는 이미 있었고 통과했다 — 그런데도 색인 회차 아홉 번이 전부 거절로 끝났다. 검사 밖에
있던 것은 경로가 아니라 **그 경로에 닿는 신원**이었다. 그래서 이 파일은 세 축이 각각 실제로
무엇을 잡는지, 그리고 축이 공회전하지 않는지를 본다.
"""

from __future__ import annotations

import shlex
from dataclasses import replace
from pathlib import Path

import pytest

from scripts.checks.index_parity import (
    DEPLOY_SCRIPT,
    ParityError,
    check_repo,
    deploy_values,
    fence_violations,
    identity_violations,
    index_commands,
    missing_services,
    unit_mismatches,
    value_mismatches,
    wiring_values,
)

CRAWLING_ROOT = Path(__file__).resolve().parents[2]

#: 고치기 **전**에 실제로 나갔던 명령. 사유는 매번 `cd: ... Permission denied` 하나였다.
BROKEN_COMMAND = shlex.split(
    "cd /home/johnhan/rag-pilot && sudo docker compose --env-file .env.rag-gcp "
    "-f docker-compose.rag-gcp.yml -p taco-rag-pilot --profile sync run --rm --no-deps "
    "sync-worker python scripts/run_search_sync.py --once"
)


def _script() -> str:
    return (CRAWLING_ROOT / DEPLOY_SCRIPT).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 저장소의 지금 상태
# ---------------------------------------------------------------------------
def test_the_two_paths_agree_today():
    """지금 통과해야 한다 — 통과하지 않으면 색인 회차가 그 기계에 닿지 못하는 상태다."""
    assert check_repo(CRAWLING_ROOT) == []


def test_the_golden_is_actually_read():
    """읽어내지 못한 값으로 비교하면 양쪽이 비어 같아 **통과한다.**"""
    deploy = deploy_values(_script())

    assert deploy.bundle.directory.startswith("/")
    assert len(deploy.bundle.env_files) >= 2
    assert deploy.privileged is True


def test_an_unreadable_golden_is_refused(tmp_path):
    (tmp_path / "scripts").mkdir()
    (tmp_path / DEPLOY_SCRIPT).write_text("echo 아무것도 없음\n", encoding="utf-8")

    with pytest.raises(ParityError, match="읽어내지 못했다"):
        check_repo(tmp_path)


def test_a_missing_golden_is_refused(tmp_path):
    """골든이 사라졌는데 통과하면, 그 뒤로 이 검사는 아무것도 막지 않는다."""
    with pytest.raises(ParityError, match="읽을 수 없다"):
        check_repo(tmp_path)


# ---------------------------------------------------------------------------
# 값 축 — 집합 같음으로 본다
# ---------------------------------------------------------------------------
def test_an_env_file_missing_on_the_wiring_side_is_caught():
    """한 방향 포함만 보던 때 비밀값 파일 하나가 배선에서 빠진 채 통과했다 — 그 파일이 빠지면
    전수 재색인이 배포와 다른 접속 문자열로 돈다."""
    deploy = deploy_values(_script()).bundle
    dropped = replace(
        deploy, env_files=frozenset(n for n in deploy.env_files if "infisical" not in n)
    )

    mismatches = value_mismatches(deploy, dropped)

    assert any("env_files" in message for message in mismatches)


def test_an_env_file_only_the_wiring_has_is_caught():
    """반대 방향도 막는다 — 배포가 올리지 않는 파일을 색인이 읽으면 그 파일은 비어 있다."""
    deploy = deploy_values(_script()).bundle
    extra = replace(deploy, env_files=frozenset({*deploy.env_files, ".env.없는것"}))

    assert any("env_files" in message for message in value_mismatches(deploy, extra))


@pytest.mark.parametrize("field", ["directory", "compose_file", "compose_project"])
def test_a_drifted_bundle_value_is_caught(field):
    deploy = deploy_values(_script()).bundle
    drifted = replace(deploy, **{field: "/다른/자리"})

    assert any(field in message for message in value_mismatches(deploy, drifted))


def test_a_service_that_does_not_exist_in_the_bundle_is_caught():
    """없는 서비스 이름을 기본값으로 두면 색인이 **배포한 뒤에야** 실패한다."""
    wiring = wiring_values()
    compose = (CRAWLING_ROOT / wiring.bundle.compose_file).read_text(encoding="utf-8")
    broken = replace(wiring, reindex_service="없는서비스")

    assert any("없는서비스" in message for message in missing_services(compose, broken))


def test_an_unreadable_bundle_is_refused():
    with pytest.raises(ParityError, match="공회전"):
        missing_services("", wiring_values())


# ---------------------------------------------------------------------------
# 세 번째 자리 — 그 기계의 감시 유닛
# ---------------------------------------------------------------------------
def test_a_unit_pointing_at_the_old_directory_is_caught():
    """묶음을 옮기면 이 유닛만 옛 자리를 가리킨 채 남는다. 없는 파일은 무시되므로 알림 주소가
    빈 값으로 돌고, 그 기계의 고장을 아무도 받지 못한다."""
    unit = "EnvironmentFile=-/home/누군가/옛자리/.env.rag-gcp\n"

    assert unit_mismatches(unit, "/home/johnhan/rag-pilot")


def test_a_unit_without_any_config_path_is_refused():
    with pytest.raises(ParityError, match="공회전"):
        unit_mismatches("[Service]\n", "/home/johnhan/rag-pilot")


# ---------------------------------------------------------------------------
# 신원 축 — **고치기 전 명령을 실제로 잡는가**
# ---------------------------------------------------------------------------
def test_the_command_that_failed_nine_rounds_is_caught():
    """결함을 주입해 축이 공회전하지 않음을 보인다. 이 명령이 그 기계에서 아홉 회차를 전부
    `cd: Permission denied`로 끝냈다."""
    violations = identity_violations(
        "/home/johnhan/rag-pilot", {"고치기 전": BROKEN_COMMAND}, privileged=True
    )

    assert any("`cd`" in message for message in violations)
    assert any("`sudo` 앞에 있다" in message for message in violations)


def test_todays_commands_pass_the_identity_axis():
    wiring = wiring_values()

    assert (
        identity_violations(wiring.bundle.directory, index_commands(wiring), privileged=True) == []
    )


def test_a_command_without_privilege_is_caught():
    assert identity_violations(
        "/home/johnhan/rag-pilot",
        {"특권 없음": ["docker", "compose", "-f", "/home/johnhan/rag-pilot/c.yml"]},
        privileged=True,
    )


def test_a_command_that_never_names_the_directory_is_caught():
    """상대 경로로 넘기면 부르는 프로세스의 작업 디렉터리에서 풀려 그 자리의 다른 파일로 돈다."""
    assert identity_violations(
        "/home/johnhan/rag-pilot",
        {"상대 경로": ["sudo", "docker", "compose", "-f", "c.yml"]},
        privileged=True,
    )


def test_the_constraint_disappears_when_the_bundle_leaves_another_users_home():
    """묶음을 평범하게 닿을 수 있는 자리로 옮기면 이 제약은 없다 — 남겨 두면 그날 **정상
    작업이 막힌다.**"""
    assert identity_violations("/srv/pilot", {"평범": BROKEN_COMMAND}, privileged=True) == []
    assert (
        identity_violations("/home/johnhan/rag-pilot", {"평범": BROKEN_COMMAND}, privileged=False)
        == []
    )


def test_an_empty_command_set_is_refused():
    with pytest.raises(ParityError, match="공회전"):
        identity_violations("/home/johnhan/rag-pilot", {}, privileged=True)


# ---------------------------------------------------------------------------
# 울타리 축 — 수집에만 있던 보호가 색인에 없었다
# ---------------------------------------------------------------------------
def test_sending_without_the_fence_is_caught():
    """색인이 셸 문자열을 직접 만들어 보냈기 때문에 금지 글자가 섞인 명령이 거절 없이 나갔다."""
    source = "def go(host, inner):\n    return build_remote_command(host, inner)\n"

    violations = fence_violations(source, "")

    assert any("build_remote_command" in message for message in violations)


def test_not_using_any_fenced_route_is_caught():
    violations = fence_violations("def go():\n    return 1\n", "")

    assert any("울타리를 지나는 길" in message for message in violations)


def test_the_one_line_command_must_be_built_inside_the_fence():
    violations = fence_violations(
        "def go(host, argv):\n    return wherever(host, argv)\n",
        "command = shlex.join(argv)\n",
    )

    assert any("한 줄 명령" in message for message in violations)
