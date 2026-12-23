"""Threads가 담은 글이 아직 보이지 않는다고 거절하면 기다려 다시 부르는지 본다."""

from __future__ import annotations

import io
import json
import urllib.error
from typing import Any

import pytest

from src.infra.marketing import publishers
from src.infra.marketing.publishers import ThreadsPublisher

NOT_VISIBLE: dict[str, Any] = {"error": {"code": 24, "error_subcode": 4279009}}
TOKEN_EXPIRED: dict[str, Any] = {"error": {"code": 190, "error_subcode": 463}}


def _refuse(url: str, payload: dict[str, Any]) -> urllib.error.HTTPError:
    body = io.BytesIO(json.dumps(payload).encode("utf-8"))
    return urllib.error.HTTPError(url, 400, "Bad Request", {}, body)


class _Threads:
    """Threads 호출을 흉내 낸다. 거절 목록의 앞에서부터 게시 호출을 거절한다."""

    def __init__(self, refusals: list[dict[str, Any]]) -> None:
        self.refusals = refusals
        self.publish_calls = 0

    def call(self, url: str, *, data: Any, headers: dict[str, str]) -> dict[str, Any]:
        del data, headers
        if "threads_publish" in url:
            self.publish_calls += 1
            if self.refusals:
                raise _refuse(url, self.refusals.pop(0))
            return {"id": "post-1"}
        if "/threads?" in url:
            return {"id": "container-1"}
        raise AssertionError(f"뜻밖의 호출: {url}")

    def read(self, url: str) -> dict[str, Any]:
        if "permalink" in url:
            return {"permalink": "https://www.threads.net/@example/post/1"}
        return {"status": "FINISHED"}


def _publish(monkeypatch: pytest.MonkeyPatch, refusals: list[dict[str, Any]]):
    threads = _Threads(refusals)
    monkeypatch.setattr(publishers, "CONTAINER_WAIT_SECONDS", 0)
    monkeypatch.setattr(publishers, "_call", threads.call)
    monkeypatch.setattr(publishers, "_read", threads.read)
    result = ThreadsPublisher(access_token="token", user_id="u").publish("본문")
    return result, threads


def test_not_visible_refusal_is_waited_out_and_posted(monkeypatch: pytest.MonkeyPatch) -> None:
    result, threads = _publish(monkeypatch, [NOT_VISIBLE, NOT_VISIBLE])

    assert result.posted is True
    assert result.post_id == "post-1"
    assert threads.publish_calls == 3


def test_not_visible_every_time_stops_at_the_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    refusals = [NOT_VISIBLE] * (publishers.CONTAINER_WAIT_TRIES + 5)
    result, threads = _publish(monkeypatch, refusals)

    assert result.posted is False
    assert "24/4279009" in result.reason
    assert threads.publish_calls == publishers.CONTAINER_WAIT_TRIES


def test_other_refusal_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    result, threads = _publish(monkeypatch, [TOKEN_EXPIRED])

    assert result.posted is False
    assert "190/463" in result.reason
    assert threads.publish_calls == 1
