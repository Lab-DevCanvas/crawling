"""n8n에 준 열쇠가 **발행만** 돌릴 수 있는지.

이 검사가 지키는 하나: n8n은 평문 HTTP로 바깥에 열려 있고 울타리가 자기 로그인뿐이다. 그 n8n이
수집 기계의 셸을 가지면, n8n이 뚫리는 날 기계가 함께 넘어간다.
"""

from __future__ import annotations

from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
WIRE = (CRAWLING_ROOT / "scripts" / "wire_n8n.sh").read_text(encoding="utf-8")
SETUP = (CRAWLING_ROOT / "scripts" / "setup_n8n.sh").read_text(encoding="utf-8")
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
    assert "A-Za-z0-9_.:+-" in WRAPPER, "식별자의 모양을 검사하지 않는다"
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


# --- 넣은 것이 실제로 들어가는지 ----------------------------------------------------


def test_the_workflow_is_put_where_n8n_reads_it():
    """두 값이 어긋나면 복사는 성공하고 넣기는 빈 폴더를 읽어, **아무 일도 일어나지 않은 채**
    초록으로 끝난다. 그러면 화면에 남아 있던 옛 워크플로가 계속 돌고, 저장소가 소스라는
    문서의 약속이 조용히 거짓이 된다 — 실제로 한 번 그렇게 틀렸다."""
    mount = [line for line in SETUP.splitlines() if ":/workflows" in line]
    assert mount, "setup_n8n.sh가 워크플로 폴더를 붙이지 않는다"
    host_dir = mount[0].split("-v")[1].split(":/workflows")[0].strip()

    assert f'WORKFLOW_DIR="{host_dir}"' in WIRE, (
        f"wire_n8n.sh가 넣는 자리와 n8n이 읽는 자리({host_dir})가 다르다"
    )


def test_a_failed_import_stops_the_wiring():
    """`| tail`로 받으면 원격 셸의 종료 코드가 tail의 것이 되어, 넣기가 실패해도 엮기가
    성공으로 끝난다."""
    assert "Successfully imported" in WIRE, "넣은 결과를 확인하지 않는다"


def test_the_imported_workflow_is_turned_on():
    """넣은 워크플로는 꺼진 채로 들어온다. 켜지 않으면 깨우는 주소가 응답하지 않고, 그
    상태는 Airflow 쪽에서 \"깨웠다\"로 보인다."""
    assert "--active=true" in WIRE


def test_the_receipt_place_matches_on_both_sides():
    """쪽지를 쓰는 쪽(회차)과 읽는 쪽(감시)이 **같은 파일**을 봐야 한다.

    셸은 파이썬 상수를 수입할 수 없으므로 그 글자가 세 군데에 있다 — 회차 안의 경로, 감시가
    보는 경로, 그리고 wrapper의 마운트. 어긋나면 감시는 영원히 "쪽지가 없다"를 말하고, 그
    거짓은 **매일** 울린다.
    """
    from scripts.orchestration.marketing import MARKETING_STATE_CONTAINER

    wrapper = (CRAWLING_ROOT / "deploy" / "n8n" / "run-round.sh").read_text(encoding="utf-8")

    assert f":{MARKETING_STATE_CONTAINER}" in wrapper, (
        f"wrapper가 컨테이너 안의 쪽지 자리({MARKETING_STATE_CONTAINER})를 마운트하지 않는다"
    )
