"""요청이 지나온 길 — 저장소 명령이 남고, 값은 남지 않고, 요청끼리 섞이지 않는지."""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text

from src.infra.mongo_trail import CommandTrail
from src.infra.postgres.engine import _leave_trail
from src.shared.observability import trail


def _command(listener, request_id, name, command, *, fails=False):
    listener.started(SimpleNamespace(command_name=name, command=command, request_id=request_id))
    done = SimpleNamespace(command_name=name, request_id=request_id, duration_micros=12_000)
    (listener.failed if fails else listener.succeeded)(done)


def test_a_store_command_leaves_its_name_and_time_only():
    steps, listener = trail.begin(), CommandTrail()
    _command(listener, 1, "find", {"find": "common_activities", "filter": {"title": "비밀"}})
    _command(listener, 2, "getMore", {"getMore": 123, "collection": "raw"}, fails=True)
    _command(listener, 3, "hello", {"hello": 1})
    assert [(one.message, one.level) for one in steps] == [
        ("find common_activities", "info"),
        ("getMore raw", "error"),
    ]
    assert steps[0].duration_ms == 12.0
    assert "비밀" not in str(steps)


def test_a_relational_query_leaves_no_values():
    engine = create_engine("sqlite://")
    _leave_trail(engine)
    steps = trail.begin()
    with engine.connect() as connection:
        connection.execute(text("SELECT :name"), {"name": "홍길동"})
    (step,) = steps
    assert step.message.startswith("SELECT") and step.duration_ms > 0
    assert "홍길동" not in str(step)


def test_two_requests_do_not_mix():
    async def one(name):
        steps = trail.begin()
        await asyncio.sleep(0)
        with trail.timed("db", name):
            await asyncio.sleep(0)
        return [step.message for step in steps]

    async def both():
        return await asyncio.gather(one("a"), one("b"))

    assert asyncio.run(both()) == [["a"], ["b"]]


def test_our_logs_are_steps_and_others_are_not():
    steps, handler = trail.begin(), trail.TrailHandler()
    for name in ("taco_infocroll.api", "httpx"):
        handler.handle(logging.LogRecord(name, logging.WARNING, "", 0, "%s", ("줄",), None))
    assert [(one.message, one.level) for one in steps] == [("줄", "warning")]


def test_the_oldest_steps_are_dropped_first():
    steps = trail.begin()
    for number in range(trail.MAX_STEPS + 5):
        trail.add(trail.Step("log", str(number), 0.0))
    assert len(steps) == trail.MAX_STEPS
    assert steps[-1].message == str(trail.MAX_STEPS + 4)


def test_a_step_that_fails_is_kept_and_the_error_passes():
    steps = trail.begin()
    with pytest.raises(ValueError), trail.timed("http", "POST x"):
        raise ValueError
    assert steps[0].level == "error"
