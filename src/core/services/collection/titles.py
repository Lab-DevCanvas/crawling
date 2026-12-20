"""공고 제목을 저장하기 전에 다듬는다.

소스마다 제목에 화면용 찌꺼기가 섞여 온다 — 이스케이프된 HTML(`&lt;…&gt;`), 연달은 공백과
줄바꿈, 목록 화면의 남은 날 표시(`[D-3]`). 앞의 둘은 검색·중복 판정·게시물에서 같은 공고를 다른
글자로 보이게 하고, 남은 날 표시는 저장한 순간부터 틀린 값이 된다.
"""

from __future__ import annotations

import html
import re

_DAYS_LEFT_BADGE = re.compile(r"^\s*\[\s*D\s*[-−]\s*(?:\d+|day|DAY)\s*\]\s*")
_SPACES = re.compile(r"\s+")


def tidy_title(value: object) -> object:
    """다듬은 제목. 글자가 아니면 그대로 돌려준다(검증은 이 함수의 일이 아니다)."""
    if not isinstance(value, str):
        return value
    text = html.unescape(value)
    text = _DAYS_LEFT_BADGE.sub("", text)
    return _SPACES.sub(" ", text).strip()
