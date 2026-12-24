"""오류 보고의 줄 — 응답을 붙들지 않고, 한 건이 터져도 이어지고, 끝없이 쌓이지 않는다."""

from __future__ import annotations

import threading
import time

from src.api.errors.delivery import ReportQueue


def test_reports_run_in_order_and_survive_a_failure():
    seen: list[int] = []
    queue = ReportQueue()
    queue.submit(lambda: seen.append(1))
    queue.submit(lambda: 1 / 0)
    queue.submit(lambda: seen.append(2))
    queue.close()
    assert seen == [1, 2]


def test_submitting_does_not_wait_and_a_full_queue_drops():
    release = threading.Event()
    queue = ReportQueue(limit=1)
    queue.submit(release.wait)
    time.sleep(0.05)
    began = time.perf_counter()
    assert queue.submit(lambda: None)
    assert not queue.submit(lambda: None)
    assert time.perf_counter() - began < 0.5
    release.set()
    queue.close()
