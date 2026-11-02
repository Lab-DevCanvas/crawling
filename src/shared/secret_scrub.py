"""
비밀값을 글에서 지우는 한 곳 — 로그·실패 기록·작업 이력 어디로 나가든 이 함수를 지난다.

역할/범위: 외부 API 키는 URL 쿼리에 실려 다니므로, HTTP 예외의 문구에 그대로 들어 있다. 그 문구를
출력하거나 저장하면 키가 평문으로 남는다. 자리마다 조심하는 대신 나가는 길목에서 지운다.

지우는 기준은 셋이다.

1. **쿼리 모양** — `serviceKey=`·`apiKeyNm=`처럼 키를 나르는 파라미터의 값. 설정에 없는 키도 잡는다.
2. **접속 주소의 계정** — `mongodb+srv://계정:비밀번호@` 같은 자리.
3. **설정된 값** — `Settings`에서 이름이 키·비밀값을 뜻하는 필드의 실제 값(인코딩된 형태 포함).
   파라미터 이름이 달라도, 쿼리가 아닌 자리에 나와도 잡는다.

`scrubbed_output()`은 프로세스의 표준 출력·오류 자체를 감싼다. 예외 추적(traceback)은 파이썬이 직접
출력하므로, 호출부에서 지우는 방식으로는 닿지 않는다.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, TextIO
from urllib.parse import quote, quote_plus

from src.shared.config import get_settings

MASK = "<redacted>"

_QUERY_SECRET = re.compile(r"(?i)\b(service_?key|api_?key(?:nm)?|access_?token)=[^&\s'\"<>)]+")
_URI_ACCOUNT = re.compile(r"(?i)\b(mongodb(?:\+srv)?|postgres(?:ql)?(?:\+\w+)?)://[^\s/'\"@]+@")
_SECRET_FIELD_NAME = re.compile(r"_key(?:_|$)|secret|token|password")
#: 이보다 짧은 값은 지우지 않는다. 자리표시자(`test` 등)를 지우면 멀쩡한 낱말까지 사라진다.
_MIN_SECRET_LENGTH = 8


def _configured_secrets() -> list[str]:
    """설정에서 비밀값으로 보이는 값 전부. 인코딩된 형태까지 함께 돌려준다."""
    values: set[str] = set()
    for name, value in get_settings().model_dump().items():
        if not isinstance(value, str) or len(value) < _MIN_SECRET_LENGTH:
            continue
        if _SECRET_FIELD_NAME.search(name):
            values.update({value, quote(value, safe=""), quote_plus(value)})
    # 긴 값부터 지운다. 짧은 값을 먼저 지우면 긴 값의 일부만 지워져 나머지가 남는다.
    return sorted(values, key=len, reverse=True)


def scrub(text: str) -> str:
    """`text`에서 비밀값을 지운 글을 돌려준다."""
    cleaned = _QUERY_SECRET.sub(lambda m: f"{m.group(1)}={MASK}", text)
    cleaned = _URI_ACCOUNT.sub(lambda m: f"{m.group(1)}://{MASK}@", cleaned)
    for secret in _configured_secrets():
        cleaned = cleaned.replace(secret, MASK)
    return cleaned


class ScrubbingStream:
    """쓰는 글을 지우고 나서 원래 스트림으로 넘긴다. 그 밖의 속성은 원래 스트림에 맡긴다."""

    def __init__(self, stream: TextIO):
        self._stream = stream

    def write(self, text: str) -> int:
        self._stream.write(scrub(text))
        # 호출부는 "넘긴 글자 수"를 기대한다. 지운 뒤의 길이를 돌려주면 일부 출력기가 다시 쓴다.
        return len(text)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)


@contextmanager
def scrubbed_output() -> Iterator[None]:
    """이 안에서 나가는 표준 출력·오류에서 비밀값을 지운다."""
    original = sys.stdout, sys.stderr
    sys.stdout = ScrubbingStream(sys.stdout)
    sys.stderr = ScrubbingStream(sys.stderr)
    try:
        yield
    finally:
        sys.stdout, sys.stderr = original
