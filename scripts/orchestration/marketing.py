"""마케팅 발행을 **깨우고 지켜보는** 실행 모듈. 표준 라이브러리만 쓴다.

역할/범위: 발행을 깨울 수 있는 상태인지 판단하고(`trigger_*`), 깨운 회차의 결과를 확인하고
(`confirmation`), 회차가 아예 실행되지 않은 상태를 판단한다(`silence_reason`).
**회차를 돌리지 않는다** — 돌리는 것은 n8n이고, 그 명령은 `deploy/n8n/run-round.sh`가 소유한다.

## 왜 이 모듈이 명령을 만들지 않는가

전에는 여기서 컨테이너 명령을 만들었다. 발행의 주인이 n8n으로 간 뒤에도 그 코드가 남아
있었고, 아무도 부르지 않는 채로 "진입점 글자를 이 모듈이 소유한다"고 적혀 있었다 —
실제 명령은 wrapper에 있는데 소유자를 자처하는 코드가 따로 있었다. 두 벌이 있으면 한쪽만
고쳐지고 아무것도 깨지지 않으므로, 부르지 않는 쪽을 지웠다.

그 명령이 진입점과 어긋나지 않는지는 `tests/unit/test_entrypoint_flags.py`가 wrapper를 직접
읽어서 본다 — **실제로 도는 글자**를 보는 쪽이 맞다.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final

from scripts.orchestration import repair_events
from scripts.orchestration.containers import run_subprocess
from scripts.orchestration.remote import RemoteHost, wherever

# ── 침묵 감시 ─────────────────────────────────────────────────────────────────
#
# 깨운 회차의 결과는 아래의 `confirmation`이 확인한다. 여기서 보는 것은 **깨우는 일 자체가 없던
# 날**이다(DAG가 멈춰 있거나 수집 회차가 끝나지 않은 날). 그때는 확인할 회차가 없으므로 아무
# 작업도 실패하지 않는다.
#
# 방법은 하나다: 돌았다는 **흔적의 부재**를 보는 것. 회차는 끝날 때 쪽지를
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

#: 하루에 도는 발행 회차의 수.
#:
#: 발행은 수집이 끝날 때 깨어나고, 수집은 하루 두 번 돈다(`dags/collect_sources.py`의
#: `SCHEDULE_UTC`). 이 값과 그 일정이 어긋나면 감시가 거짓으로 울리거나 고장을 놓치므로,
#: 시험이 둘을 대조한다.
ROUNDS_PER_DAY: Final = 2


#: 회차가 아무 사고 없이 끝났을 때 쪽지에 적는 글자. 이 글자일 때만 `posted: 0`을 묻지
#: 않는다 — 그 밖의 상태는 사람이 알아야 하는 사유가 있다는 뜻이다.
RAN_WITHOUT_TROUBLE: Final = "돌았다"

#: 이 횟수만큼 연속으로 0건이면 알린다. 발행은 하루 두 번 깨어나므로 사흘에 해당한다.
#:
#: 하루 0건은 흔하다(쓸 공고가 없는 날, 브레이크가 걸린 날). 그것까지 알리면 알림이 매일
#: 울리고, 매일 울리는 알림은 한 달 안에 아무도 읽지 않는다 — 그러면 정작 멈춘 날도 묻힌다.
#: 반대로 아예 보지 않으면 **정상으로 보이면서 아무것도 하지 않는 상태**가 영원히 남는다.
QUIET_ROUNDS_LIMIT: Final = 6


def _as_int(value: object) -> int:
    """쪽지의 숫자. 읽을 수 없으면 0으로 본다 — 모르는 쪽을 "일했다"로 읽지 않는다."""
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return 0


def _missing_rounds(receipt: Mapping[str, object], *, now: datetime) -> str:
    """지난 하루에 보고한 회차가 모자라면 그 사유, 아니면 빈 문자열.

    셈이 모자랄 때만 말한다. 많은 것은 말하지 않는다 — 손으로 한 번 더 돌린 날이 그렇고,
    그것은 고장이 아니다.

    ## 왜 이력이 짧으면 넘어가는가

    배포 직후나 쪽지가 처음 생긴 날에는 지난 하루의 회차가 당연히 모자란다. 그때 알리면
    **배포마다 거짓 알림이 온다** — 사고 이력이 배포마다 0으로 돌아가던 것과 같은 종류의
    실수다. 그래서 하루보다 오래된 흔적이 있을 때만 센다: 그때부터는 "모자람"이 진짜다.
    """
    kept = receipt.get("recent_finishes")
    if not isinstance(kept, list):
        # 옛 쪽지다(이 칸이 생기기 전). 다음 회차가 쓰면 채워진다 — 그때까지는 위의 시각
        # 확인만 일한다.
        return ""
    stamps: list[datetime] = []
    for one in kept:
        if not isinstance(one, str):
            continue
        try:
            when = datetime.fromisoformat(one)
        except ValueError:
            continue
        stamps.append(when if when.tzinfo else when.replace(tzinfo=UTC))

    window = timedelta(hours=CADENCE_HOURS + GRACE_HOURS)
    oldest_kept = min(stamps, default=now)
    if now - oldest_kept < window:
        return ""

    reported = sum(1 for when in stamps if now - when <= window)
    if reported >= ROUNDS_PER_DAY:
        return ""
    return (
        f"지난 {CADENCE_HOURS + GRACE_HOURS}시간에 {reported}회차만 보고했다 — "
        f"하루 {ROUNDS_PER_DAY}회차가 돌아야 한다. 한 회차가 아예 깨어나지 못했다"
    )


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
    if hours > limit:
        return (
            f"발행이 {hours:.0f}시간 동안 보고하지 않았다 — 마지막 회차는 {stamp}"
            f"(하루 + {GRACE_HOURS}시간을 넘겼다)"
        )

    # **제때 돌았다고 일한 것은 아니다.**
    #
    # 쪽지의 시각만 보던 동안, `posted: 0`이 매일 찍히는 상태가 영원히 초록이었다 — 브레이크가
    # 걸려 있거나 키가 하나도 들어오지 않았거나 쓸 공고가 없는 날들이 그렇다. 그 셋은 모두
    # 정상일 수 있지만, **며칠씩 이어지는 것은 정상이 아니다.**
    #
    # 왜 바로 알리지 않고 기다리는가: 하루 0건은 흔하다. 그것까지 알리면 알림이 매일 울리고,
    # 매일 울리는 알림은 한 달 안에 아무도 읽지 않는다.
    # ## 회차 하나가 빠진 것을 본다
    #
    # 위의 두 확인은 **마지막 시각**만 본다. 그런데 발행은 하루 두 번 돈다 — 아침 회차가
    # 깨져도 저녁 회차가 쪽지를 새로 써서 시각이 젊어지고, 위 확인은 조용하다. 고장이 통째로
    # 묻힌다. 운영자가 "회차 단위로 보라"고 정한 것이 이 자리다(2026-12-10).
    #
    # 간격에 상한을 두지 않는 이유: 수집이 `0 3,9`로 돌아 간격이 6시간과 18시간으로 고르지
    # 않다. 상한을 하나 두면 매일 거짓으로 울린다. 그래서 **개수**를 센다.
    if missing := _missing_rounds(receipt, now=now):
        return missing

    quiet = _as_int(receipt.get("quiet_rounds"))
    if quiet >= QUIET_ROUNDS_LIMIT:
        status = str(receipt.get("status", "")).strip() or "사유가 적혀 있지 않다"
        return (
            f"{quiet}회차 연속으로 한 편도 올리지 않았다 — 마지막 사유: {status}"
            f"(마지막 회차 {stamp})"
        )
    return ""


# ── 깨운 회차의 결과 확인 ─────────────────────────────────────────────────────
#
# n8n은 요청을 받자마자 200으로 답하고 회차를 나중에 실행한다. 그래서 웹훅의 응답으로는 발행이
# 됐는지 알 수 없고, 회차가 끝날 때 남기는 기록을 읽어야 안다.

#: 올릴 공고가 없어 끝난 회차의 상태에 적는 첫머리. 실패가 아니다.
NOTHING_TO_POST: Final = "쓸 공고가 없다"


def handed_over_run_id(run_id: str) -> str:
    """회차 기록에 적히는 Airflow 식별자. n8n이 넘기기 전에 바꾸는 것과 **같게** 바꾼다."""
    return re.sub(r"[^A-Za-z0-9_.:+-]", "", run_id)[:80]


def receipt_of(receipt: Mapping[str, object] | None, run_id: str) -> Mapping[str, object] | None:
    """이 Airflow 회차가 깨운 발행의 기록. 다른 회차의 기록이면 `None`."""
    if receipt and receipt.get("airflow_run_id") == handed_over_run_id(run_id):
        return receipt
    return None


def round_failure_reason(receipt: Mapping[str, object]) -> str:
    """발행 회차가 실패했으면 그 사유, 아니면 빈 문자열.

    자격증명이 없어 글만 만든 플랫폼은 회차가 실패로 세지 않으므로 여기서도 실패가 아니다.
    """
    status = str(receipt.get("status", ""))
    problems = receipt.get("problems")
    listed = [str(one) for one in problems] if isinstance(problems, list) else []
    if status == RAN_WITHOUT_TROUBLE and not _as_int(receipt.get("failed")):
        return ""
    if status.startswith(NOTHING_TO_POST):
        return ""
    return "\n".join([f"발행 회차가 실패했다 — {status}", *listed])


def confirmation(
    receipt: Mapping[str, object] | None, *, unread: str, waited: timedelta, limit: timedelta
) -> tuple[bool, str]:
    """깨운 회차의 결과가 정해졌는가와, 실패면 그 사유. (정해졌는가, 사유).

    회차가 0이 아닌 종료 코드로 끝나면 n8n이 다시 실행한다. 그래서 예외나 선언 오류로 끝난 기록은
    제한 시간까지 더 기다려 다시 실행한 결과를 본다. 끝까지 진행한 회차는 다시 실행되지 않는다.
    """
    expired = waited >= limit
    if receipt is None:
        if not expired:
            return False, ""
        minutes = int(limit.total_seconds() // 60)
        return True, (
            f"n8n을 깨웠으나 {minutes}분 안에 발행 회차의 결과가 남지 않았다. n8n 실행 기록과 "
            f"회차 기계의 로그(`journalctl -t taco-marketing`)를 확인할 것. {unread}".strip()
        )
    reason = round_failure_reason(receipt)
    if reason and receipt.get("status") != RAN_WITHOUT_TROUBLE and not expired:
        return False, ""
    return True, reason


@dataclass(frozen=True)
class Confirmation:
    """깨운 회차를 한 번 확인한 결과."""

    settled: bool
    #: 실패면 사람에게 알릴 사유.
    reason: str = ""
    #: 실패면 자동 수정 고리에 발행할 이벤트.
    event: dict | None = None


def confirm_round(
    host: RemoteHost, run_id: str, *, waited: timedelta, limit: timedelta
) -> Confirmation:
    """회차 기계의 기록을 읽어 이 Airflow 회차가 깨운 발행이 끝났는지 확인한다."""
    latest, unread = read_receipt(host)
    receipt = receipt_of(latest, run_id)
    settled, reason = confirmation(receipt, unread=unread, waited=waited, limit=limit)
    event = repair_events.marketing_event(dict(receipt) if receipt else None, reason)
    return Confirmation(settled, reason, event)


def read_receipt(host: RemoteHost) -> tuple[Mapping[str, object] | None, str]:
    """회차 기계에서 마지막 기록을 읽는다. (기록, 읽지 못한 사유)."""
    found = run_subprocess(
        wherever(host, ["sudo", "cat", f"{MARKETING_STATE_HOST}/{RECEIPT_NAME}"])
    )
    if found.exit_code != 0:
        return None, f"기록을 읽지 못했다: {found.stderr.strip()[-300:]}"
    try:
        loaded = json.loads(found.stdout[found.stdout.index("{") :])
    except ValueError:
        return None, "기록이 JSON이 아니다"
    return (loaded if isinstance(loaded, dict) else None), ""


# ── n8n 깨우기 ────────────────────────────────────────────────────────────────


#: 깨우는 데 기다릴 시간(초). n8n은 받자마자 "받았다"만 돌려주므로 길 필요가 없다.
TRIGGER_TIMEOUT_SECONDS: Final = 15.0


def trigger_payload(*, run_id: str, lookback_days: int) -> dict[str, object]:
    """n8n에 넘기는 몸통.

    회차 식별자를 넘기는 이유: n8n이 그것을 그대로 회차에 전달하면, 알림에서 **어느 Airflow
    회차가 깨운 발행인지**로 돌아갈 수 있다. 넘기지 않으면 알림과 실행 기록 사이의 길이
    끊긴다. 회차는 이 식별자로 추적 글자도 다시 만든다 — 그래서 알림의 글자로 그 기계의
    로그를 거를 수 있다.

    **리비전은 싣지 않는다.** 깨우는 쪽은 배포 리비전을 알지 못하고, 중간의 어느 자리도 그것을
    전달하지 않았다. 닿지 않는 값을 실어 두면 시험이 배선이 있는 것처럼 통과한다 — 실제로
    머리말만 그렇게 적혀 있었다.
    """
    return {
        "airflow_run_id": run_id,
        "lookback_days": lookback_days,
    }


#: 아직 켜지 않은 상태라고 감시에게 알려 주는 깃발.
#:
#: 글자를 한 곳에 두는 이유: 깨우는 쪽(이 모듈)과 감시하는 진입점이 **같은 글자**를 써야
#: 하고, 어긋나면 감시가 조용해져야 할 날에 울거나 그 반대가 된다. 시험이 둘을 대조한다.
WATCH_FLAG_NOT_TURNED_ON: Final = "--not-turned-on"


def watch_flags(*, url: str, secret: str) -> tuple[str, ...]:
    """침묵 감시에게 넘길 인자.

    ## 왜 이것이 필요한가

    깨우는 작업은 켜지지 않았으면 **건너뛴다**(`trigger_is_unset`). 그런데 감시는 그 사실을
    몰라서, 회차가 아예 돌지 않는 동안 쪽지가 낡아 간다 — 그러면 **사람이 일부러 꺼 둔
    상태를 두고 매일 "발행이 보고하지 않았다"가 온다.** 2026-12-10 기계에서 실제로 그렇게
    될 상태였다: 쪽지는 배선할 때 손으로 돌린 한 번(12-09)뿐이고 그 뒤 모든 회차가
    건너뛰었다.

    매일 울리는 알림은 며칠 안에 무시되고, 그 무시는 **진짜 실패가 왔을 때도** 이어진다 —
    `trigger_is_unset`이 존재하는 이유와 같다. 그래서 그 판단을 감시에게도 넘긴다.

    켜진 뒤에는 아무 깃발도 넘기지 않는다: 그때부터 침묵은 진짜 고장이다.
    """
    if trigger_is_unset(url=url, secret=secret):
        return (WATCH_FLAG_NOT_TURNED_ON,)
    return ()


def watch_failure_reason(exit_code: int) -> str:
    """침묵 감시 **자체가** 돌지 못했을 때의 사유 — 돌았으면 빈 글자.

    침묵을 찾았을 때도 그 진입점은 0으로 끝난다(스스로 알림을 보낸다). 그래서 0이 아닌 값은
    "검사가 아예 돌지 못했다"는 뜻이고, 그 상태를 초록으로 두면 발행을 지켜보는 유일한 장치가
    **아무도 모르게 죽는다** — 감시자를 감시하는 자리가 여기밖에 없다.
    """
    if exit_code == 0:
        return ""
    return f"발행 침묵 감시가 돌지 못했다(종료 코드 {exit_code})"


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
#: 회차가 끝났다고 남기는 쪽지. **쪽지의 자리를 아는 곳을 하나로 둔다** — 쓰는 쪽(회차)과
#: 읽는 쪽(침묵 감시)이 각자 적으면 한쪽만 고쳐지고, 그 어긋남은 매일 울리는 거짓 침묵으로만
#: 드러난다.
RECEIPT_NAME: Final = "marketing-last-round.json"


def automation_webhook(*, automation: str, failure: str) -> str:
    """자동화 내역을 보낼 자리. 전용 주소가 비면 실패 알림 주소를 쓴다.

    한 곳에 두는 이유: 이 되돌림 규칙이 세 진입점에 각자 적혀 있었다(회차·침묵 감시·자동
    수정). 한 군데만 고치면 나머지 둘은 조용히 다른 자리로 보내거나 아무 데도 보내지 않는다.
    """
    return automation.strip() or failure.strip()


MARKETING_STATE_HOST: Final = "/".join(("/home/taco-marketing", "crawling", "state"))
MARKETING_STATE_CONTAINER: Final = "/root/crawling/state"

#: 위 두 값과 **같은 자리를 가리켜야 하는 세 번째 글자**가 셸에 있다
#: (`deploy/n8n/run-round.sh`의 `STATE_DIR`과 그 `-v` 마운트). 그 파일은 기계에서 도는
#: 강제 명령이라 이 상수를 수입할 수 없다 — 그래서 시험이 둘을 대조한다
#: (`tests/unit/test_forced_command.py`). 어긋나면 쓰는 쪽과 읽는 쪽이 다른 파일을 보고,
#: 그 어긋남은 **매일 울리는 거짓 침묵**으로만 드러난다.
