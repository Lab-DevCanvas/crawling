"""발행을 **n8n이 돌린다**는 사실이 코드에 실제로 서 있는지.

이 검사가 지키는 셋:
1. DAG는 **깨우고 결과만 확인한다** — 회차를 직접 돌리면 가벼운 일이 오케스트레이터 워커를 쥔다.
2. 깨울 수 없는 상태를 **초록으로 두지 않는다** — 그 침묵이 이 설계에서 가장 비싸다.
3. 회차가 아예 돌지 못한 침묵을 **하루 + 유예** 기준으로 잡는다.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from dags._config import MarketingConfig
from scripts.orchestration import marketing
from scripts.orchestration.marketing import (
    GRACE_HOURS,
    silence_reason,
    trigger_failure_reason,
    trigger_is_unset,
    trigger_payload,
)
from scripts.orchestration.remote import RemoteHost

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = CRAWLING_ROOT / "deploy" / "n8n" / "marketing-publish.json"
NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


# --- 깨우기 ---------------------------------------------------------------------


def test_the_dag_only_wakes_n8n():
    """DAG가 컨테이너를 띄우면 재시도의 주인이 둘이 된다 — 둘이면 서로를 모른 채 돈다."""
    source = (CRAWLING_ROOT / "dags" / "publish_marketing.py").read_text(encoding="utf-8")

    assert "run_entrypoint" not in source, "DAG가 아직 회차를 직접 돌린다"
    assert "X-Taco-Token" in source, "머리말 없이 깨운다 — 주소만 알면 발행이 돈다"


@pytest.mark.parametrize(
    ("url", "secret", "expected"),
    [
        ("", "s", "N8N_MARKETING_WEBHOOK_URL"),
        ("https://n8n.example/webhook/x", "", "N8N_WEBHOOK_SECRET"),
        ("https://n8n.example/webhook/x", "s", ""),
    ],
)
def test_a_trigger_that_cannot_fire_says_so(url: str, secret: str, expected: str):
    """주소가 없으면 발행은 영영 돌지 않는다. 그런데 작업은 초록이 된다 — 그것을 막는다."""
    reason = trigger_failure_reason(url=url, secret=secret)

    assert expected in reason if expected else reason == ""


def test_a_trigger_that_was_never_set_up_is_not_a_failure():
    """켜지 않은 상태를 실패로 두면 키를 넣기 전까지 매일 빨간불이 켜지고, 사람이 이미 아는
    사실을 매일 알리는 신호는 며칠 안에 무시된다 — 그 무시는 진짜 실패에도 이어진다."""
    assert trigger_is_unset(url="", secret="")


def test_a_half_configured_trigger_is_a_failure():
    """주소만 넣고 머리말을 잊은 날을 조용히 넘기면 "넣었는데 안 돈다"가 되고, 그 쪽이
    가장 찾기 어렵다."""
    assert not trigger_is_unset(url="https://n8n.example/webhook/x", secret="")
    assert trigger_failure_reason(url="https://n8n.example/webhook/x", secret="")


def test_the_payload_carries_the_handles_back():
    """회차 식별자가 없으면 알림에서 실행 기록으로 돌아갈 길이 끊긴다.

    리비전을 싣지 않는 이유: 깨우는 쪽은 배포 리비전을 모르고, 중간의 어느 자리도 그것을
    전달하지 않았다. 닿지 않는 값을 실어 두면 시험이 **배선이 있는 것처럼** 통과한다.
    """
    payload = trigger_payload(run_id="run-1", lookback_days=3)

    assert payload == {"airflow_run_id": "run-1", "lookback_days": 3}


def test_a_round_that_reported_in_time_is_silent():
    receipt = {"finished_at": (NOW - timedelta(hours=2)).isoformat()}

    assert silence_reason(receipt, now=NOW) == ""


def test_a_round_that_went_quiet_is_named():
    receipt = {"finished_at": (NOW - timedelta(hours=30)).isoformat()}

    reason = silence_reason(receipt, now=NOW)

    assert "보고하지 않았다" in reason
    assert str(GRACE_HOURS) in reason, "기준을 적지 않으면 받는 사람이 판단할 수 없다"


def test_the_grace_is_on_top_of_a_day():
    """하루에 한 번 도는 일이므로, 하루가 지난 직후를 침묵으로 부르면 매일 거짓 알림이 온다."""
    assert silence_reason({"finished_at": (NOW - timedelta(hours=25)).isoformat()}, now=NOW) == ""
    assert silence_reason({"finished_at": (NOW - timedelta(hours=28)).isoformat()}, now=NOW) != ""


def test_no_receipt_counts_as_silence():
    """쪽지가 없는 것과 고장은 바깥에서 구별되지 않는다 — 조용한 쪽을 고르면 고장이 묻힌다."""
    assert silence_reason(None, now=NOW) != ""


def test_a_broken_receipt_counts_as_silence():
    assert silence_reason({"finished_at": "어제쯤"}, now=NOW) != ""


def test_a_naive_timestamp_is_read_as_utc():
    """시간대 없는 글자를 거절하면, 쪽지 모양이 조금 바뀐 날 감시가 통째로 멈춘다."""
    receipt = {"finished_at": (NOW - timedelta(hours=2)).replace(tzinfo=None).isoformat()}

    assert silence_reason(receipt, now=NOW) == ""


# --- 워크플로 정의 ----------------------------------------------------------------


def test_the_workflow_is_in_the_repository():
    """n8n 볼륨에만 있으면 CI가 못 보고 기계가 날아가면 복구할 수 없다."""
    assert WORKFLOW.is_file()
    json.loads(WORKFLOW.read_text(encoding="utf-8"))


def test_the_workflow_checks_the_header_before_running():
    document = json.loads(WORKFLOW.read_text(encoding="utf-8"))
    kinds = [node["type"] for node in document["nodes"]]

    assert "n8n-nodes-base.webhook" in kinds
    assert "n8n-nodes-base.if" in kinds, "머리말을 보지 않고 바로 돌린다"


def test_the_workflow_retries_the_round():
    """재시도의 주인이 n8n이라고 정했으므로, 그 설정이 실제로 켜져 있어야 한다."""
    document = json.loads(WORKFLOW.read_text(encoding="utf-8"))
    runner = next(
        node for node in document["nodes"] if node["type"] == "n8n-nodes-base.executeCommand"
    )

    assert runner["retryOnFail"] is True
    assert runner["maxTries"] >= 2


def test_the_workflow_says_when_it_dies_itself():
    """n8n이 코드를 부르지도 못한 경우에는 코드가 말할 수 없다 — 그 한 줄이 필요하다."""
    document = json.loads(WORKFLOW.read_text(encoding="utf-8"))
    kinds = [node["type"] for node in document["nodes"]]

    assert "n8n-nodes-base.httpRequest" in kinds


def test_the_workflow_uses_no_credential_store():
    """자격증명은 그 기계의 열쇠로 암호화되어 저장소에 담기지 않는다 — 담을 수 없는 것에
    운영을 매달면 '배포가 전부 넣는다'가 깨진다."""
    document = json.loads(WORKFLOW.read_text(encoding="utf-8"))

    assert all("credentials" not in node for node in document["nodes"])


# --- 깨우는 주소가 열려 있다는 전제 ----------------------------------------------
#
# n8n은 평문 HTTP로 바깥에 묶여 있고 울타리가 자기 로그인뿐이다. 그러므로 **웹훅 본문은
# 전부 남이 보낸 글자**로 취급해야 한다 — 아래 셋이 그 전제를 지킨다.


def test_request_values_cannot_escape_the_shell_command():
    """본문 값이 `sh -c` 문자열에 그대로 끼어들면, 따옴표 하나로 n8n 컨테이너에서 명령이
    돈다. 그 컨테이너는 수집 기계로 가는 비밀열쇠와 머리말 값을 들고 있다 — 즉 주입은
    곧 기계 두 대다."""
    document = json.loads(WORKFLOW.read_text(encoding="utf-8"))
    runner = next(
        node for node in document["nodes"] if node["type"] == "n8n-nodes-base.executeCommand"
    )
    command = runner["parameters"]["command"]

    for value in ("airflow_run_id", "lookback_days", "$execution.id"):
        assert value in command
    assert command.count("replace(") >= 3, "본문 값을 걸러내지 않고 명령에 넣는다"
    assert "[^A-Za-z0-9_.:+-]" in command, "식별자에서 허용 글자만 남기지 않는다"


def test_an_empty_secret_authorizes_nothing():
    """머리말 값이 비어 있을 때 \"같은가\"만 보면, 머리말 없는 요청이 통과한다. 그 상태는
    컨테이너를 비밀값 없이 다시 띄우기만 해도 생긴다 — 그리고 조용하다.
    """
    document = json.loads(WORKFLOW.read_text(encoding="utf-8"))
    gate = next(node for node in document["nodes"] if node["type"] == "n8n-nodes-base.if")
    operations = [
        condition["operator"]["operation"]
        for condition in gate["parameters"]["conditions"]["conditions"]
    ]

    assert "notEmpty" in operations, "빈 머리말 값으로도 통과한다"
    assert "equals" in operations
    assert gate["parameters"]["conditions"]["combinator"] == "and"


def test_the_setup_script_does_not_wipe_the_secret():
    """`setup_n8n.sh`는 \"여러 번 돌려도 된다\"고 적혀 있고 실제로 그렇게 쓰인다. 값을 넘기지
    않은 재실행이 머리말 값을 지우면, 워크플로는 볼륨에 켜진 채 남아 누구나 발행을 돌릴 수
    있게 된다."""
    setup = (CRAWLING_ROOT / "scripts" / "setup_n8n.sh").read_text(encoding="utf-8")

    assert "docker inspect" in setup, "이미 떠 있는 컨테이너에서 값을 이어받지 않는다"
    assert "N8N_WEBHOOK_SECRET:-$(inherit" in setup


def test_secrets_are_not_passed_on_a_command_line():
    """sudo는 받은 줄을 `/var/log/auth.log`에 적고, 도는 동안 같은 기계의 누구나 `ps`로
    읽는다."""
    wire = (CRAWLING_ROOT / "scripts" / "wire_n8n.sh").read_text(encoding="utf-8")

    assert "sudo N8N_WEBHOOK_SECRET=" not in wire
    assert "--env-file" in wire


def test_the_wrapper_accepts_a_real_airflow_run_id():
    """Airflow 회차 식별자는 `scheduled__2026-12-10T03:00:00+00:00` 꼴이다. 허용 글자에서
    `+`를 빼면 실제 회차를 전부 거부하고, 그 거부는 **발행이 한 번도 돌지 않는 모습**으로만
    드러난다."""
    wrapper = (CRAWLING_ROOT / "deploy" / "n8n" / "run-round.sh").read_text(encoding="utf-8")

    assert "A-Za-z0-9_.:+-" in wrapper


def test_a_rejected_wake_is_not_silence():
    """머리말이 맞지 않으면 전에는 **조용히 성공으로** 끝났다(거짓 가지가 비어 있었다).

    그 상태가 가장 비싼 이유: Airflow는 n8n이 받자마자 돌려주는 200만 보므로 초록이고,
    아무것도 돌지 않고, 아무도 듣지 못한다. 유일한 신호는 다음 아침의 침묵 감시 — 하루 뒤다.
    비밀값을 한쪽에서만 바꾸면 정확히 이 상태가 된다.
    """
    workflow = json.loads(WORKFLOW.read_text(encoding="utf-8"))
    branches = workflow["connections"]["머리말이 맞는가"]["main"]

    assert len(branches) == 2, "조건 노드의 두 가지가 다 있어야 한다"
    assert branches[1], "거절된 요청이 가는 자리가 비어 있다 — 그 침묵이 하루를 먹는다"

    said = branches[1][0]["node"]
    node = next(one for one in workflow["nodes"] if one["name"] == said)
    assert node["type"].endswith("httpRequest")
    assert "거절" in node["parameters"]["jsonBody"]


def test_every_alert_the_workflow_sends_names_itself():
    """받는 쪽의 CDN이 기본 User-Agent를 1010으로 거절한 적이 있다 — 그래서 이 저장소의
    알림은 **전부** 자기 이름을 말한다(`scripts/orchestration/notifications.py`). n8n이 보내는
    것들만 그 규칙 밖에 있었고, 그중 하나는 `회차가 아예 돌지 못했다`를 알리는 유일한 길이다.
    """
    for node in json.loads(WORKFLOW.read_text(encoding="utf-8"))["nodes"]:
        if not node["type"].endswith("httpRequest"):
            continue
        headers = node["parameters"].get("headerParameters", {}).get("parameters", [])
        names = {one["name"].lower() for one in headers}
        said = node["name"]
        assert "user-agent" in names, f"{said}이 자기 이름을 말하지 않는다"


def test_the_wiring_names_the_same_workflow_the_definition_does():
    """엮는 스크립트가 **이 워크플로만** 켠다. 전에는 `--all`로 기계의 모든 워크플로를 켰다 —
    사람이 일부러 꺼 둔 것까지 함께.

    그러려면 이름으로 찾아야 하고, 그 이름은 정의 파일이 소유한다. 어긋나면 넣기는 성공하고
    켜기는 아무것도 찾지 못한다.
    """
    wiring = (CRAWLING_ROOT / "scripts" / "wire_n8n.sh").read_text(encoding="utf-8")
    document = json.loads(WORKFLOW.read_text(encoding="utf-8"))
    webhook = next(node for node in document["nodes"] if node["type"].endswith("webhook"))

    assert f'WORKFLOW_NAME="{document["name"]}"' in wiring
    assert f'WEBHOOK_PATH="{webhook["parameters"]["path"]}"' in wiring
    assert "--all --active=true" not in wiring, "기계의 모든 워크플로를 켠다"


def _finished(hours_ago: float, *, now: datetime) -> str:
    return (now - timedelta(hours=hours_ago)).isoformat()


def test_a_skipped_round_is_not_covered_by_the_next_one():
    """**이 변경의 이유.** 발행은 하루 두 번 돈다. 아침 회차가 깨져도 저녁 회차가 쪽지를 새로
    쓰면 마지막 시각이 젊어지고, 시각만 보던 감시는 조용했다 — 고장이 통째로 묻혔다.

    운영자가 회차 단위로 보라고 정했다(2026-12-10). 그래서 지난 하루에 **몇 회차**가
    보고했는지를 센다.
    """
    now = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    receipt = {
        # 저녁 회차는 막 끝났다 — 시각만 보면 아무 문제가 없다.
        "finished_at": _finished(1, now=now),
        "posted": 1,
        "quiet_rounds": 0,
        # 그러나 그 앞의 회차는 이틀 전이다. 어제 아침 회차가 아예 깨어나지 못했다.
        "recent_finishes": [_finished(1, now=now), _finished(48, now=now)],
    }

    reason = marketing.silence_reason(receipt, now=now)

    assert reason, "저녁 회차가 아침의 침묵을 덮었다"
    assert "회차" in reason


def test_two_rounds_a_day_is_quiet():
    """제대로 두 번 돈 날은 아무 말도 하지 않는다. 여기가 틀리면 알림이 매일 울리고, 매일
    울리는 알림은 한 달 안에 아무도 읽지 않는다."""
    now = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    receipt = {
        "finished_at": _finished(1, now=now),
        "posted": 1,
        "quiet_rounds": 0,
        # 수집은 `0 3,9`로 돈다 — 간격이 6시간과 18시간으로 고르지 않다. 그래서 간격이 아니라
        # 개수를 센다. 간격에 상한을 두면 이 쪽지가 매일 거짓으로 울린다.
        "recent_finishes": [
            _finished(1, now=now),
            _finished(7, now=now),
            _finished(25, now=now),
        ],
    }

    assert marketing.silence_reason(receipt, now=now) == ""


def test_a_fresh_receipt_does_not_cry_wolf():
    """배포 직후에는 지난 하루의 회차가 당연히 모자란다. 그때 알리면 **배포마다 거짓 알림이
    온다** — 사고 이력이 배포마다 0으로 돌아가던 것과 같은 종류의 실수다."""
    now = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    receipt = {
        "finished_at": _finished(1, now=now),
        "posted": 1,
        "quiet_rounds": 0,
        "recent_finishes": [_finished(1, now=now)],
    }

    assert marketing.silence_reason(receipt, now=now) == ""


def test_an_old_receipt_without_the_history_still_works():
    """이 칸이 생기기 전의 쪽지를 들고 배포되는 순간이 있다. 그때 터지거나 거짓으로 울리면,
    고친 것이 그 자리에서 손해가 된다."""
    now = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    receipt = {"finished_at": _finished(1, now=now), "posted": 1, "quiet_rounds": 0}

    assert marketing.silence_reason(receipt, now=now) == ""


def test_the_watchdog_expects_as_many_rounds_as_collection_actually_runs():
    """감시가 기대하는 회차 수와 **수집이 실제로 도는 횟수**가 같아야 한다.

    발행은 수집이 끝날 때 깨어난다. 수집 일정을 하루 세 번으로 바꾸고 이 값을 그대로 두면
    감시는 한 회차가 빠져도 조용하다 — 어긋남이 조용한 쪽으로 기울어서, 고쳐야 할 날에
    아무도 모른다.
    """
    schedule = next(
        line
        for line in (CRAWLING_ROOT / "dags" / "collect_sources.py")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.startswith("SCHEDULE_UTC")
    )
    hours = schedule.split('"')[1].split()[1]

    assert len(hours.split(",")) == marketing.ROUNDS_PER_DAY, (
        f"수집은 하루 {len(hours.split(','))}번 도는데 감시는 "
        f"{marketing.ROUNDS_PER_DAY}번을 기대한다"
    )


def test_the_watchdog_is_quiet_while_publishing_is_off_on_purpose():
    """**기계에서 찾은 것.** 깨우는 작업은 켜지지 않았으면 건너뛰는데, 감시는 그 사실을 몰랐다.

    2026-12-10 기계 상태가 그랬다: 쪽지는 배선할 때 손으로 돌린 한 번(12-09 15:43)뿐이고 그
    뒤 모든 회차가 "비밀값 두 개가 없다"로 건너뛰었다. 그대로 두면 **사람이 일부러 꺼 둔
    상태를 두고 매일 "발행이 보고하지 않았다"가 온다.** 매일 울리는 알림은 며칠 안에
    무시되고, 그 무시는 진짜 실패가 왔을 때도 이어진다.
    """
    assert marketing.watch_flags(url="", secret="") == (marketing.WATCH_FLAG_NOT_TURNED_ON,)


def test_the_watchdog_watches_once_publishing_is_on():
    """켜진 뒤에는 아무 깃발도 넘기지 않는다 — 그때부터 침묵은 진짜 고장이다.

    반쯤 켠 상태(주소만 넣고 머리말을 잊은 날)도 감시한다: 그 쪽이 "넣었는데 안 돈다"가 되어
    가장 찾기 어렵다.
    """
    assert marketing.watch_flags(url="http://보기:5678/webhook/x", secret="비밀") == ()
    assert marketing.watch_flags(url="http://보기:5678/webhook/x", secret="") == ()
    assert marketing.watch_flags(url="", secret="비밀") == ()


def test_both_sides_spell_the_flag_the_same_way():
    """넘기는 쪽과 받는 쪽이 **같은 글자**를 써야 한다. 어긋나면 감시 진입점이 모르는 인자로
    불려 거절하고, 그 거절이 "감시가 돌지 못했다"는 알림이 되어 매일 온다 — 고치려던 것과
    같은 종류의 소음이다."""
    entrypoint = (CRAWLING_ROOT / "scripts" / "marketing" / "check_silence.py").read_text(
        encoding="utf-8"
    )

    assert "WATCH_FLAG_NOT_TURNED_ON" in entrypoint, "글자를 따로 적었다"
    assert marketing.WATCH_FLAG_NOT_TURNED_ON.startswith("--")


def test_a_dead_watchdog_is_not_green():
    """침묵을 찾았을 때도 그 진입점은 0으로 끝난다(스스로 알린다). 그래서 0이 아닌 값만
    "검사가 아예 돌지 못했다"는 뜻이고, 그것을 초록으로 두면 발행을 지켜보는 유일한 장치가
    아무도 모르게 죽는다."""
    assert marketing.watch_failure_reason(0) == ""
    assert "1" in marketing.watch_failure_reason(1)
    assert marketing.watch_failure_reason(2)


def test_a_rejected_wake_names_which_of_the_three_causes_it_was():
    """거절 알림이 "맞지 않는다"로 끝나면 **셋 중 무엇인지** 알 수 없고, 셋의 처방이 다르다:
    이 기계의 값이 비었는가(여기에 값을 다시 들려준다), 머리말이 안 왔는가(오케스트레이터가
    값을 못 받았다), 왔는데 다른가(한쪽만 바꿨다). 거기에 **깨운 쪽**까지 있어야 사람이
    손으로 두드려 본 탐침과 오케스트레이터의 실제 회차를 구별할 수 있다 — 실제로 그 둘을
    구별할 수 없어 없는 고장을 쫓은 적이 있다.
    """
    workflow = json.loads(WORKFLOW.read_text(encoding="utf-8"))
    said = workflow["connections"]["머리말이 맞는가"]["main"][1][0]["node"]
    node = next(one for one in workflow["nodes"] if one["name"] == said)
    body = node["parameters"]["jsonBody"]

    # 세 원인을 가르는 두 갈림 — 이 기계의 값, 그리고 요청의 머리말.
    assert "$env.N8N_WEBHOOK_SECRET" in body
    assert "x-taco-token" in body
    # 누가 깨웠는지, 그리고 그것이 오케스트레이터였는지.
    assert "user-agent" in body
    assert "airflow_run_id" in body


def test_the_workflow_declares_its_own_id():
    """id가 선언에 없으면 n8n이 넣을 때마다 **새 워크플로를 만든다.**

    그러면 같은 웹훅 경로를 쥔 워크플로가 둘이 되고, 실제로 도는 쪽은 "먼저 켜진 하나"라는
    우연이 된다 — 고친 글을 올려도 옛 글이 계속 나가고, 그 어긋남은 알림 문구를 눈으로
    대조해야만 드러난다. 실제로 그 상태가 됐다.
    """
    workflow = json.loads(WORKFLOW.read_text(encoding="utf-8"))

    assert workflow["id"], "워크플로 선언에 id가 없다 — 넣기가 덮지 않고 또 만든다"


def test_the_wiring_turns_it_on_by_that_id():
    """이름으로 찾아 하나를 고르면 그 우연이 되돌아온다 — 선언이 쥔 id로 켠다."""
    wire = (CRAWLING_ROOT / "scripts" / "wire_n8n.sh").read_text(encoding="utf-8")

    code = [line for line in wire.splitlines() if not line.lstrip().startswith("#")]
    assigns = [line for line in code if line.startswith("workflow_id=")]

    assert len(assigns) == 1, f"id를 정하는 자리가 하나가 아니다: {assigns}"
    # 선언 파일에서 읽어야 한다 — 셸에 또 적으면 선언과 갈라지고, 이름으로 찾으면 우연이 된다.
    assert "WORKFLOW_FILE" in assigns[0], assigns[0]
    # 같은 이름의 나머지는 **꺼야 한다.** 둘이 켜져 있으면 경로를 쥔 쪽이 다시 우연이 된다.
    assert "--active=false" in wire


def _expression_fields(value: object, path: str = "") -> list[tuple[str, str]]:
    """`{{ }}`를 품은 모든 파라미터를 경로와 함께 모은다."""
    if isinstance(value, dict):
        found: list[tuple[str, str]] = []
        for key, inner in value.items():
            found += _expression_fields(inner, f"{path}.{key}")
        return found
    if isinstance(value, list):
        found = []
        for index, inner in enumerate(value):
            found += _expression_fields(inner, f"{path}[{index}]")
        return found
    if isinstance(value, str) and "{{" in value:
        return [(path, value)]
    return []


def test_every_expression_field_is_marked_as_an_expression():
    """`{{ }}`를 품은 값은 **반드시 `=`로 시작해야 한다.**

    n8n은 맨 앞이 `=`일 때만 그 값을 계산한다. 없으면 글자 그대로 쓴다 — 그래서 ssh 명령의
    호스트 자리가 literal `{{ $env.MARKETING_HOST }}`가 되어 `hostname contains invalid
    characters`로 죽었다. 실제로 그 상태로 운영에 올라가 발행이 한 번도 돌지 못했다.

    한 자리만 보지 않고 **전부 훑는** 이유: 빠뜨린 `=`는 넣기에서도 켜기에서도 드러나지
    않는다. 워크플로가 올라가고 활성이 되고 주소가 200으로 답한 뒤, 실제로 그 노드가 실행될
    때에만 터진다. 그때는 이미 깨운 쪽이 성공으로 끝난 뒤다.
    """
    workflow = json.loads(WORKFLOW.read_text(encoding="utf-8"))

    plain = [
        f"{node['name']}{path}"
        for node in workflow["nodes"]
        for path, value in _expression_fields(node.get("parameters", {}))
        if not value.startswith("=")
    ]

    assert not plain, f"식을 품었는데 `=`로 시작하지 않는 자리: {plain}"


def test_the_key_belongs_to_the_user_n8n_runs_as():
    """root가 주인인 600 열쇠는 n8n이 읽지 못한다 — 웹훅은 200인데 발행은 한 번도 돌지 않는다."""
    wire = (CRAWLING_ROOT / "scripts" / "wire_n8n.sh").read_text(encoding="utf-8")

    assert "sudo chown ${N8N_UID}:${N8N_UID} ${KEY_DIR}/n8n" in wire
    assert "\nN8N_UID=1000\n" in wire


def test_the_wiring_proves_n8n_can_reach_the_round_without_posting():
    """확인용 식별자가 wrapper의 모양 검사를 **통과하면** 배선할 때마다 글이 게시된다."""
    wire = (CRAWLING_ROOT / "scripts" / "wire_n8n.sh").read_text(encoding="utf-8")
    wrapper = (CRAWLING_ROOT / "deploy" / "n8n" / "run-round.sh").read_text(encoding="utf-8")

    sent = re.search(r"\$\{REMOTE_USER\}@\$\{collector_ip\} '([^']+)'", wire)
    shape = re.search(r"=~ (\^\[A-Za-z0-9\S+\$) \]\]", wrapper)
    assert sent and shape
    assert not re.match(shape.group(1), sent.group(1))
    assert "받을 수 없는 식별자다" in wrapper
    assert "docker exec -u ${N8N_UID} taco-n8n ssh" in wire


# --- 깨운 회차의 결과 확인 --------------------------------------------------------

RUN_ID = "asset_triggered__2026-12-17T01:02:03+00:00_ab/c"
LIMIT = timedelta(minutes=35)


def _receipt(**changes: object) -> dict[str, object]:
    return {
        "airflow_run_id": marketing.handed_over_run_id(RUN_ID),
        "status": marketing.RAN_WITHOUT_TROUBLE,
        "posted": 0,
        "failed": 0,
        "problems": [],
        "error": None,
        **changes,
    }


def _confirm(
    monkeypatch: pytest.MonkeyPatch, receipt: dict[str, object] | None, minutes: int = 5
) -> marketing.Confirmation:
    monkeypatch.setattr(marketing, "read_receipt", lambda _host: (receipt, ""))
    host = RemoteHost(project="p", zone="z", name="collector")
    return marketing.confirm_round(host, RUN_ID, waited=timedelta(minutes=minutes), limit=LIMIT)


def test_the_run_id_is_compared_the_way_n8n_hands_it_over():
    """n8n이 바꾼 글자를 여기서 바꾸지 않으면 자기 회차의 기록을 남의 것으로 읽는다."""
    command = WORKFLOW.read_text(encoding="utf-8")
    assert "airflow_run_id" in command and "[^A-Za-z0-9_.:+-]" in command
    assert "slice(0, 80)" in command
    assert "/" not in marketing.handed_over_run_id(RUN_ID)
    assert len(marketing.handed_over_run_id("x" * 200)) == 80


def test_a_round_without_credentials_is_not_a_failure(monkeypatch: pytest.MonkeyPatch):
    """글만 만들고 올리지 않은 회차는 실패를 세지 않은 채 끝까지 진행한다."""
    assert _confirm(monkeypatch, _receipt()) == marketing.Confirmation(True)


def test_a_round_with_nothing_to_post_is_not_a_failure(monkeypatch: pytest.MonkeyPatch):
    status = f"{marketing.NOTHING_TO_POST} — 창 3일"
    assert _confirm(monkeypatch, _receipt(status=status)) == marketing.Confirmation(True)


def test_a_refused_post_fails_at_once_and_points_at_the_publisher(monkeypatch: pytest.MonkeyPatch):
    found = _confirm(monkeypatch, _receipt(failed=1, problems=["threads: 401"]))

    assert found.settled and "threads: 401" in found.reason
    assert found.event is not None and found.event["code"] == "MARKETING_PUBLISH_FAILED"
    assert (CRAWLING_ROOT / found.event["frames"][0]["file"]).is_file()


def test_a_crashed_round_waits_for_the_retry_and_then_hands_over_its_error(
    monkeypatch: pytest.MonkeyPatch,
):
    error = {"code": "", "exception": "KeyError", "message": "m", "details": None, "frames": [1]}
    receipt = _receipt(status="깨짐", error=error)

    assert not _confirm(monkeypatch, receipt).settled
    found = _confirm(monkeypatch, receipt, minutes=36)
    assert found.settled and found.event is not None
    assert found.event["exception"] == "KeyError" and found.event["frames"] == [1]


@pytest.mark.parametrize("receipt", [None, _receipt(airflow_run_id="other")])
def test_a_round_that_left_nothing_fails_at_the_limit(
    monkeypatch: pytest.MonkeyPatch, receipt: dict[str, object] | None
):
    assert not _confirm(monkeypatch, receipt).settled
    found = _confirm(monkeypatch, receipt, minutes=36)

    assert found.settled and "35분" in found.reason
    assert found.event is not None and found.event["code"] == "MARKETING_ROUND_MISSING"


def test_the_default_wait_covers_one_whole_round():
    """회차 하나의 상한보다 짧으면 정상 회차를 실패로 알린다."""
    script = (CRAWLING_ROOT / "deploy" / "n8n" / "run-round.sh").read_text(encoding="utf-8")
    found = re.search(r"TIME_LIMIT[A-Z_]*:-(\d+)", script)
    assert found, "회차의 상한을 읽지 못했다"
    assert MarketingConfig.from_environment().timeout > timedelta(seconds=int(found.group(1)))


def test_wiring_does_not_reuse_remote_temporary_names():
    """다른 계정이 만든 같은 이름의 파일은 덮어쓸 수 없어 배선이 실패한다."""
    script = (Path(__file__).parents[2] / "scripts/wire_n8n.sh").read_text(encoding="utf-8")
    uploads = re.findall(r'_VM":"?([^"\s]+)', script)
    assert uploads
    assert all(target.startswith("${STAGE}") for target in uploads)
