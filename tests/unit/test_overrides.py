"""
오케스트레이터가 **겹쳐 쓸 수 있는 값의 경계**를 고정한다.

이 저장소의 설정은 서버가 비밀값 저장소에서 받아 반영한다. 오케스트레이터는 그 값을 들고 있지
않고, 들고 있어서도 안 된다 — 들고 있으면 **그 기계 디스크에 비밀이 남는다.** 그래서 바탕값을
보내지 않고 그 위에 덮을 몇 개만 보낸다.
"""

from __future__ import annotations

import pytest

from scripts.orchestration.containers import ContainerSpec, build_command
from scripts.orchestration.overrides import OVERRIDABLE, OverrideRefused, checked
from scripts.orchestration.remote import RemoteHost


def test_a_known_knob_passes():
    assert checked({"SEARCH_VARIANT": "keyword-only"}) == (("SEARCH_VARIANT", "keyword-only"),)


def test_an_unknown_name_is_refused():
    """이름을 제한하지 않으면 이 통로로 **무엇이든** 보낼 수 있고, 그중에는 비밀값 이름도 있다."""
    with pytest.raises(OverrideRefused, match="덮어 쓸 수 없는 이름"):
        checked({"JWT_SECRET": "leaked"})


@pytest.mark.parametrize("secret", ["JWT_SECRET", "MONGODB_URI", "GOOGLE_OAUTH_CLIENT_SECRET"])
def test_no_secret_name_is_overridable(secret):
    """하나라도 통과하면 "오케스트레이터는 비밀을 들고 있지 않다"가 코드가 아니라 주의에 의존한다."""
    assert secret not in OVERRIDABLE


def test_every_allowed_name_says_why_it_is_not_a_secret():
    """이유 없이 늘어나면 그 목록이 곧 **아무 이름이나 넣는 자리**가 된다."""
    for name, reason in OVERRIDABLE.items():
        assert len(reason.strip()) >= 20, f"`{name}`의 이유가 너무 짧다"


def test_a_newline_in_a_value_is_refused():
    """줄바꿈이 들어가면 환경값 하나가 **둘로 갈린다.**"""
    with pytest.raises(OverrideRefused, match="줄바꿈"):
        checked({"SEARCH_VARIANT": "a\nMONGODB_URI=evil"})


def test_the_order_is_stable():
    """같은 입력이 항상 같은 명령을 만들어야 한다 — 아니면 경로 동일성 확인이 흔들린다."""
    first = checked({"SEARCH_VARIANT": "a", "AI_SEARCH_PER_DAY": "1"})
    second = checked({"AI_SEARCH_PER_DAY": "1", "SEARCH_VARIANT": "a"})

    assert first == second


# ---------------------------------------------------------------------------
# 명령에 실리는 자리
# ---------------------------------------------------------------------------
def _spec(**kwargs) -> ContainerSpec:
    return ContainerSpec(image="img", memory_limit="400m", env_file="/env", **kwargs)


def test_the_override_comes_after_the_env_file():
    """앞에 두면 파일이 다시 덮어, **겹쳐 썼다고 믿는데 바탕값으로 돈다** — 결과만 틀리다."""
    command = build_command(
        _spec(overrides=checked({"SEARCH_VARIANT": "keyword-only"})), "python", "x.py"
    )

    assert command.index("--env-file") < command.index("-e")


def test_no_override_adds_nothing():
    """기본이 바뀌면 지금 쓰는 경로가 조용히 다른 설정으로 돈다."""
    assert "-e" not in build_command(_spec(), "python", "x.py")


def test_an_override_survives_the_trip_to_another_machine():
    from scripts.orchestration.remote import RemoteCommandRefused  # noqa: F401

    command = build_command(
        _spec(
            host=RemoteHost(project="p", zone="z", name="vm"),
            overrides=checked({"SEARCH_VARIANT": "keyword-only"}),
        ),
        "python",
        "x.py",
    )

    assert "SEARCH_VARIANT=keyword-only" in command[-1]
