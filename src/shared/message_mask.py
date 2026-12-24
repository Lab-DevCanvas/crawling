"""오류 메시지처럼 **무엇이 섞여 올지 모르는 글**을 바깥에 내보낼 수 있게 가린다 — 표준 라이브러리만으로.

라이브러리는 메시지에 입력값을 붙이고(검증 오류, 저장소의 제약 위반), 응답을 그대로 옮기는 코드는
머리말째로 붙인다. 자리의 이름은 남기고 값만 비운다. 이름까지 지우면 무엇이 틀렸는지 알 수 없다.

**글을 먼저 자르고 가린다.** 오류 메시지의 길이는 우리가 정하지 못하므로, 자르지 않으면 긴 메시지
하나가 가리는 동안 프로세스 전체를 멈춘다.

이 파일은 `src/shared/message_mask.py`와 `scripts/orchestration/message_mask.py`에 **똑같이** 있다. 뒤의
것은 저장소의 다른 코드를 부를 수 없는 환경에서 돈다. 둘이 같은지는 `tests/unit/test_message_mask.py`가
지킨다.
"""

from __future__ import annotations

import re
from typing import Final

MASK: Final = "***REDACTED***"

#: 글 하나에서 읽는 길이의 상한.
READ_LIMIT: Final = 4000

#: 개인을 특정하는 모양. 긴 숫자부터 본다. 짧은 규칙이 먼저면 긴 번호의 앞부분만 지워진다.
PERSONAL_SHAPES: Final = (
    re.compile(r"(?<!\d)\d{4}[- ]?\d{4}[- ]?\d{4}[- ]?\d{4}(?!\d)"),
    re.compile(r"(?<!\d)\d{6}[- ]?[1-8]\d{6}(?!\d)"),
    re.compile(r"(?<!\d)(?:\+?82[- .]?\(?0?\)?|0)1[016789][- .]?\d{3,4}[- .]?\d{4}(?!\d)"),
    # 앞뒤의 길이를 묶는다. 묶지 않으면 `@` 없는 긴 글에서 걸리는 시간이 길이의 제곱으로 는다.
    re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63}){1,8}"),
)

#: 저장소가 거절한 행의 값. 값에 줄바꿈이 들어 있을 수 있어, 이어지는 질의나 역추적이 나올 때까지다.
_ROW: Final = re.compile(
    r"(Key \([^)\n]*\)=\(|Failing row contains \()"
    r".*?(?=\n\[SQL|\n\[parameters|\nTraceback|\Z)",
    re.DOTALL,
)

#: 값이 붙는 자리와 남길 글. 값 안에 닫는 괄호나 쉼표가 있을 수 있어 **줄 끝까지** 비운다.
_VALUES: Final = (
    # 검증 오류: `[type=..., input_value='...', input_type=str]`, `{'loc': ..., 'input': {...}}`
    (re.compile(r"input_value=[^\n]*"), "input_value=…"),
    (re.compile(r"(['\"]input['\"]: )[^\n]*"), r"\1…"),
    # 관계형 저장소: 질의의 값, 제약 위반의 값, 읽지 못한 값
    (re.compile(r"\[parameters: [^\n]*"), "[parameters: …]"),
    (_ROW, r"\1…)"),
    (re.compile(r"(\bToken |\bvalue )\"[^\n]*(?= is (?:invalid|out of range))"), r"\1…"),
    (re.compile(r"(CONTEXT:\s+JSON data, line \d+: )[^\n]*"), r"\1…"),
    # 언어가 스스로 내는 변환 오류
    (
        re.compile(
            r"(invalid literal for int\(\)[^:\n]*: |could not convert string to \w+: |time data )"
            r"[^\n]*"
        ),
        r"\1…",
    ),
    (
        re.compile(
            r"((?:invalid input|out of range|malformed)[^:\n]*: )[\"'][^\n]*", re.IGNORECASE
        ),
        r"\1…",
    ),
    # 문서 저장소: 거절된 문서와 겹친 값
    (re.compile(r"(full error: |dup key: ).*", re.DOTALL), r"\1…"),
    # 머리말과 `이름=값`
    (
        re.compile(
            r"\b((?:proxy-)?authorization|(?:set-)?cookie)\b[\"']?\s*[:=][^\n]*", re.IGNORECASE
        ),
        rf"\1: {MASK}",
    ),
    (re.compile(r"\b(bearer)\s+[\w.~+/=-]{8,}", re.IGNORECASE), rf"\1 {MASK}"),
    # `basic authentication`처럼 평범한 낱말이 이어지는 것은 값이 아니다.
    (
        re.compile(r"\b(basic)\s+(?=[a-z]*(?-i:[A-Z0-9+/=]))[\w.~+/=-]{8,}", re.IGNORECASE),
        rf"\1 {MASK}",
    ),
    (re.compile(r"\beyJ[\w-]{8,}\.[\w-]{4,}(?:\.[\w-]*)?"), MASK),
    (re.compile(r"(://[^\s/@:]*:)[^\s/@]+@"), rf"\1{MASK}@"),
    (
        re.compile(
            # 낱말의 첫 글자에서만 맞춰 본다. 가운데마다 맞춰 보면 긴 글에서 오래 걸린다.
            r"(?<![\w-])(?=[\w-]*(?:password|passwd|pwd|passphrase|secret|token|api[_-]?key"
            r"|session[_-]?(?:id|key)|session[\"']?\s*=))"
            # `max_tokens=8192`는 개수다.
            r"(?![\w-]*tokens[\"']?\s*[=:]\s*\d{1,7}\b)"
            r"([\w-]+[\"']?\s*[=:]\s*)(?:\"[^\"\n]*\"|'[^'\n]*'|[^\s,;&)}\]]+)",
            re.IGNORECASE,
        ),
        rf"\1{MASK}",
    ),
)


def mask_personal(text: str) -> str:
    """개인을 특정하는 번호와 메일 주소를 지운다."""
    for shape in PERSONAL_SHAPES:
        text = shape.sub(MASK, text)
    return text


def mask_message(text: str, *, limit: int = READ_LIMIT) -> str:
    """오류 메시지 하나를 내보낼 글로. `limit`을 넘는 뒷부분은 읽지 않고 버린다."""
    text = text[:limit]
    for pattern, left in _VALUES:
        text = pattern.sub(left, text)
    return mask_personal(text)


def mask_lines(text: str) -> str:
    """로그처럼 여러 줄인 글. 줄마다 가려, 한 줄의 값이 뒤의 줄을 모두 지우지 않게 한다."""
    return "\n".join(mask_message(line) for line in _ROW.sub(r"\1…)", text).splitlines())
