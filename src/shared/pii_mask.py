"""바깥 서비스로 나가는 본문에서 자격증명과 개인을 특정하는 값을 가린다.

역할/범위: JSON으로 읽은 값 하나를 받아 **가린 새 값**을 돌려주는 순수 함수다. 무엇을 보낼지는 부르는
쪽이 정한다. 서버 자신의 비밀값을 로그에서 지우는 일은 `src/shared/secret_scrub.py`가 한다.

두 가지로 가린다. 이름이 자격증명이나 개인 식별 정보를 가리키면 값을 통째로 지우고, 자유로운 글에서는
주민등록번호·카드번호·전화번호·메일 주소의 모양을 지운다. 이름만 보면 검색창에 적은 전화번호가 남고,
모양만 보면 짧은 비밀번호가 남는다.
"""

from __future__ import annotations

import re
from typing import Any, Final

MASK: Final = "***REDACTED***"

#: 이름에 이 조각이 들어 있으면 값을 지운다(대소문자·밑줄·붙임표 무시).
_SECRET_NAMES: Final = re.compile(
    r"password|passwd|token|secret|authorization|credential|cookie|apikey|"
    r"resident|ssn|nationalid|passport|driverlicense|accountnumber|cardnumber|"
    r"phone|birth|email|nickname",
)

#: 글 안에서 지우는 모양. 긴 숫자부터 본다. 짧은 규칙이 먼저면 긴 번호의 앞부분만 지워진다.
_SHAPES: Final = (
    re.compile(r"(?<!\d)\d{4}[- ]?\d{4}[- ]?\d{4}[- ]?\d{4}(?!\d)"),
    re.compile(r"(?<!\d)\d{6}[- ]?[1-8]\d{6}(?!\d)"),
    re.compile(r"(?<!\d)01[016789][- .]?\d{3,4}[- .]?\d{4}(?!\d)"),
    re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
)

#: 이보다 깊은 값은 읽지 않고 지운다. 깊게 겹친 입력이 보내는 스레드를 멈추지 않게 한다.
_MAX_DEPTH: Final = 20


def mask_text(text: str) -> str:
    """글에서 개인을 특정하는 번호와 메일 주소를 지운다."""
    for shape in _SHAPES:
        text = shape.sub(MASK, text)
    return text


def mask(value: Any, *, _depth: int = 0) -> Any:
    """값 안의 자격증명과 개인 식별 정보를 가린 새 값을 돌려준다. 받은 값은 바꾸지 않는다."""
    if _depth > _MAX_DEPTH:
        return MASK
    if isinstance(value, dict):
        return {
            str(name): MASK
            if _SECRET_NAMES.search(re.sub(r"[_\-\s]", "", str(name).lower())) and one is not None
            else mask(one, _depth=_depth + 1)
            for name, one in value.items()
        }
    if isinstance(value, list | tuple):
        return [mask(one, _depth=_depth + 1) for one in value]
    return mask_text(value) if isinstance(value, str) else value
