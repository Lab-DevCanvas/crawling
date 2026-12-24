"""오케스트레이터 기계의 두 컨테이너(Airflow·n8n)가 **멈춰 있으면 다시 띄우고** 알린다.

실행(그 기계에서, systemd 타이머가 1분마다 부른다):
    /usr/bin/python3 /opt/taco-airflow/current/scripts/watch_orchestrator_machine.py

## 왜 재시작 정책만으로는 모자라는가

`--restart unless-stopped`는 **죽은** 컨테이너만 되살린다. 프로세스는 살아 있는데 일을 하지 않는 상태
(스케줄러가 멈춰 심장박동이 끊김, 메모리 부족으로 응답하지 않음)는 Docker에게 정상으로 보인다. 그동안
화면은 열릴 수도 있고, 수집도 알림도 조용히 멈춘다. 알림을 보내는 쪽이 함께 멈추기 때문이다.

그래서 컨테이너 **밖에서** 묻는다. Airflow는 자기 상태 주소가 DB·스케줄러·DAG 처리기의 심장박동을
말해 주고, n8n은 응답 여부를 본다.

## 언제 다시 띄우는가

한 번의 실패로 띄우지 않는다. 바쁜 순간의 느린 응답을 멈춤으로 읽으면 돌고 있는 회차를 끊는다.
컨테이너마다 정한 횟수만큼 **연달아** 실패해야 한다. 막 뜬 컨테이너는 세지 않고, 다시 띄운 지 한 시간
안에 또 멈추면 띄우지 않고 알리기만 한다 — 띄워서 낫지 않는 고장을 되풀이하지 않기 위해서다.

내려가 있는 컨테이너는 띄우지 않는다. 죽은 것은 재시작 정책이 되살리므로, 이 감시가 볼 때까지 내려가
있다면 사람이 멈춘 것이다. 그 사실만 한 번 알린다.

이 저장소의 의존성이 없는 기계에서 돌므로 표준 라이브러리만 쓴다.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.console import force_utf8_output  # noqa: E402
from scripts.orchestration.diagnostics import redact  # noqa: E402
from scripts.orchestration.error_events import ErrorEvents  # noqa: E402
from scripts.orchestration.notifications import (  # noqa: E402
    Attachment,
    LinkBases,
    Severity,
    WebhookTarget,
    notify,
)

force_utf8_output()

#: 상태 주소가 답하기를 기다리는 시간.
PROBE_TIMEOUT_SECONDS = 15
#: 뜬 지 이만큼 지나지 않은 컨테이너는 판정하지 않는다. Airflow는 DB 이전부터 하므로 뜨는 데 몇 분이 걸린다.
GRACE_SECONDS = 300
#: 다시 띄운 뒤 이 시간 안에 또 멈추면 띄우지 않고 알리기만 한다.
COOLDOWN_SECONDS = 3600
LOG_TAIL_LINES = 80

WAIT, RESTART, REPORT = "wait", "restart", "report"


def airflow_problem(body: str) -> str:
    """상태 응답에서 멈춘 구성요소를 읽는다. 모두 건강하면 빈 글자.

    triggerer는 이 저장소가 띄우지 않으므로 보지 않는다.
    """
    try:
        payload = json.loads(body)
        sick = [
            part
            for part in ("metadatabase", "scheduler", "dag_processor")
            if payload[part]["status"] != "healthy"
        ]
    except (ValueError, KeyError, TypeError):
        return "상태 응답을 읽을 수 없다"
    return f"심장박동이 끊겼다({', '.join(sick)})" if sick else ""


@dataclass(frozen=True)
class Watched:
    """지켜보는 컨테이너 하나."""

    name: str
    url: str
    #: 연달아 이만큼 실패하면 멈춘 것으로 본다. 타이머가 1분마다 돌므로 분과 같다.
    limit: int
    judge: Callable[[str], str] = lambda body: ""


WATCHED = (
    # 다시 띄우면 돌고 있는 작업이 끊기므로 n8n보다 오래 기다린다.
    Watched(
        "taco-airflow",
        "http://127.0.0.1:8080/api/v2/monitor/health",
        limit=10,
        judge=airflow_problem,
    ),
    Watched("taco-n8n", "http://127.0.0.1:5678/healthz", limit=5),
)


def decide(
    seen: dict[str, float], problem: str, *, running: bool, uptime: float, limit: int, now: float
) -> tuple[dict[str, float], str]:
    """지금까지 센 것과 이번 관측으로 할 일을 정한다. 새로 센 값과 할 일을 돌려준다."""
    if not problem or (running and uptime < GRACE_SECONDS):
        return {**seen, "failures": 0}, WAIT
    failures = int(seen.get("failures", 0)) + 1
    counted = {**seen, "failures": failures}
    if failures != limit:
        # 상한을 넘긴 뒤에는 다시 하지 않는다. 같은 알림이 1분마다 가지 않게 한다.
        return counted, WAIT
    if not running or now - seen.get("restarted_at", 0) < COOLDOWN_SECONDS:
        return counted, REPORT
    return {"failures": 0, "restarted_at": now}, RESTART


def _docker(*arguments: str, timeout: int = 60) -> str:
    """`docker`를 부르고 출력을 돌려준다. 실패하면 빈 글자."""
    try:
        done = subprocess.run(  # noqa: S603 - 인자를 목록으로 넘긴다
            ["docker", *arguments],  # noqa: S607
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def container_state(name: str, *, now: float) -> tuple[bool, float]:
    """돌고 있는가, 뜬 지 몇 초인가."""
    status, _, started = _docker(
        "inspect", "-f", "{{.State.Status}} {{.State.StartedAt}}", name
    ).partition(" ")
    if status != "running":
        return False, 0
    # 도커는 나노초까지 적는데 파이썬은 마이크로초까지만 읽는다. 초까지만 쓴다.
    return True, now - datetime.fromisoformat(f"{started[:19]}+00:00").timestamp()


def probe(one: Watched) -> str:
    """상태 주소를 읽어 문제를 말한다. 문제가 없으면 빈 글자."""
    try:
        with urllib.request.urlopen(one.url, timeout=PROBE_TIMEOUT_SECONDS) as response:  # noqa: S310
            return one.judge(response.read().decode("utf-8", "replace"))
    except (OSError, ValueError) as error:
        return f"상태 주소가 답하지 않는다({type(error).__name__})"


def _load(path: Path) -> dict[str, dict[str, float]]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _tell(one: Watched, problem: str, outcome: str, logs: str) -> None:
    """알림 주소는 환경에서 읽는다. 이 기계에는 저장소의 설정 계층을 올릴 의존성이 없다."""
    delivery = notify(
        WebhookTarget(
            url=os.environ.get("FAILURE_WEBHOOK_URL", ""),
            bases=LinkBases.from_mapping(os.environ),
            errors=ErrorEvents.from_mapping(os.environ),
        ),
        f"{one.name} 멈춤 감지",
        [f"{problem} — {one.limit}분 동안 이어졌다", outcome],
        Severity.WARNING,
        attachments=(Attachment(name=f"{one.name}.txt", text=redact(logs) or "(로그 없음)"),),
        track=True,
    )
    print(f"[watch] 알림: {delivery.value}")


def check(one: Watched, seen: dict[str, float], *, now: float, dry_run: bool) -> dict[str, float]:
    """컨테이너 하나를 보고, 필요하면 다시 띄운다. 새로 센 값을 돌려준다."""
    running, uptime = container_state(one.name, now=now)
    problem = probe(one) if running else "컨테이너가 내려가 있다"
    counted, action = decide(
        seen, problem, running=running, uptime=uptime, limit=one.limit, now=now
    )
    if problem:
        print(f"[watch] {one.name}: {problem} (연속 {int(seen.get('failures', 0)) + 1}회)")
    if action == WAIT or dry_run:
        return counted
    # 다시 띄우기 전에 받는다. 멈춘 이유는 멈추기 직전의 줄에 있다.
    logs = _docker("logs", "--tail", str(LOG_TAIL_LINES), one.name)
    if action == RESTART:
        restarted = _docker("restart", "--time", "30", one.name, timeout=120)
        outcome = "다시 띄웠다" if restarted else "다시 띄우지 못했다. 사람이 봐야 한다"
    elif running:
        outcome = "다시 띄운 지 한 시간이 안 돼 또 멈췄다. 띄워서 낫지 않으므로 사람이 봐야 한다"
    else:
        outcome = "일부러 멈춘 것이 아니면 `docker start`로 띄워야 한다"
    print(f"[watch] {one.name}: {outcome}")
    _tell(one, problem, outcome, logs)
    return counted


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="멈춘 Airflow·n8n을 찾아 다시 띄운다")
    parser.add_argument("--dry-run", action="store_true", help="다시 띄우지도 알리지도 않는다")
    args = parser.parse_args(argv)

    path = Path(os.environ.get("STATE_DIRECTORY", "/var/lib/taco-watch")) / "state.json"
    before = _load(path)
    now = time.time()
    after = {
        one.name: check(one, before.get(one.name, {}), now=now, dry_run=args.dry_run)
        for one in WATCHED
    }
    if not args.dry_run:
        path.write_text(json.dumps(after), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
