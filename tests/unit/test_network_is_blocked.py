"""
테스트가 **저장소 바깥으로 나가지 못하는지** 고정한다.

`docs/testing.md`는 `tests/unit/`에 "네트워크·실제 DB 모두 없음"을 적어 두었다. 그런데 그것을
**강제하는 것이 없었다** — 그래서 이 저장소의 배포 리허설이 실제 클라우드 API를 두 번 호출했다.
규칙이 글로만 있으면 지켜지는지는 사람이 매번 확인해야 한다.

가드 자신이 조용히 꺼지는 경로도 함께 막는다. 가드가 꺼지면 아무것도 실패하지 않고, 그러면
"막혀 있다"는 믿음만 남는다.
"""

from __future__ import annotations

import socket

import pytest


def test_an_outbound_connection_is_refused():
    with pytest.raises(RuntimeError, match="실제 네트워크로 나가려 했다"):
        socket.create_connection(("example.com", 80), timeout=1)


def test_an_outbound_connection_on_a_socket_object_is_refused():
    """`create_connection`만 막으면 소켓을 직접 만들어 나가는 길이 남는다."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:
        with pytest.raises(RuntimeError, match="실제 네트워크로 나가려 했다"):
            client.connect(("example.com", 80))


def test_the_refusal_names_the_address_and_the_way_out():
    """무엇이 막혔는지와 어떻게 할지가 없으면 받는 사람이 할 수 있는 일이 없다."""
    with pytest.raises(RuntimeError) as raised:
        socket.create_connection(("example.com", 443), timeout=1)

    message = str(raised.value)
    assert "example.com" in message
    assert "allow_network" in message


def test_the_machine_itself_is_still_reachable():
    """이 기계 안에서 끝나는 연결을 막으면 **비동기 테스트가 통째로 깨진다.**

    `asyncio`는 Windows에서 loopback 소켓쌍으로 이벤트 루프를 깨운다. 실제로 그것까지 막았다가
    수백 건이 깨졌다.
    """
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    try:
        with socket.create_connection(listener.getsockname(), timeout=5) as client:
            assert client.fileno() != -1
    finally:
        listener.close()


@pytest.mark.allow_network
def test_a_marked_test_may_leave_the_machine():
    """선언한 자리에서는 통과해야 한다 — 아니면 그 선언이 아무 뜻도 없다.

    실제로 바깥에 말을 걸지는 않는다. 가드가 **꺼졌는지**만 본다.
    """
    assert socket.create_connection is not None
    # 가드가 걸려 있으면 이 호출 자체가 거절된다. 연결을 시도하지 않고 거절 여부만 본다.
    try:
        socket.create_connection(("192.0.2.1", 9), timeout=0.2)
    except RuntimeError as error:  # pragma: no cover - 가드가 남아 있으면 여기로 온다
        pytest.fail(f"표시한 테스트에서도 가드가 막는다: {error}")
    except OSError:
        pass  # 닿지 않는 주소다 — 가드가 아니라 네트워크가 거절했다는 뜻이다.
