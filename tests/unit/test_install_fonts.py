"""글꼴 받기가 잠깐의 거절에는 다시 받고, 고칠 수 없는 실패에는 바로 멈추는지 본다."""

from __future__ import annotations

import importlib.util
import io
from pathlib import Path
from urllib.error import HTTPError, URLError

import pytest

#: 이미지를 만들 때만 도는 스크립트라 패키지가 아니다. 경로로 읽는다.
_SPEC = importlib.util.spec_from_file_location(
    "install_fonts", Path(__file__).parents[2] / "deploy" / "fonts" / "install_fonts.py"
)
assert _SPEC and _SPEC.loader
install_fonts = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(install_fonts)


def _answers(monkeypatch, *answers) -> list[str]:
    asked: list[str] = []
    left = list(answers)

    def urlopen(url: str, timeout: int):
        asked.append(url)
        answer = left.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(answer)

    monkeypatch.setattr(install_fonts.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(install_fonts.time, "sleep", lambda _seconds: None)
    return asked


def _refused(code: int) -> HTTPError:
    return HTTPError("u", code, "", {}, None)


def test_a_busy_server_is_asked_again(monkeypatch):
    asked = _answers(monkeypatch, _refused(503), URLError("끊김"), b"font")
    assert install_fonts._download("u") == b"font" and len(asked) == 3


def test_a_missing_file_fails_at_once(monkeypatch):
    asked = _answers(monkeypatch, _refused(404))
    with pytest.raises(HTTPError):
        install_fonts._download("u")
    assert len(asked) == 1


def test_it_gives_up_after_the_last_wait(monkeypatch):
    asked = _answers(monkeypatch, *[_refused(503)] * 4)
    with pytest.raises(HTTPError):
        install_fonts._download("u")
    assert len(asked) == 4
