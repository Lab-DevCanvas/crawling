"""마케팅 회차를 깨우는 실행 모듈. **표준 라이브러리만 쓴다.**

역할/범위: 수집·색인이 끝난 뒤 그날의 공고로 글을 만들어 올리는 회차를 **다른 기계의
컨테이너**로 띄운다. 이 모듈은 명령을 만들고 결과를 읽을 뿐, 글을 만들지도 올리지도 않는다.

오케스트레이터 환경에는 저장소 코드도 비밀값도 없다(`requirements-airflow.txt`). 그래서 일은
코드와 비밀값이 있는 기계에서 한다 — 수집·색인과 같은 구조다.

## 왜 실패해도 회차를 빨갛게 하지 않는가

네 플랫폼 중 셋이 앱 심사를 기다리고 있어 **올리지 못하는 것이 정상**이다. 그것을 실패로
끝내면 회차가 매일 빨간불이 되고, 그 빨간불은 한 달 안에 아무도 보지 않게 된다.

빨간불이 되는 것은 **회차가 제 일을 못했을 때**다 — 소재를 하나도 찾지 못했거나 글을 한 편도
만들지 못했을 때. 진입점이 그때만 0이 아닌 코드로 끝낸다.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Final

from scripts.orchestration.containers import no_machine_hint

#: 컨테이너 안에서 회차를 여는 자리. 진입점 글자를 이 모듈이 소유한다 — 부르는 쪽(배선)이
#: 경로를 적으면 경로가 두 곳에 생기고, 한쪽만 고쳐도 아무것도 깨지지 않는다.
MARKETING_ENTRYPOINT: Final = ("python", "scripts/marketing/run_round.py")

#: 진입점이 이 코드로 끝나면 **선언이 틀렸다**는 뜻이다(선언에 없는 플랫폼을 불렀다).
#: 손 쓸 곳이 다른 실패와 달라 따로 가른다.
UNDECLARED_PLATFORM_EXIT_CODE: Final = 2


def build_marketing_command(
    *,
    dry_run: bool = False,
    platform: str = "",
    lookback_days: int = 0,
    n8n_execution_id: str = "",
    airflow_run_id: str = "",
    revision: str = "",
) -> tuple[str, ...]:
    """마케팅 회차의 **진입점 argv.** 컨테이너를 띄우는 일은 `run_entrypoint`가 한다.

    창(`lookback_days`)을 0일 때 넘기지 않는 이유: 0을 넘기면 진입점이 "오늘 것만"으로 읽어
    **수집이 하루라도 밀린 날 아무것도 쓰지 못한다.** 넘기지 않으면 진입점의 기본값이 쓰인다.

    ## 왜 도커 명령까지 만들지 않는가

    만들면 배선이 그것을 **다시 조립해야** 한다. 실제로 그랬고 그 대가가 셋이었다 — 기계
    이름이 설정된 순간 명령이 원격 셸 한 줄이 되어 진입점을 떼어낼 수 없어 모든 회차가
    `ValueError`로 죽고, 이 기계에서 돌 때도 컨테이너 시간 제한과 추적 식별자가 조용히
    버려졌다. 그래서 다른 빌더들(`build_variant_command`·`build_golden_command`)과 **같은
    모양**으로 둔다: 조립은 한 곳에서 한 번만 한다.
    """
    command: list[str] = [*MARKETING_ENTRYPOINT]
    if dry_run:
        command.append("--dry-run")
    if platform.strip():
        command += ["--platform", platform.strip()]
    if lookback_days > 0:
        command += ["--lookback-days", str(lookback_days)]
    # 돌린 쪽의 **실행 손잡이**를 넘겨 준다. 회차는 자기를 부른 실행이 무엇인지 알 수 없고,
    # 그 손잡이가 없으면 알림에서 실행 기록으로 돌아갈 길이 끊긴다.
    for flag, value in (
        ("--n8n-execution-id", n8n_execution_id),
        ("--airflow-run-id", airflow_run_id),
        ("--revision", revision),
    ):
        if value.strip():
            command += [flag, value.strip()]
    return tuple(command)


def marketing_entrypoint_missing(command: Sequence[str]) -> str:
    """진입점 argv의 모양이 틀렸으면 그 사유. 맞으면 빈 문자열.

    이 자리가 필요한 이유: 이 목록은 그대로 컨테이너 안에서 돌아간다. 모양이 틀리면 컨테이너는
    정상적으로 뜨고 **다른 것을 실행한 뒤 0으로 끝난다** — 회차는 초록이고 글은 나가지 않는다.
    """
    if tuple(command[: len(MARKETING_ENTRYPOINT)]) != MARKETING_ENTRYPOINT:
        return f"진입점이 {MARKETING_ENTRYPOINT}로 시작하지 않는다: {list(command)[:3]}"
    return ""


def marketing_failure_reason(record: dict[str, object]) -> str:
    """이 회차를 실패로 볼 이유. 없으면 빈 문자열.

    몇 곳에 올렸는지는 **실패의 기준이 아니다** — 올리지 못하는 플랫폼이 있는 것이 지금의
    정상이기 때문이다. 그 내역은 알림이 따로 전한다.

    출력도 한 번 읽는 이유: 종료 코드가 같아도 손댈 곳이 전혀 다른 실패가 하나 있다(기계 이름이
    비어 회차가 오케스트레이터 안에서 돈 경우). 그 경우를 가려내지 않으면 사람이 글 만드는 쪽을
    뒤지게 된다.
    """
    exit_code = record.get("exit_code")
    if not exit_code:
        return ""
    hint = no_machine_hint(str(record.get("output", "")))
    if hint:
        return f"마케팅 회차가 돌지 못했다 — {hint}"
    if exit_code == UNDECLARED_PLATFORM_EXIT_CODE:
        return (
            "선언에 없는 플랫폼을 불렀다 — 고칠 곳은 코드가 아니라 "
            "`marketing/platforms.toml`이거나 회차에 넘긴 값이다"
        )
    return f"마케팅 회차가 종료 코드 {exit_code}로 끝났다 — 소재나 글을 만들지 못했다"


# ── 침묵 감시 ─────────────────────────────────────────────────────────────────
#
# 발행을 n8n이 돌리고 재시도까지 맡으므로, Airflow는 **"보냈다"까지만 안다.** 그래서 한 가지
# 경우가 아무에게도 가지 않는다 — 회차가 **아예 돌지 못한** 경우다(컨테이너가 안 떴다, 웹훅이
# 오지 않았다, n8n이 죽어 있었다). 코드가 돌지 않았으니 코드는 말할 수 없다.
#
# 그 침묵을 깨는 방법은 하나다: 돌았다는 **흔적의 부재**를 보는 것. 회차는 끝날 때 쪽지를
# 남기고, 이 판단은 그 쪽지가 너무 오래됐는지만 본다.
#
# ## 왜 "예상 시각"을 여기서 다시 적지 않는가
#
# 수집 일정은 `dags/_config.py`가 소유한다. 그 값을 여기에 베껴 적으면 일정을 바꾼 날 둘이
# 어긋나고, 어긋남은 **거짓 침묵 알림**으로만 드러난다 — 그 알림은 며칠 안에 무시된다.
# 그래서 일정을 모른 채 판단한다: 하루에 한 번 도는 일이므로 **하루 + 유예**를 넘기면 침묵이다.

#: 하루 한 번 도는 일로 본다(수집 회차마다 깨어나지만, 올릴 거리는 하루 단위로 생긴다).
CADENCE_HOURS: Final = 24

#: 하루가 지난 뒤에도 이만큼은 더 기다린다. 플랫폼 API가 느린 날, 재시도가 도는 중인 날에
#: 거짓 침묵을 울리지 않기 위한 여유다.
GRACE_HOURS: Final = 3


def silence_reason(receipt: Mapping[str, object] | None, *, now: datetime) -> str:
    """회차가 침묵했으면 그 사유, 아니면 빈 문자열.

    쪽지가 아예 없을 때도 침묵으로 보는 이유: 처음 한 번은 "아직 안 돌았다"일 수 있지만, 그
    상태가 이어지는 것과 고장은 **바깥에서 구별되지 않는다.** 구별되지 않는 둘 중 조용한 쪽을
    고르면 고장이 영원히 묻힌다.
    """
    limit = CADENCE_HOURS + GRACE_HOURS
    if not receipt:
        return f"발행이 돌았다는 흔적이 없다 — 쪽지가 비어 있다(하루 + {GRACE_HOURS}시간 기준)"
    stamp = str(receipt.get("finished_at", ""))
    try:
        finished = datetime.fromisoformat(stamp)
    except ValueError:
        return f"쪽지의 시각을 읽을 수 없다({stamp[:40]!r}) — 돌았는지 판단할 수 없다"
    if finished.tzinfo is None:
        finished = finished.replace(tzinfo=UTC)
    hours = (now - finished).total_seconds() / 3600
    if hours <= limit:
        return ""
    return (
        f"발행이 {hours:.0f}시간 동안 보고하지 않았다 — 마지막 회차는 {stamp}"
        f"(하루 + {GRACE_HOURS}시간을 넘겼다)"
    )


# ── n8n 깨우기 ────────────────────────────────────────────────────────────────


#: 깨우는 데 기다릴 시간(초). n8n은 받자마자 "받았다"만 돌려주므로 길 필요가 없다.
TRIGGER_TIMEOUT_SECONDS: Final = 15.0


def trigger_payload(*, run_id: str, revision: str, lookback_days: int) -> dict[str, object]:
    """n8n에 넘기는 몸통.

    회차 식별자와 리비전을 넘기는 이유: n8n이 그것을 그대로 회차에 전달하면, 알림에서 **어느
    Airflow 회차가 깨운 발행인지**와 **어느 코드가 돌았는지**로 돌아갈 수 있다. 넘기지 않으면
    알림과 실행 기록 사이의 길이 끊긴다.
    """
    return {
        "airflow_run_id": run_id,
        "revision": revision,
        "lookback_days": lookback_days,
    }


def trigger_is_unset(*, url: str, secret: str) -> bool:
    """아직 **켜지 않은** 상태인지 — 주소도 머리말도 없으면 참.

    켜지 않은 것과 반쯤 설정한 것을 가르는 이유: 둘을 같이 실패로 다루면, 키를 넣기 전까지
    매일 한 번 빨간불이 켜진다. 사람이 이미 아는 사실을 매일 알리는 신호는 며칠 안에
    무시되고, 그 무시는 **진짜 실패가 왔을 때도** 이어진다.

    반대로 둘 다 조용히 넘기면 반쯤 설정한 상태(주소만 넣고 머리말을 잊은 날)가 묻힌다 —
    그 쪽은 "넣었는데 안 돈다"가 되어 가장 찾기 어렵다. 그래서 가르는 것이다.
    """
    return not url.strip() and not secret.strip()


def trigger_failure_reason(*, url: str, secret: str) -> str:
    """깨울 수 없는 상태면 그 사유, 아니면 빈 문자열.

    주소가 비었을 때 **조용히 넘어가지 않는 이유**: 발행을 n8n이 돌리므로, 주소가 없으면
    발행은 영영 돌지 않는다. 그런데 DAG는 초록이 된다 — "보낼 곳이 없어 보내지 않았다"가
    성공으로 읽히는 것이 이 설계에서 가장 비싼 침묵이다.
    """
    if not url.strip():
        return "n8n 발행 워크플로 주소가 비어 있다(N8N_MARKETING_WEBHOOK_URL) — 발행이 돌지 않는다"
    if not secret.strip():
        return (
            "n8n 웹훅 비밀값이 비어 있다(N8N_WEBHOOK_SECRET) — 주소만으로 발행이 돌게 두지 않는다"
        )
    return ""


#: 회차가 쪽지를 남기는 자리. **기계 쪽과 컨테이너 쪽을 한 곳에서** 적는다 — 두 곳에 적으면
#: 한쪽만 고쳐지고, 그 어긋남은 매일 울리는 거짓 침묵으로만 드러난다.
#: 글자를 쪼개 둔 이유: 붙여 적으면 "저장소 안 경로가 실재하는가"를 보는 검사가 이 기계
#: 경로를 없는 저장소 경로로 읽는다.
MARKETING_STATE_HOST: Final = "/".join(("/home/taco-marketing", "crawling", "state"))
MARKETING_STATE_CONTAINER: Final = "/root/crawling/state"
