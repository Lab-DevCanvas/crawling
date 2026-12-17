"""
컨테이너가 메모리·시간 상한에 걸리기 직전에 **실행하던 자리**를 표준 오류에 남긴다.

역할/범위: 배치 진입점이 시작할 때 `watch_limits()`를 한 번 부른다. 상한을 바꾸거나 작업을 멈추지
않는다 — 상한에 걸린 뒤에는 남길 기회가 없는 정보를 미리 적을 뿐이다.

커널의 강제 종료(137)는 프로세스에 아무 말도 남기지 않고, 시간 제한의 종료 요청(124)도 기본
동작은 조용한 종료다. 그러면 알림에는 종료 코드만 실리고, 자동 수정 고리는 어느 코드를 읽어야
하는지 몰라 손대지 못한다.

호출 흐름은 `faulthandler`가 적는다. 파이썬 코드로 적는 처리기는 인터프리터가 다음 명령으로
넘어가야 실행되는데, 메모리를 한꺼번에 쓰는 자리는 대개 C 함수 하나(정규식, 해석기) 안이라 그 전에
프로세스가 죽는다. 같은 이유로 메모리를 재는 일도 스레드가 아니라 **자식 프로세스**가 한다.

적히는 모양은 `scripts/orchestration/repair_events.py`의 `frames_in`이 읽는다.
"""

from __future__ import annotations

import faulthandler
import os
import signal
import sys
import time
from collections.abc import Callable
from pathlib import Path

#: 컨테이너 안에서 보이는 자기 제한(cgroup v2).
CGROUP = Path("/sys/fs/cgroup")

#: 이 비율을 넘을 때마다 한 번씩 적는다. 처음 값은 빠르게 늘어나는 경우를, 나중 값은 죽기 직전
#: 자리를 잡는다.
THRESHOLDS = (0.75, 0.9)

#: 재는 간격(초). 400MB 상한에서 초당 600MB로 늘어도 첫 비율과 상한 사이에 한 번은 잰다.
INTERVAL_SECONDS = 0.1

#: `timeout` 명령이 시간 초과에 쓰는 종료 코드.
TIME_LIMIT_EXIT_CODE = 124

#: 상한 때문에 적은 글의 머리말.
LABEL = "[limit_watch]"


def memory_limit(cgroup: Path = CGROUP) -> int | None:
    """이 컨테이너의 메모리 상한(바이트). 상한이 없거나 읽을 수 없으면 `None`."""
    try:
        return int((cgroup / "memory.max").read_text(encoding="ascii"))
    except (OSError, ValueError):
        return None


def memory_in_use(cgroup: Path = CGROUP) -> int:
    """되돌려 받을 수 없는 메모리(바이트). 파일 캐시는 상한에 닿으면 비워지므로 세지 않는다."""
    for line in (cgroup / "memory.stat").read_text(encoding="ascii").splitlines():
        name, _, value = line.partition(" ")
        if name == "anon":
            return int(value)
    return 0


def watch_memory(
    limit: int,
    in_use: Callable[[], int],
    report: Callable[[int], None],
    alive: Callable[[], bool],
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """비율을 넘을 때마다 `report(사용량)`을 한 번씩 부른다. 모두 넘었거나 대상이 끝나면 돌아온다."""
    remaining = list(THRESHOLDS)
    while remaining and alive():
        used = in_use()
        if used >= limit * remaining[0]:
            remaining = [ratio for ratio in remaining if used < limit * ratio]
            report(used)
        sleep(INTERVAL_SECONDS)


def _stop_on_time_limit(_signum: int, _frame: object) -> None:
    raise SystemExit(TIME_LIMIT_EXIT_CODE)


def watch_limits() -> None:
    """상한에 가까워지면 실행하던 자리를 남기도록 준비한다. 스레드를 만들기 전에 부른다."""
    if not hasattr(faulthandler, "register"):  # 윈도우에는 이 신호들이 없다.
        return
    stream = sys.__stderr__
    if stream is None:
        return
    # 종료 요청을 받으면 먼저 호출 흐름을 적고(C), 이어서 예외로 끝낸다(파이썬). 예외로 끝내야
    # 감사 원장의 끝 기록이 남는다.
    signal.signal(signal.SIGTERM, _stop_on_time_limit)
    faulthandler.register(signal.SIGTERM, file=stream, all_threads=False, chain=True)

    limit = memory_limit()
    if limit is None:
        return
    faulthandler.register(signal.SIGUSR1, file=stream, all_threads=False)
    parent = os.getpid()
    if os.fork():
        return
    _watch_as_child(parent, limit)


def _watch_as_child(parent: int, limit: int) -> None:
    """자식 프로세스의 본체. 어떤 경우에도 부모의 코드로 돌아가지 않는다."""

    def report(used: int) -> None:
        text = f"{LABEL} 메모리 {used >> 20}MB / 상한 {limit >> 20}MB — 실행하던 자리:\n"
        os.write(2, text.encode("utf-8"))
        os.kill(parent, signal.SIGUSR1)

    try:
        # `unregister`가 부모의 처리기를 되살리므로 그 뒤에 기본 동작으로 바꾼다.
        faulthandler.unregister(signal.SIGTERM)
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        watch_memory(limit, memory_in_use, report, lambda: os.getppid() == parent)
    except OSError:
        pass
    finally:
        os._exit(0)
