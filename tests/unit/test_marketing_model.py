"""마케팅 모델 호출이 일시적인 거절과 영구적인 거절을 가리는지 본다."""

from __future__ import annotations

import io
import json
import urllib.error
from datetime import date
from email.message import Message
from typing import Any

import pytest

from src.core.services.marketing.composing import (
    SUMMARY_MAX_CHARS,
    deadline_text,
    one_line,
    render,
    x_length,
)
from src.infra.marketing import model


def _answer(text: str) -> io.BytesIO:
    body = {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": text}]}}]}
    return io.BytesIO(json.dumps(body).encode())


def _refusal(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://example.com", code, "거절", Message(), None)


def _wire(monkeypatch: pytest.MonkeyPatch, replies: list[Any]) -> list[float]:
    waited: list[float] = []

    def open_(_request: Any, timeout: float) -> Any:
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(model.urllib.request, "urlopen", open_)
    monkeypatch.setattr(model.time, "sleep", waited.append)
    return waited


def test_a_busy_model_is_asked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    waited = _wire(monkeypatch, [_refusal(503), _refusal(429), _answer("한 문장")])

    assert model.gemini_caller("k")("p") == "한 문장"
    assert waited == list(model.RETRY_DELAYS[:2])


def test_a_retired_model_is_not_asked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    waited = _wire(monkeypatch, [_refusal(404), _answer("다음 모델의 문장")])

    assert model.gemini_caller("k")("p") == "다음 모델의 문장"
    assert waited == []


def test_a_wrong_key_stops_at_the_first_model(monkeypatch: pytest.MonkeyPatch) -> None:
    _wire(monkeypatch, [_refusal(403)])

    with pytest.raises(urllib.error.HTTPError):
        model.gemini_caller("k")("p")


def test_it_gives_up_after_the_declared_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    tries = (len(model.RETRY_DELAYS) + 1) * len(model.MODELS)
    waited = _wire(monkeypatch, [_refusal(503)] * tries)

    with pytest.raises(urllib.error.HTTPError):
        model.gemini_caller("k")("p")
    assert waited == list(model.RETRY_DELAYS) * len(model.MODELS)


def test_a_short_text_is_left_alone() -> None:
    assert one_line("상금&nbsp;백만 원\n지급") == "상금 백만 원 지급"


def test_a_long_text_ends_at_a_sentence_when_it_can() -> None:
    first = (
        "대학생이면 누구나 참가할 수 있는 환경 주제의 전국 단위 공모전이며 팀으로도 참가할 수 있다."
    )
    assert one_line(first + " " + "이어지는 안내 " * 100) == first


def test_a_text_without_sentences_is_cut_with_an_ellipsis() -> None:
    line = one_line("안내 문구 " * 200)
    assert len(line) <= SUMMARY_MAX_CHARS
    assert line.endswith("…")


def test_x_counts_hangul_twice_and_links_as_a_fixed_length() -> None:
    assert x_length("가a") == 3
    assert x_length("https://example.com/" + "a" * 200) == 23


def test_a_post_is_shortened_by_the_platforms_own_count() -> None:
    text = render(
        "{{ title }} {{ summary_line }}",
        {"title": "제목", "summary_line": "가" * 100},
        max_chars=50,
        measure=x_length,
    )
    assert x_length(text) <= 50
    assert text.endswith("…")


def test_an_unknown_deadline_is_not_called_always_open() -> None:
    assert deadline_text(None, always_open=False) == "마감일은 원문에서 확인"
    assert deadline_text(None, always_open=True) == "상시 모집"
    assert deadline_text(date(2026, 12, 19), always_open=False) == "마감 2026-12-19"
