"""Threads가 '담은 글이 아직 보이지 않는다'(24/4279009)고 답하는 짧은 틈을 견디는지 시험한다.

고치기 전에는 그 거절이 기다림 없이 실패로 끝났다. 고친 뒤에는 기다렸다가 다시 묻고 다시 부른다.
"""

import io
import json
import urllib.error

import pytest

from src.infra.marketing import publishers

NOT_READY_BODY = json.dumps(
    {"error": {"message": "Media not found", "code": 24, "error_subcode": 4279009}}
).encode("utf-8")


def _not_ready() -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "https://graph.threads.net/v1.0/x", 400, "Bad Request", {}, io.BytesIO(NOT_READY_BODY)
    )


def _fake_call(url, *, data, headers) -> dict:
    if "/threads_publish?" in url:
        return {"id": "post-1"}
    if "/threads?" in url:
        return {"id": "container-1"}
    raise AssertionError(url)


def _publisher() -> publishers.ThreadsPublisher:
    return publishers.ThreadsPublisher(access_token="token", user_id="42")


@pytest.fixture
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    slept: list[float] = []
    monkeypatch.setattr(publishers.time, "sleep", slept.append)
    return slept


def test_container_status_not_ready_is_waited_then_publishes(monkeypatch, no_sleep):
    reads = [_not_ready(), {"status": "FINISHED"}, {"permalink": "https://www.threads.net/p/1"}]

    def fake_read(url: str) -> dict:
        item = reads.pop(0)
        if isinstance(item, urllib.error.HTTPError):
            raise item
        return item

    monkeypatch.setattr(publishers, "_read", fake_read)
    monkeypatch.setattr(publishers, "_call", _fake_call)

    result = _publisher().publish("본문")

    assert result.posted is True
    assert result.url == "https://www.threads.net/p/1"


def test_container_status_gives_up_after_bounded_waits(monkeypatch, no_sleep):
    reads: list[str] = []
    publish_calls: list[str] = []

    def fake_read(url: str) -> dict:
        reads.append(url)
        raise _not_ready()

    def fake_call(url, *, data, headers) -> dict:
        publish_calls.append(url)
        return _fake_call(url, data=data, headers=headers)

    monkeypatch.setattr(publishers, "_read", fake_read)
    monkeypatch.setattr(publishers, "_call", fake_call)

    result = _publisher().publish("본문")

    assert result.posted is False
    assert len(reads) == publishers.CONTAINER_WAIT_TRIES
    assert "준비되지 않았다" in result.reason
    assert not any("threads_publish" in url for url in publish_calls)


def test_publish_call_not_ready_is_retried_because_nothing_was_posted(monkeypatch, no_sleep):
    publish_attempts: list[str] = []

    def fake_call(url, *, data, headers) -> dict:
        if "/threads_publish?" in url:
            publish_attempts.append(url)
            if len(publish_attempts) == 1:
                raise _not_ready()
            return {"id": "post-2"}
        return {"id": "container-2"}

    def fake_read(url: str) -> dict:
        if "fields=status" in url:
            return {"status": "FINISHED"}
        return {"permalink": "https://www.threads.net/p/2"}

    monkeypatch.setattr(publishers, "_read", fake_read)
    monkeypatch.setattr(publishers, "_call", fake_call)

    result = _publisher().publish("본문")

    assert len(publish_attempts) == 2
    assert result.posted is True
    assert result.url == "https://www.threads.net/p/2"
