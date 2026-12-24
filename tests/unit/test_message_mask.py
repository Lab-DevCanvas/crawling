"""바깥으로 나가는 오류 메시지 가리기 — 값은 지우고, 무엇이 틀렸는지는 남기고, 멈추지 않는다."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from scripts.orchestration.diagnostics import redact
from src.shared.message_mask import MASK, mask_lines, mask_message, mask_personal
from src.shared.secret_scrub import scrub

ROOT = Path(__file__).resolve().parents[2]


def test_the_two_copies_are_identical():
    ours = (ROOT / "src/shared/message_mask.py").read_text(encoding="utf-8")
    theirs = (ROOT / "scripts/orchestration/message_mask.py").read_text(encoding="utf-8")
    assert ours == theirs


@pytest.mark.parametrize(
    ("text", "gone", "kept"),
    [
        (
            "1 validation error:\n  {'type': 'int', 'loc': ('a',), 'input': {'nickname': '길동'}}",
            "길동",
            "loc",
        ),
        (
            "[type=int_parsing, input_value='a, input_type=x 길동', input_type=str]",
            "길동",
            "int_parsing",
        ),
        ("duplicate key\nDETAIL:  Key (nickname)=(길동 (a)) already exists.", "길동", "nickname"),
        ("DETAIL:  Failing row contains (1, 길동, x).", "길동", "Failing row"),
        ("Failing row contains (1, a\n길동, x).\n[SQL: INSERT]", "길동", "INSERT"),
        ("Key (memo)=(a\n길동) already exists.", "길동", "memo"),
        ('DETAIL:  Token "길동" is invalid.', "길동", "is invalid"),
        ("CONTEXT:  JSON data, line 1: 길동", "길동", "JSON data"),
        ('value "99999999" is out of range for type integer', "99999999", "out of range"),
        ("invalid literal for int() with base 10: '길동'", "길동", "base 10"),
        ("could not convert string to float: '길동'", "길동", "float"),
        ("time data '길동' does not match", "길동", "time data"),
        ("sent eyJhbGciOiJIUzI1.eyJzdWIiOiIxIn0.abc-def on", "eyJzdWIi", "sent"),
        ("db pwd=hunter22 passphrase: opensesame x", "hunter22", "pwd"),
        ("db pwd=hunter22 passphrase: opensesame x", "opensesame", "passphrase"),
        ("GET https://me:hunter22@host/x", "hunter22", "host/x"),
        ("sent Basic dXNlcjpwYXNz", "dXNlcjpwYXNz", "Basic"),
        ('invalid input syntax for type uuid: "길동"', "길동", "uuid"),
        (
            "(psycopg) boom\n[SQL: SELECT 1]\n[parameters: ('길동]', 1)]\n(Background on this)",
            "길동",
            "SELECT 1",
        ),
        ('E11000 dup key: { nickname: "길동" }', "길동", "E11000"),
        ("got Authorization: Bearer abcdefghijkl", "abcdefghijkl", "Authorization"),
        ("Cookie: session=abcdefg; other=1", "abcdefg", "Cookie"),
        ("login failed password=hunter2 for x", "hunter2", "login failed"),
        ("call +82-10-1234-5678 now", "1234-5678", "call"),
        ("call 010-1234-5678 now", "1234-5678", "call"),
        ("mail a.b+c@example.co.kr now", "example", "mail"),
    ],
)
def test_values_are_removed_and_the_cause_stays(text: str, gone: str, kept: str):
    shown = mask_message(text)
    assert gone not in shown
    assert kept in shown


def test_ordinary_messages_are_untouched():
    text = "KeyError: 'period_end' at row 1234, took 2026-12-25T01:02:03"
    assert mask_message(text) == text


@pytest.mark.parametrize("piece", ["a", "key", "a-", 'key="a', "1234567", "a@", "http://a", "a."])
def test_a_long_message_does_not_stall_the_process(piece: str):
    text = (piece * 200_000)[:200_000]
    began = time.perf_counter()
    for mask in (redact, mask_personal, mask_message, scrub):
        mask(text)
    assert time.perf_counter() - began < 5
    assert MASK


@pytest.mark.parametrize(
    "text", ["basic authentication failed", "max_tokens=8192 exceeded", "session: closed"]
)
def test_ordinary_words_survive(text):
    assert mask_message(text) == text


def test_a_log_keeps_its_other_lines():
    log = "Failing row contains (1, a\n길동, x).\nTraceback (most recent call last):\nE11000 dup key: { a: 1 }\n끝"
    shown = mask_lines(log)
    assert "길동" not in shown and "Traceback" in shown and shown.endswith("끝")
