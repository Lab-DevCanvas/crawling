"""
상한에 걸리기 직전의 자리를 남기는 `scripts/limit_watch.py` 테스트.

신호와 자식 프로세스를 쓰는 부분은 실제 프로세스를 띄워 확인한다. 윈도우에는 그 신호가 없어 판정
함수만 확인한다.
"""

import signal
import subprocess
import sys
import time
from pathlib import Path

from scripts import limit_watch
from scripts.orchestration.repair_events import frames_in

ROOT = Path(__file__).resolve().parents[2]


def _cgroup(tmp_path, limit: str, anon: int):
    (tmp_path / "memory.max").write_text(limit + "\n", encoding="ascii")
    (tmp_path / "memory.stat").write_text(f"anon {anon}\nfile 999999\n", encoding="ascii")
    return tmp_path


def test_memory_numbers_come_from_the_container_limit(tmp_path):
    cgroup = _cgroup(tmp_path, "419430400", 1234)
    assert limit_watch.memory_limit(cgroup) == 419430400
    assert limit_watch.memory_in_use(cgroup) == 1234


def test_no_limit_means_nothing_to_watch(tmp_path):
    assert limit_watch.memory_limit(_cgroup(tmp_path, "max", 1)) is None
    assert limit_watch.memory_limit(tmp_path / "missing") is None


def _reports(readings: list[int]) -> list[int]:
    reported: list[int] = []
    left = iter(readings)
    limit_watch.watch_memory(
        100,
        lambda: next(left),
        reported.append,
        alive=iter([True] * len(readings) + [False]).__next__,
        sleep=lambda _seconds: None,
    )
    return reported


def test_each_threshold_is_reported_once():
    assert _reports([10, 76, 80, 95, 99]) == [76, 95]


def test_a_jump_over_both_thresholds_is_one_report():
    assert _reports([10, 97, 98]) == [97]


def test_the_watcher_stops_with_its_target():
    assert _reports([10, 20]) == []


def test_the_time_limit_leaves_the_place_it_stopped():
    """시간 제한의 종료 요청을 받으면 실행하던 자리를 남기고 124로 끝난다."""
    if not hasattr(signal, "SIGUSR1"):
        return
    code = (
        "import sys, time; sys.path.insert(0, '.')\n"
        "from scripts.limit_watch import watch_limits, watch_memory\n"
        "watch_limits()\n"
        "print('ready', flush=True)\n"
        "watch_memory(100, lambda: 0, print, lambda: True)\n"
    )
    process = subprocess.Popen(
        [sys.executable, "-c", code],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert process.stdout is not None
    assert process.stdout.readline().strip() == "ready"
    time.sleep(0.2)
    process.send_signal(signal.SIGTERM)
    _, stderr = process.communicate(timeout=30)

    assert process.returncode == limit_watch.TIME_LIMIT_EXIT_CODE
    assert frames_in(stderr)[0]["file"] == "scripts/limit_watch.py"
    assert frames_in(stderr)[0]["function"] == "watch_memory"
