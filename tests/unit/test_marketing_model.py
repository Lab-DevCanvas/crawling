"""마케팅 모델 호출이 일시적인 거절과 영구적인 거절을 가리는지 본다."""

from __future__ import annotations

import io
import json
import urllib.error
from email.message import Message
from typing import Any

import pytest

from src.core.services.marketing.composing import SUMMARY_MAX_CHARS, one_line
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
    waited = _wire(monkeypatch, [_refusal(404)])

    with pytest.raises(urllib.error.HTTPError):
        model.gemini_caller("k")("p")
    assert waited == []


def test_it_gives_up_after_the_declared_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    waited = _wire(monkeypatch, [_refusal(503)] * (len(model.RETRY_DELAYS) + 1))

    with pytest.raises(urllib.error.HTTPError):
        model.gemini_caller("k")("p")
    assert waited == list(model.RETRY_DELAYS)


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
