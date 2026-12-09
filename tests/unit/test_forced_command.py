"""n8n에 준 열쇠가 **발행만** 돌릴 수 있는지.

이 검사가 지키는 하나: n8n은 평문 HTTP로 바깥에 열려 있고 울타리가 자기 로그인뿐이다. 그 n8n이
수집 기계의 셸을 가지면, n8n이 뚫리는 날 기계가 함께 넘어간다.
"""

from __future__ import annotations

from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
WIRE = (CRAWLING_ROOT / "scripts" / "wire_n8n.sh").read_text(encoding="utf-8")
WRAPPER = (CRAWLING_ROOT / "deploy" / "n8n" / "run-round.sh").read_text(encoding="utf-8")


def test_the_key_is_bound_to_one_command():
    assert 'command="' in WIRE, "강제 명령 없이 열쇠를 등록한다 — 그 열쇠로 셸이 열린다"


def test_the_key_can_forward_nothing():
    """전달을 막지 않으면 그 열쇠가 기계 안쪽으로 가는 통로가 된다."""
    for forbidden in ("no-port-forwarding", "no-agent-forwarding", "no-pty"):
        assert forbidden in WIRE, forbidden


def test_the_private_key_never_leaves_the_machine():
    """저장소나 비밀값 저장소에 두면 새는 자리가 늘고, 이 열쇠는 그 기계 밖에서 쓸 일이 없다."""
    assert "ssh-keygen" in WIRE
    assert "n8n.pub" in WIRE, "공개열쇠만 읽어 내보내야 한다"


def test_the_wrapper_checks_what_it_was_given():
    """강제 명령으로 좁힌 것을, 검사 없는 한 줄이 다시 넓힌다 — 명령 주입 자리가 된다."""
    assert "SSH_ORIGINAL_COMMAND" in WRAPPER
    assert "A-Za-z0-9_.:-" in WRAPPER, "식별자의 모양을 검사하지 않는다"
    assert "^[0-9]{1,3}$" in WRAPPER, "창(일)의 모양을 검사하지 않는다"


def test_the_wrapper_runs_only_the_round():
    assert "scripts/marketing/run_round.py" in WRAPPER
    assert "--n8n-execution-id" in WRAPPER, "실행 손잡이를 회차에 넘기지 않는다"


def test_the_wrapper_reads_the_machine_wide_env_file():
    """홈의 사본은 **배포하는 사람의 홈**에 있고, 이 열쇠로 들어오는 사용자는 그 사람이
    아니다. 공용 사본을 읽어야 회차를 돌릴 권한과 값을 읽을 권한이 같은 하나로 묶인다
    (docker 그룹)."""
    assert "/etc/taco/collector.env" in WRAPPER
    assert "$HOME/crawling/.env" not in WRAPPER


def test_the_wrapper_mounts_the_state_so_the_receipt_survives():
    """쪽지가 컨테이너 안에만 남으면 컨테이너가 사라질 때 함께 사라지고, 침묵 감시는 매일
    거짓 알림을 울린다."""
    assert "crawling/state" in WRAPPER
