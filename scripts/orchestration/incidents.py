"""사고를 **세어 둔다** — 같은 고장이 몇 번째인지, 며칠째인지 말하기 위해.

## 왜 이 자리가 필요한가

알림은 사고 하나하나를 잘 말한다. 그런데 **같은 고장이 날마다 돌아오는 것**을 말하는 자리가
없었다. 사람은 알림 열 통을 열 개의 사고로 읽고, 열 번째 통에서야 "이거 전에도 봤는데"를
떠올린다. 그 사이의 아흐레가 손해다.

그래서 지문(`IncidentReport.signature`)별로 세고, 알림에 한 줄을 붙인다 — "같은 지문 10번째,
처음 본 날 12-01". 자동 수정이 하나도 없어도 이 한 줄만으로 값이 있다.

## 왜 파일인가, 왜 데이터베이스가 아닌가

이 모듈은 **오케스트레이터 환경에서 돈다.** 그 환경은 이 저장소의 의존성을 쓸 수 없고
(`requirements-airflow.txt`), 그래서 드라이버가 없다. 상시 프로세스를 하나 더 켜는 것도
비용이라 하지 않기로 되어 있다.

남는 것은 **그 기계의 파일**이다. 한 줄에 한 사고(JSONL), 덧붙이기만 한다 — 같은 파일을 두
작업이 동시에 열어도 한 줄은 쪼개지지 않는다(한 번의 `write`로 쓴다).

그 대가를 적어 둔다: **기계를 다시 만들면 이력이 사라진다.** 지금 쓰는 곳이 "며칠째인가"를
말하는 일뿐이라 그 손실이 치명적이지 않아 받아들인다. 이력 자체가 자산이 되는 단계(수정 이력을
근거로 삼는 3단계)에 가면 그때 옮긴다.

## 오래된 줄은 지운다

무한히 늘면 읽는 데 시간이 들고, 그 시간은 **실패를 알리는 길 위**에 있다. 보존 기간은
`docs/error-handling-and-logging.md`의 보존 표가 소유한다.
"""

from __future__ import annotations

import datetime as dt
import json
import pathlib
from dataclasses import dataclass
from typing import Final

#: 이력 파일. 오케스트레이터 기계의 상태 폴더에 둔다.
#:
#: 환경값으로 받지 않는 이유: 이 저장소에서 환경값은 `Settings` 한 곳에서만 읽고, 그것을
#: 불러올 수 없는 환경(오케스트레이터)에서는 **그 환경의 한 곳**이 읽는다
#: (`dags/_config.py`). 여기서 하나 더 읽으면 읽는 자리가 늘고, 그 대가로 얻는 것은
#: "기계마다 경로를 바꿀 수 있다"뿐인데 기계는 셋 다 같은 배치로 만들어진다.
#: 바꿀 필요가 생기면 부르는 쪽이 `ledger=`로 넘긴다.
#:
#: ## 왜 `/opt/airflow` 아래인가
#:
#: 이 파일은 **배포를 넘어 살아야 한다** — 보존 표는 90일을 적고 있고, 되돌아온 고장을
#: 세는 일("같은 지문 10번째")은 그 90일이 실제로 있을 때만 뜻이 있다.
#:
#: 오케스트레이터 컨테이너에서 호스트로 이어진 자리는 `/opt/airflow` 하나뿐이다
#: (`scripts/gcp_deploy_airflow.sh`의 `-v …/state:/opt/airflow`). 홈 디렉터리는 이어져
#: 있지 않다 — 거기 두었을 때 이력은 **배포마다 0으로 돌아갔고**, 그러면 세 번째 재발도

#: 줄 바꿈. 글자로 적는 이유는 이 저장소의 다른 표준 라이브러리 모듈과 같다 —
#: 역슬래시가 도구를 지나며 사라지는 일이 있었다.
NEWLINE = chr(10)
#: 늘 "처음"으로 보인다. 그 거짓은 조용하다: 셈이 1이어도 알림은 정상으로 보인다.
DEFAULT_LEDGER: Final = pathlib.Path("/opt/airflow/state/incidents.jsonl")

#: 이 기간이 지난 줄은 쓸 때 함께 버린다. 숫자의 근거는 보존 표가 소유한다.
RETENTION_DAYS: Final = 90

#: 한 번에 읽는 줄 수 상한. 파일이 어떤 이유로 비정상적으로 커졌을 때, **읽기가 실패를 알리는
#: 길을 막는 것**을 피한다. 넘으면 뒤(최근)부터 이만큼만 본다.
MAX_LINES: Final = 20_000


@dataclass(frozen=True)
class Occurrence:
    """같은 지문이 지금까지 몇 번 있었나.

    `nth`가 이번 것을 포함한다 — 사람이 읽는 글이 "10번째"여야 하고, "앞서 9번"은 한 번 더
    더해야 알 수 있다.
    """

    signature: str
    nth: int
    first_seen: str
    #: 이번 것을 뺀, 서로 다른 날의 수. "며칠째"를 말하는 데 쓴다.
    days_seen: int

    @property
    def headline(self) -> str:
        """알림에 붙일 한 줄. 처음이면 굳이 말하지 않는다 — 모든 알림에 붙는 소음이 된다."""
        if self.nth <= 1:
            return ""
        return f"같은 지문 {self.nth}번째 (처음 {self.first_seen}, 서로 다른 날 {self.days_seen}일)"


def ledger_path(ledger: pathlib.Path | None = None) -> pathlib.Path:
    return ledger or DEFAULT_LEDGER


def _parse(line: str) -> dict[str, str] | None:
    """깨진 줄은 **버리고 넘어간다.**

    한 줄이 깨졌다고 이력 전체를 못 읽는 쪽이 더 나쁘다 — 그때는 "몇 번째"를 말하지 못하는
    것이 아니라 알림을 보내는 길이 막힌다.
    """
    try:
        loaded = json.loads(line)
    except (ValueError, TypeError):
        return None
    return loaded if isinstance(loaded, dict) else None


def _rows(path: pathlib.Path) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()[-MAX_LINES:]
    return [row for row in (_parse(line) for line in lines) if row]


def _fresh(rows: list[dict[str, str]], *, today: dt.date) -> list[dict[str, str]]:
    edge = (today - dt.timedelta(days=RETENTION_DAYS)).isoformat()
    return [row for row in rows if str(row.get("at", ""))[:10] >= edge]


def record(
    *,
    signature: str,
    title: str,
    dag: str = "",
    task: str = "",
    trace_id: str = "",
    now: dt.datetime | None = None,
    ledger: pathlib.Path | None = None,
) -> Occurrence:
    """사고 하나를 적고, **몇 번째인지** 돌려준다.

    쓰기가 실패하면 세는 일을 포기하고 "처음"으로 돌려준다 — 이 함수는 실패를 알리는 길
    위에 있고, 세는 일 때문에 알림이 막히면 손해가 거꾸로 커진다.
    """
    stamp = (now or dt.datetime.now(dt.UTC)).isoformat(timespec="seconds")
    path = ledger_path(ledger)
    try:
        rows = _fresh(_rows(path), today=dt.date.fromisoformat(stamp[:10]))
        same = [row for row in rows if row.get("signature") == signature]
        entry = {
            "at": stamp,
            "signature": signature,
            "title": title,
            "dag": dag,
            "task": task,
            "trace_id": trace_id,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        # **덧붙이기만 한다.** 전에는 보존 기간을 넘긴 줄이 있는 날에만 파일을 다시 썼는데,
        # 바로 그 날이 줄을 잃는 날이었다: 동시에 알리는 두 작업 중 하나가 읽은 뒤 다른
        # 하나가 쓰면, 먼저 쓴 줄이 통째로 사라진다. 사라지는 것은 **실패 기록**이고, 그것이
        # 사라졌다는 사실은 아무 데도 남지 않는다.
        #
        # 그래서 지우는 일은 **하루 한 번 한 곳에서만** 한다(`prune()`). 그 사이 파일이
        # 조금 길어지는 것은 읽는 쪽이 이미 기간으로 거르므로 판단을 바꾸지 않는다.
        with path.open("a", encoding="utf-8") as handle:
            handle.write(f"{json.dumps(entry, ensure_ascii=False)}" + NEWLINE)
    except OSError:
        return Occurrence(signature=signature, nth=1, first_seen=stamp[:10], days_seen=1)

    days = {str(row.get("at", ""))[:10] for row in same} | {stamp[:10]}
    first = min(str(row.get("at", ""))[:10] for row in same) if same else stamp[:10]
    return Occurrence(signature=signature, nth=len(same) + 1, first_seen=first, days_seen=len(days))


def prune(ledger: pathlib.Path | None = None) -> int:
    """보존 기간을 넘긴 줄을 버리고, 버린 개수를 돌려준다.

    ## 왜 적는 쪽이 하지 않는가

    적는 일은 아무 때나 여러 작업이 동시에 한다. 그 자리에서 파일을 다시 쓰면 동시에 쓴 줄이
    사라지고, **사라진 것이 실패 기록이라 사라졌다는 사실도 남지 않는다.** 그래서 적는 쪽은
    덧붙이기만 하고, 지우는 일은 하루 한 번 도는 한 곳이 한다(`digest_and_prune()` —
    그것을 부르는 자리는 `dags/daily_digest.py`다).

    그 하루 작업이 혼자 돈다는 보장은 오케스트레이터가 준다(같은 작업이 겹쳐 돌지 않는다).
    그보다 강한 보장이 필요해지면 잠금 파일을 둘 자리가 여기다.

    실패하면 0을 돌려준다 — 정리는 **디스크를 위한 일**이고, 그것 때문에 하루 요약이 막히면
    손해가 거꾸로 커진다.
    """
    path = ledger_path(ledger)
    try:
        rows = _rows(path)
        kept = _fresh(rows, today=dt.datetime.now(dt.UTC).date())
        if len(kept) == len(rows):
            return 0
        body = "".join(f"{json.dumps(row, ensure_ascii=False)}" + NEWLINE for row in kept)
        path.write_text(body, encoding="utf-8")
    except OSError:
        return 0
    return len(rows) - len(kept)


@dataclass(frozen=True)
class Streak:
    """같은 지문의 묶음 — 한 줄짜리 보고용."""

    signature: str
    title: str
    count: int
    days: int
    first_seen: str
    last_seen: str
    where: str

    @property
    def line(self) -> str:
        spot = f" · {self.where}" if self.where else ""
        return (
            f"{self.count}회 · 서로 다른 날 {self.days}일 "
            f"({self.first_seen}~{self.last_seen}){spot} — {self.title} [{self.signature}]"
        )


def streaks(
    *, days: int, now: dt.datetime | None = None, ledger: pathlib.Path | None = None
) -> list[Streak]:
    """최근 며칠을 지문별로 묶어, **잦은 것부터** 돌려준다.

    정렬을 서로 다른 날 수로 먼저 하는 이유: 한 번에 50번 터진 것(한 회차의 연쇄)보다 **열흘
    동안 매일 한 번 터진 것**이 사람이 손대야 하는 종류다.
    """
    today = (now or dt.datetime.now(dt.UTC)).date()
    edge = (today - dt.timedelta(days=days - 1)).isoformat()
    rows = [row for row in _rows(ledger_path(ledger)) if str(row.get("at", ""))[:10] >= edge]

    grouped: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        grouped.setdefault(str(row.get("signature", "")), []).append(row)

    found = []
    for signature, items in grouped.items():
        stamps = sorted(str(row.get("at", "")) for row in items)
        spots = {f"{row.get('dag', '')}.{row.get('task', '')}".strip(".") for row in items}
        found.append(
            Streak(
                signature=signature,
                title=str(items[-1].get("title", "")),
                count=len(items),
                days=len({stamp[:10] for stamp in stamps}),
                first_seen=stamps[0][:10],
                last_seen=stamps[-1][:10],
                where=", ".join(sorted(spot for spot in spots if spot)),
            )
        )
    return sorted(found, key=lambda streak: (streak.days, streak.count), reverse=True)


#: 요약에서 보는 기간. 2주를 쓰는 이유: 주 단위로 도는 일(주간 전수 색인)의 재발을 두 번은
#: 봐야 "되돌아온다"고 말할 수 있다.
DIGEST_DAYS: Final = 14

#: 요약에 올릴 묶음의 수 상한. 전부 올리면 길어져 받는 쪽에서 잘리고, 잘린 자리가 하필
#: 중요한 것일 수 있다. 잦은 것부터 정렬돼 있으므로 위에서 자른다.
DIGEST_LIMIT: Final = 10


def _worth_saying(streak: Streak) -> bool:
    """한 번뿐인 고장은 **이미 그때 알림이 갔다.**

    여기서 말할 값이 있는 것은 "돌아온 것"이다 — 서로 다른 날에 또 나왔거나, 하루 안에 세 번
    이상 나온 것(한 회차의 연쇄가 아니라 계속 터지는 상태).
    """
    return streak.days >= 2 or streak.count >= 3


def digest_and_prune(
    *,
    days: int = DIGEST_DAYS,
    now: dt.datetime | None = None,
    ledger: pathlib.Path | None = None,
) -> tuple[list[str], int]:
    """요약에 붙일 줄들과, 그 참에 버린 묵은 줄의 개수.

    ## 왜 둘을 한 함수로 묶는가

    순서가 중요하다 — **읽은 뒤에** 버려야 한다. 먼저 버리면 그날 요약이 어제까지의 줄을 못
    보고 나간다. 그 순서를 부르는 쪽(DAG)에 맡기면 자리마다 다르게 틀릴 수 있고, DAG는
    배선만 두는 자리여서 순서 같은 규칙을 들고 있을 곳이 아니다.

    정리를 적는 쪽에서 하지 않는 이유는 `prune()`에 적혀 있다.
    """
    lines = digest_lines(days=days, now=now, ledger=ledger)
    return lines, prune(ledger)


def digest_lines(
    *,
    days: int = DIGEST_DAYS,
    now: dt.datetime | None = None,
    ledger: pathlib.Path | None = None,
) -> list[str]:
    """요약에 붙일 줄들. 말할 것이 없으면 **빈 목록**(그때는 아무것도 보내지 않는다).

    "되돌아오는 고장이 없다"를 매일 보내지 않는 이유: 하루 요약 한 장이 이미 "길이 살아
    있다"를 말한다. 같은 말을 두 통으로 보내면 둘 다 읽히지 않게 된다.
    """
    worth = [
        streak for streak in streaks(days=days, now=now, ledger=ledger) if _worth_saying(streak)
    ]
    if not worth:
        return []
    head = f"최근 {days}일, 되돌아온 고장 {len(worth)}가지 (잦은 것부터)"
    return [head, *(f"- {streak.line}" for streak in worth[:DIGEST_LIMIT])]
