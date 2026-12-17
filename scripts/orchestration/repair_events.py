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
import itertools
import json
import pathlib
import re
from types import TracebackType
from typing import Final

from scripts.orchestration.diagnostics import redact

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

#: 실패한 소스의 출력에서 이벤트에 싣는 길이. 오류 문구는 출력의 끝에 있다.
MAX_OUTPUT_TAIL = 1_500

#: 상한에 걸려 끝난 종료 코드 → 걸린 상한.
_LIMITS: Final = {137: "memory", 124: "time"}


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
    stamp = (now or dt.datetime.now(dt.UTC)).isoformat()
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


def _limit_of(exit_code: object) -> str:
    return _LIMITS.get(exit_code, "") if isinstance(exit_code, int) else ""


def failure_event(summary: dict, *, empty: bool = False) -> dict | None:
    """수집 회차의 실패를 **기계가 읽을 수 있는 사실**로. 성공이면 `None`.

    이 함수가 **여기** 있는 이유: 무엇이 고리를 깨우는지를 정하는 자리이고, 그 결정은 고리가
    바꿀 수 없어야 한다(`fences.READ_ONLY`가 이 파일을 막는다). 처음에는 수집 쪽 모듈에 뒀는데,
    그 파일은 고리가 고쳐야 하는 자리이기도 해서 **고리가 자기를 깨우는 신호를 지울 수 있었다** —
    그 변경은 어떤 시험도 빨개뜨리지 않는다.

    사유 한 줄과 따로 두는 이유: 사람이 읽는 문장과 기계가 읽는 값은 수명이 다르다. 문장을
    다듬는 날 값까지 바뀌면 분류가 조용히 틀리기 시작하고, 그 틀림은 아무것도 실패시키지 않는다.

    `limit`을 따로 싣는 이유: 메모리나 시간 상한에 걸린 수집은 고치는 방법이 다르다. 틀린 파싱을
    찾는 것이 아니라 **같은 결과를 더 적은 메모리나 왕복으로** 만들어야 한다. 그 구분이 값에 없으면
    고리가 파서의 동작을 바꾸려 든다.
    """
    failed = summary.get("failed_sources")
    failed_sources = [str(name) for name in failed] if isinstance(failed, list) else []
    total = summary.get("total")
    empty_round = not isinstance(total, int) or total <= 0
    if not failed_sources and not empty_round:
        return None
    # 요약이 **실제로 쓰는 이름**을 읽는다: 소스별 기록은 `"sources"`에, 실패한 소스의 출력은
    # `"failure_output"`에 따로 있다. 한때 `"records"`를 읽었는데 그런 키는 없어서 프레임이
    # 언제나 비었고, 그러면 고리는 터진 자리를 모르니 **매번 손대지 않기로 했다** — 침묵이
    # 초록 알림으로 바뀐 것뿐이었다. 긁는 함수는 맞게 쓰였고 먹이가 닿지 않았다.
    records = summary.get("sources")
    outputs = summary.get("failure_output")
    outputs = outputs if isinstance(outputs, dict) else {}
    kinds: dict = {}
    per_source: list[list[dict]] = []
    if isinstance(records, list):
        for record in records:
            if not isinstance(record, dict) or record.get("ok"):
                continue
            source = str(record.get("source", ""))
            output = str(outputs.get(source) or record.get("output") or "")
            kinds[source] = {
                "exit_code": record.get("exit_code"),
                "limit": _limit_of(record.get("exit_code")),
                "failed_items": record.get("failed_items"),
                "output_tail": redact(output)[-MAX_OUTPUT_TAIL:],
            }
            # 출력에 호출 흐름이 없거나 상한에 걸린 자리가 저장·전송 쪽이어도, 원인은 그 소스가
            # 일하는 방식에 있을 수 있으므로 수집기 파일을 함께 적는다.
            per_source.append(
                frames_in(output)[:MAX_FRAMES]
                + [
                    {"file": path, "line": 1, "function": source}
                    for path in _collector_files(source)
                ]
            )
    # 여러 소스가 함께 실패하면 번갈아 담는다. 이어 붙이면 앞 소스의 깊은 흐름이 상한을 다 써
    # 뒤 소스의 자리가 하나도 남지 않는다.
    frames = [
        frame for row in itertools.zip_longest(*per_source) for frame in row if frame is not None
    ]
    return {
        "code": "COLLECTION_ROUND",
        "details": {
            "total": total,
            "failed_sources": failed_sources,
            "empty_round": empty_round,
            "sources": kinds,
        },
        # **터진 자리**가 없으면 고리는 무엇을 읽어야 할지 모르고 손대지 않기로 한다. 원격
        # 컨테이너가 남긴 역추적에서 저장소 안 자리를 긁어 온다 — 문구를 파싱하는 것이 아니라
        # 파이썬 역추적의 고정된 모양(`File "...", line N, in f`)을 읽는 것이다.
        "frames": frames[:MAX_FRAMES],
    }


def quality_event(summary: dict) -> dict | None:
    """수집 데이터의 품질 문제를 기계가 읽는 사실로. 문제가 없으면 `None`.

    예외가 없는 문제라 역추적이 없다. 원인은 그 소스의 수집기에 있으므로 수집기 파일을 적는다.
    """
    issues = summary.get("quality_issues")
    if not isinstance(issues, dict) or not issues:
        return None
    return {
        "code": "COLLECTION_QUALITY",
        "details": {"sources": {str(name): found for name, found in issues.items()}},
        "frames": [
            {"file": path, "line": 1, "function": str(name)}
            for name in issues
            for path in _collector_files(str(name))
        ][:MAX_FRAMES],
    }


#: 게시 요청을 만드는 파일. 플랫폼이 요청을 거절하면 예외가 없으므로 이 파일을 적는다.
_PUBLISHER_FILE = "src/infra/marketing/publishers.py"


def marketing_event(receipt: dict | None, reason: str) -> dict | None:
    """발행 회차의 실패를 기계가 읽는 사실로. 실패가 아니면 `None`.

    회차가 예외로 끝났으면 회차가 기록한 예외를 그대로 쓴다. 결과를 남기지 않은 회차는 어느
    코드가 실패했는지 알 수 없으므로 파일을 적지 않는다 — 고리는 손대지 않고 사람에게 알린다.
    """
    if not reason:
        return None
    if receipt is None:
        return {"code": "MARKETING_ROUND_MISSING", "message": reason, "details": None, "frames": []}
    error = receipt.get("error")
    if isinstance(error, dict):
        return {**error, "details": error.get("details") or {"reason": reason}}
    return {
        "code": "MARKETING_PUBLISH_FAILED",
        "message": reason,
        "details": {"problems": receipt.get("problems") or [reason]},
        "frames": [{"file": _PUBLISHER_FILE, "line": 1, "function": "publish"}],
    }


def _collector_files(source: str) -> list[str]:
    """그 소스의 수집기 파일. 한 파일짜리와 `<소스>/parser.py` 모양의 패키지를 모두 찾는다."""
    collectors = REPO_ROOT / "src" / "collectors"
    found = sorted(collectors.rglob(f"{source}.py")) or [
        path
        for name in ("parser.py", "collector.py")
        for path in sorted(collectors.glob(f"*/{source}/{name}"))
    ]
    return [path.relative_to(REPO_ROOT).as_posix() for path in found]


#: 파이썬 역추적 한 줄의 모양. 이 모양은 언어가 정한 것이라 문구처럼 다듬어지지 않는다.
#: `line N` 뒤에 쉼표가 없는 것은 `faulthandler`가 적은 줄이다(`scripts/limit_watch.py`).
_TRACEBACK_LINE = re.compile(r'File "([^"]+)", line (\d+)(,?) in (\S+)')

#: `faulthandler`가 호출 흐름 하나를 시작하는 줄.
_DUMP_HEADER = "(most recent call first):"


def frames_in(output: str) -> list[dict]:
    """원격 컨테이너가 남긴 출력에서 **저장소 안** 호출 자리를 긁어 온다.

    고쳐야 할 곳이 터진 자리이므로 그쪽부터 돌려준다. 역추적은 터진 자리를 가장 뒤에 적어 뒤집고,
    `faulthandler`는 가장 앞에 적으므로 그대로 둔다. 상한에 걸린 기록이 여럿이면 마지막 것이 끝나기
    직전의 자리다.
    """
    raised: list[dict] = []
    dumped: list[dict] = []
    last_dump = output.rfind(_DUMP_HEADER)
    for match in _TRACEBACK_LINE.finditer(output):
        path = _inside_repo(match.group(1))
        if not path:
            continue
        frame = {"file": path, "line": int(match.group(2)), "function": match.group(4)}
        if match.group(3):
            raised.append(frame)
        elif match.start() > last_dump:
            dumped.append(frame)
    return list(reversed(raised)) + dumped


#: 저장소 안이라고 볼 수 있는 첫 칸. 컨테이너 안의 저장소 뿌리는 이 기계의 뿌리와 다르므로
#: (`/repo/src/...`) 이 기계 경로를 기준으로 떼면 **아무 프레임도 남지 않는다** — 그러면 고리는
#: 터진 자리를 모른 채 손대지 않기로 하고, 그 침묵이 "고칠 것이 없었다"처럼 보인다.
_REPO_SEGMENTS = ("src/", "scripts/", "dags/", "tests/", "deploy/", "docs/")


def _inside_repo(path: str) -> str:
    """어느 기계의 경로든 저장소 안 상대 경로로. 저장소 밖이면 빈 글자."""
    normalized = path.replace("\\", "/")
    for segment in _REPO_SEGMENTS:
        at = normalized.find("/" + segment)
        if normalized.startswith(segment):
            return normalized
        if at >= 0:
            return normalized[at + 1 :]
    return ""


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
) -> list[tuple[int, dict[str, object]]]:
    """아직 고리가 보지 않은 이벤트들, 발행된 순서로.

    각 항목은 `(줄 수, 이벤트)`다. 줄 수는 읽은 자리에서 **그 이벤트까지 포함한** 줄의 수이고,
    집은 쪽은 그만큼 표식을 옮긴다.

    줄 수를 함께 돌려주는 이유: 읽히지 않는 줄(모양이 깨진 줄)은 건너뛰므로, 집은 **이벤트 수**로
    표식을 옮기면 깨진 줄이 하나 섞였을 때 그 뒤 이벤트가 다시 맨 앞에 남아 매 회차 다시 읽힌다.
    세는 단위가 줄이면 그런 일이 없다.
    """
    path = ledger or DEFAULT_LEDGER
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    fresh = lines[_read_count(marker or DEFAULT_MARKER) :]
    events: list[tuple[int, dict]] = []
    for position, line in enumerate(fresh, start=1):
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            events.append((position, parsed))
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
