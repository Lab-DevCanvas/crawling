"""
고리를 깨우는 **기계용 이벤트**를 발행하고 읽는다 — 사람용 알림과 같은 사실, 다른 경로.

역할/범위: 터진 예외 하나를 기계가 읽는 값(`code`·`http_status`·`details`·호출 흐름)으로
바꿔 한 줄씩 덧붙이고, 아직 읽지 않은 줄을 돌려준다. 판정은 하지 않는다 — 그 신호를 고칠지는
`src/core/services/repair/classify.py`가 정한다.

## 왜 사람용 알림을 파싱하지 않는가

알림 문구는 **사람이 읽기 좋게 바뀌어야 하는 것**이다. 그것을 기계 계약으로 쓰면 문구를 다듬는
순간 고리가 조용히 깨진다 — 아무 오류도 나지 않고, 고리가 깨어나지 않는 것만 달라진다. 그래서
같은 사실을 두 경로로 낸다: 사람에게는 문장으로, 고리에게는 값으로.

## 왜 죽음 경로에서만 발행하는가

실패하는 길이 둘이다. 판정 작업이 **사유 한 문장**을 만들어 올리는 길과, 작업이 **예외로
죽는** 길이다. 발행은 뒤쪽에서만 한다 — 앞쪽이 들고 있는 것은 사람이 읽는 문장이고, 그것을
값으로 되돌리려면 문장을 파싱해야 한다. 그것이 바로 위에서 하지 않기로 한 일이다.

그리고 고리가 고칠 종류가 뒤쪽에 있다. 판정 실패는 "수집 결과가 나빴다" 같은 **상태**이고
(사람이 보는 것이 맞다), 예외로 죽는 것은 코드·설정·의존성 쪽이다.

## 왜 파일이고, 왜 읽은 자리를 따로 적는가

오케스트레이터 환경에는 이 저장소의 드라이버가 없다(`scripts/orchestration/incidents.py`의
같은 절). 남는 것은 그 기계의 파일이고, 한 줄에 한 사건(JSONL)으로 덧붙이기만 한다.

읽은 자리를 **옆 파일에 숫자로** 적는다. 줄에 표식을 달면 읽을 때마다 파일 전체를 다시 쓰게
되고, 그 쓰기가 실패를 알리는 길 위에서 일어난다. 숫자 하나를 쓰는 쪽은 그 길을 건드리지
않는다.
"""

from __future__ import annotations

import datetime as dt
import json
import pathlib
from types import TracebackType
from typing import Final

#: 이 파일은 `<저장소>/scripts/orchestration/`에 있다.
REPO_ROOT: Final = pathlib.Path(__file__).resolve().parents[2]

#: 발행된 이벤트가 쌓이는 자리와 어디까지 읽었는지 적는 자리.
#:
#: `incidents.jsonl`과 같은 폴더를 쓰는 이유는 같다 — 컨테이너에서 호스트로 이어진 자리가
#: `/opt/airflow` 하나뿐이고, 배포를 넘어 살아야 한다.
DEFAULT_LEDGER: Final = pathlib.Path("/opt/airflow/state/repair-events.jsonl")
DEFAULT_MARKER: Final = pathlib.Path("/opt/airflow/state/repair-events.read")

NEWLINE = chr(10)

#: 한 이벤트에 담을 호출 흐름의 깊이. 터진 자리에 가까운 쪽부터 센다.
MAX_FRAMES = 20


def _relative(path: str) -> str:
    """저장소 안의 파일이면 뿌리에서의 경로로. 밖이면 그대로 둔다 — 그 자리가 저장소 밖이라는
    사실 자체가 판정에 쓰인다(`diagnose.fix_target_missing`)."""
    try:
        return pathlib.Path(path).resolve().relative_to(REPO_ROOT).as_posix()
    except (ValueError, OSError):
        return path


def frames_of(traceback: TracebackType | None) -> list[dict[str, object]]:
    """호출 흐름을 **터진 자리부터** 담는다.

    역추적은 부른 쪽에서 터진 쪽 순서로 이어져 있다. 뒤집어 담는 이유: 맥락을 모으는 쪽이 앞에서
    부터 상한까지 자르고(`diagnose.context_plan`), 고장에 가까운 자리가 고칠 자리에 가깝다.
    """
    collected: list[dict[str, object]] = []
    while traceback is not None:
        frame = traceback.tb_frame
        collected.append(
            {
                "file": _relative(frame.f_code.co_filename),
                "line": traceback.tb_lineno,
                "function": frame.f_code.co_name,
            }
        )
        traceback = traceback.tb_next
    return list(reversed(collected))[:MAX_FRAMES]


def from_exception(
    error: BaseException,
    *,
    trace_id: str = "",
    dag: str = "",
    task: str = "",
    now: dt.datetime | None = None,
) -> dict[str, object]:
    """터진 예외 하나를 기계가 읽는 이벤트로.

    `code`·`http_status`·`details`를 `getattr`로 꺼내는 이유: `AppError` 계층 밖에서 터진
    예외(제삼자 라이브러리, 표준 예외)도 발행해야 한다. 값이 없는 것은 **없음으로 남기고**
    추측해 채우지 않는다 — 분류가 "모르는 것은 시도한다"로 다루므로, 채워 넣으면 그 자리의
    판정이 추측 위에 선다.
    """
    stamp = (now or dt.datetime.now(dt.timezone.utc)).isoformat()
    status = getattr(error, "http_status", None)
    details = getattr(error, "details", None)
    return {
        "at": stamp,
        "trace_id": trace_id,
        "dag": dag,
        "task": task,
        "exception": type(error).__name__,
        "code": str(getattr(error, "code", "") or ""),
        "http_status": int(status) if isinstance(status, int) else None,
        "details": details if isinstance(details, dict) else None,
        "message": str(error)[:500],
        "frames": frames_of(error.__traceback__),
    }


def fingerprint(event: dict) -> str:
    """같은 고장인가를 가르는 지문.

    시도 횟수 상한은 **한 고장당** 세야 뜻이 있다. 회차마다 새로 세면 상한은 영원히 닿지 않고,
    전부를 한 통에 세면 서로 다른 고장이 서로의 시도를 깎는다. 오류 종류와 **터진 첫 자리**로
    가르는 이유: 같은 코드가 다른 파일에서 터지면 고쳐야 할 것이 다르다.

    추적 식별자를 쓰지 않는 이유: 그것은 회차마다 다르다 — 그것으로 세면 늘 첫 시도다.
    """
    frames = event.get("frames") or []
    first = frames[0] if isinstance(frames, list) and frames else {}
    where = ""
    if isinstance(first, dict):
        where = f"{first.get('file', '')}:{first.get('function', '')}"
    return f"{event.get('code', '')}|{event.get('http_status', '')}|{where}"


def publish(event: dict[str, object], ledger: pathlib.Path | None = None) -> bool:
    """이벤트 한 줄을 덧붙인다. 썼으면 `True`.

    **실패를 올리지 않는다.** 이 호출은 실패를 알리는 길 위에 있고, 여기서 터지면 사람용 알림도
    함께 잃는다. 발행이 안 된 것은 고리가 깨어나지 않는 것으로 드러나고, 그쪽이 알림을 잃는
    것보다 가볍다.
    """
    path = ledger or DEFAULT_LEDGER
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event, ensure_ascii=False) + NEWLINE)
        return True
    except OSError:
        return False


def _read_count(marker: pathlib.Path) -> int:
    try:
        return int(marker.read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError):
        return 0


def unread(
    ledger: pathlib.Path | None = None, marker: pathlib.Path | None = None
) -> list[dict[str, object]]:
    """아직 고리가 보지 않은 이벤트들, 발행된 순서로.

    읽히지 않는 줄(모양이 깨진 줄)은 건너뛰지만 **읽은 수에는 센다** — 세지 않으면 그 한 줄이
    영원히 맨 앞에 남아 같은 줄을 매 회차 다시 읽는다.
    """
    path = ledger or DEFAULT_LEDGER
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    fresh = lines[_read_count(marker or DEFAULT_MARKER) :]
    events = []
    for line in fresh:
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            events.append(parsed)
    return events


def mark_read(
    consumed: int,
    ledger: pathlib.Path | None = None,
    marker: pathlib.Path | None = None,
) -> int:
    """**집은 수만큼** 읽은 자리를 앞으로 옮긴다. 옮겨진 자리를 돌려준다.

    `consumed`를 요구하는 이유: 처음에는 발행된 줄 수 전체를 적었다. 그러면 한 회차가 하나만
    집는 설계(한 고장에 상한 n을 지키기 위한 것)와 겹쳐 **나머지가 영구히 사라진다** — 세 개가
    쌓인 회차에서 둘이 조용히 없어진다. 그 유실은 아무것도 실패시키지 않으므로 드러나지 않는다.

    **회차를 시작할 때 옮긴다.** 끝에 옮기면 회차가 중간에 죽을 때 같은 이벤트로 다시 깨어나고,
    그 반복은 상한(`budget.MAX_ATTEMPTS`) 밖에서 돌기 때문에 멈추지 않는다.
    """
    path = ledger or DEFAULT_LEDGER
    target = marker or DEFAULT_MARKER
    total = (
        len(path.read_text(encoding="utf-8", errors="replace").splitlines())
        if path.is_file()
        else 0
    )
    moved = min(_read_count(target) + max(consumed, 0), total)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(str(moved), encoding="utf-8")
    return moved
