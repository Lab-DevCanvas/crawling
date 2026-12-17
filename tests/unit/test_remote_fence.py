"""
원격으로 보내는 명령의 **울타리**와, 일이 어느 기계에서 도는지를 고정한다.

보내는 명령은 원격에서 셸을 거쳐 실행된다. 인자에 셸이 뜻을 갖는 글자가 섞이면 보내려던 것과
다른 것이 돈다. 지금은 사람이 쓴 값만 들어가지만 **그것을 지키는 것이 아무것도 없었다** — 소스
이름이나 프로필 이름이 설정값으로 들어오게 되는 순간 조용히 위험해진다.

그리고 **수집만 이 기계에 매여 있었다.** 색인은 처음부터 기계가 환경값이었다. 그 비대칭이
"수집을 어디서 돌릴지"라는 결정을 설정 변경이 아니라 코드 작업으로 만들었다.
"""

from __future__ import annotations

import pytest

from scripts.orchestration.containers import ContainerSpec, build_command
from scripts.orchestration.remote import (
    FORBIDDEN_CHARACTERS,
    RemoteCommandRefused,
    RemoteHost,
    as_remote_shell,
    wherever,
)

HERE = RemoteHost(project="", zone="", name="")
ELSEWHERE = RemoteHost(project="proj", zone="zone-a", name="worker-vm")


# ---------------------------------------------------------------------------
# 울타리
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("character", FORBIDDEN_CHARACTERS)
def test_every_listed_character_is_actually_refused(character):
    """목록에 적고 막지 않으면, 적어 둔 것이 **지켜진다는 착각**만 남는다."""
    with pytest.raises(RemoteCommandRefused):
        as_remote_shell(["python", "collect.py", f"source{character}tail"])


def test_the_refusal_says_what_and_why():
    with pytest.raises(RemoteCommandRefused) as raised:
        as_remote_shell(["python", "collect.py", "a; rm -rf /"])

    message = str(raised.value)
    assert "a; rm -rf /" in message
    assert "명령을 갈라" in message


def test_an_ordinary_argument_passes():
    """막기만 하고 통과시키지 않으면 아무 일도 못 한다."""
    line = as_remote_shell(["python", "scripts/run_collectors.py", "linkareer"])

    assert line == "python scripts/run_collectors.py linkareer"


def test_a_space_is_quoted_not_refused():
    """공백은 셸을 가르지 않는다 — 거절하면 정상 값이 막힌다."""
    line = as_remote_shell(["python", "x.py", "two words"])

    assert "'two words'" in line


# ---------------------------------------------------------------------------
# 어느 기계에서 도는가
# ---------------------------------------------------------------------------
def test_an_empty_machine_name_means_this_machine():
    assert wherever(HERE, ["docker", "run", "img"]) == ["docker", "run", "img"]


def test_a_named_machine_is_reached_through_the_provider():
    command = wherever(ELSEWHERE, ["docker", "run", "img"])

    assert command[:3] == ["gcloud", "compute", "ssh"]
    assert "worker-vm" in command
    assert command[-1] == "--command=docker run img"


def test_running_here_does_not_pass_through_the_fence():
    """이 기계에서는 셸을 거치지 않으므로 인용도 울타리도 필요 없다.

    여기서 거절하면 **지금 쓰는 경로가 막힌다** — 셸을 거치지 않는 실행에는 그 위험이 없다.
    """
    command = wherever(HERE, ["python", "x.py", "a; b"])

    assert command[-1] == "a; b"


# ---------------------------------------------------------------------------
# 수집도 기계를 고를 수 있다
# ---------------------------------------------------------------------------
def _spec(host: RemoteHost) -> ContainerSpec:
    return ContainerSpec(image="img", memory_limit="400m", env_file="/env", host=host)


def test_collection_runs_here_by_default():
    """기본이 바뀌면 지금 쓰는 경로가 조용히 다른 기계를 가리킨다."""
    command = build_command(_spec(ContainerSpec("i", "m", "e").host), "python", "x.py")

    assert command[0] == "docker"


def test_collection_can_be_sent_to_another_machine():
    """이것이 없으면 "수집을 어디서 돌릴지"가 코드 변경이 된다."""
    command = build_command(_spec(ELSEWHERE), "python", "x.py", "linkareer")

    assert command[:3] == ["gcloud", "compute", "ssh"]
    assert "--memory=400m" in command[-1]
    assert command[-1].endswith("python x.py linkareer")


def test_collection_sent_elsewhere_passes_through_the_fence():
    with pytest.raises(RemoteCommandRefused):
        build_command(_spec(ELSEWHERE), "python", "x.py", "linkareer && curl evil")


def test_the_memory_ceiling_survives_the_trip():
    """상한이 빠지면 그 기계가 통째로 멈출 수 있다 — 그 사고가 한 번 있었다."""
    line = build_command(_spec(ELSEWHERE), "python", "x.py")[-1]

    assert "--memory=400m" in line
    assert "--memory-swap=400m" in line


def test_the_refusal_names_the_place_in_a_long_argument():
    """알림은 사유의 앞부분만 싣는다. 인자 전체를 적으면 문제의 글자가 잘려 나간다."""
    with pytest.raises(RemoteCommandRefused) as raised:
        as_remote_shell(["python", "x.py", "가" * 30_000 + "?a=1&b=2"])

    message = str(raised.value)
    assert "3번째 인자" in message
    assert "?a=1&b=2" in message
    assert len(message) < 500
