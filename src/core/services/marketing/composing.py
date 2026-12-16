"""템플릿을 **글로 바꾼다.** 순수 로직.

역할/범위: 틀과 값을 받아 플랫폼에 올릴 글 한 편을 만든다. 파일을 읽지 않고 모델을 부르지
않는다 — 틀을 읽어 오는 일과 요약 한 줄을 모델에게 맡기는 일은 조립 지점이 한다.

## 왜 틀을 코드 밖에 두는가

사람이 가장 자주 바꾸는 것이 문구다. 코드 안에 두면 문구 한 줄을 고치는 일이 배포가 된다.
틀은 데이터 파일이고(`marketing/templates/`), 이 모듈은 그 파일의 **모양만** 안다.

## 글자 수 상한을 어떻게 지키는가

플랫폼마다 상한이 다르고 X는 280자로 빠듯하다. 넘칠 때 **뒤에서 자르지 않는다** — 뒤에는
링크와 마감이 있어서 자르면 정작 필요한 것이 사라진다. 대신 **요약 줄부터 줄인다.** 요약은
줄어도 뜻이 남고, 링크는 줄면 못 쓴다.
"""

from __future__ import annotations

import html
import re
from collections.abc import Callable, Mapping
from datetime import date
from typing import Final

from src.shared.errors.base import ConfigurationError

#: 틀이 쓸 수 있는 자리. 틀에 이 밖의 이름이 있으면 **채우지 않고 거절한다** — 조용히 빈칸으로
#: 두면 그 글이 그대로 올라간다.
PLACEHOLDERS: Final = (
    "slot_title",
    "title",
    "summary_line",
    "deadline",
    "link",
    "hashtags",
)

# 자리 이름을 **ASCII로 좁히지 않는다.** 좁히면 다른 글자로 쓴 자리가 검사에도 치환에도
# 걸리지 않고 `{{ ... }}` 그대로 글에 남는다 — 그 글이 그대로 올라간다.
_SLOT = re.compile(r"\{\{\s*([^}\s][^}]*?)\s*\}\}")
#: 틀 맨 위의 설명. 사람이 읽는 것이라 글에는 넣지 않는다.
_COMMENT = re.compile(r"<!--.*?-->\s*", re.DOTALL)


class TemplateError(ConfigurationError):
    """틀이 모르는 자리를 쓰거나, 값이 모자란다."""

    code = "MARKETING_TEMPLATE"


def clean_text(raw: str) -> str:
    """원장의 글을 **사람이 읽을 모양**으로 턴다.

    원장의 요약은 수집한 쪽의 화면 글을 그대로 담고 있어 `&nbsp;` 같은 기호와 줄바꿈이
    섞여 있다. 그대로 올리면 그 기호가 글에 그대로 보인다 — 시험 실행에서 실제로 나왔다.

    기호를 풀고, 이어지는 공백을 하나로 모은다. 뜻을 바꾸는 일은 하지 않는다 — 줄이는 것은
    상한을 맞추는 자리가 따로 한다.
    """
    return re.sub(r"\s+", " ", html.unescape(raw or "")).strip()


#: 모델 없이 쓰는 요약과 모델이 낸 한 문장의 상한. 한 문장으로 읽히는 길이다.
SUMMARY_MAX_CHARS: Final = 140


def one_line(raw: str, *, limit: int = SUMMARY_MAX_CHARS) -> str:
    """글을 **한 줄 요약 자리에 들어갈 길이**로 줄인다.

    원장의 요약은 공고 전문인 경우가 있다(수천 자). 플랫폼의 글자 상한은 2천 자를 넘기도 해서,
    상한에만 맡기면 전문이 그대로 게시된다. 문장이 끝나는 자리에서 자르고, 그런 자리가 없으면
    말줄임표로 끝낸다.
    """
    text = clean_text(raw)
    if len(text) <= limit:
        return text
    window = text[:limit]
    ends = [match.end() for match in re.finditer(r"[.!?](?=[\s\"'”’]|$)", window)]
    # 너무 앞에서 끝나는 문장은 내용을 담지 못한다.
    if ends and ends[-1] >= limit // 3:
        return window[: ends[-1]].strip()
    cut = window[: limit - 1]
    return (cut[: cut.rfind(" ")] if " " in cut[limit // 2 :] else cut).rstrip() + "…"


def placeholders_in(template: str) -> list[str]:
    """틀이 쓰는 자리 이름들, 나온 순서대로."""
    return _SLOT.findall(_COMMENT.sub("", template))


def check(template: str) -> None:
    """틀이 쓸 수 있는 자리만 쓰는지 본다. 아니면 올린다."""
    unknown = sorted(set(placeholders_in(template)) - set(PLACEHOLDERS))
    if unknown:
        raise TemplateError(
            f"틀이 모르는 자리를 쓴다: {', '.join(unknown)} — 쓸 수 있는 자리는 "
            f"{', '.join(PLACEHOLDERS)}"
        )


def _tidy(text: str) -> str:
    """빈 줄이 셋 이상 이어지면 둘로 줄이고 앞뒤 공백을 턴다.

    자리표시자가 빈 값으로 채워지면 빈 줄이 겹친다 — 그대로 두면 글에 구멍이 보인다.
    """
    return re.sub(r"\n{3,}", "\n\n", text).strip()


#: 게시물 길이를 재는 방법. 이름은 플랫폼 선언(`marketing/platforms.toml`)의 `length_rule`이 쓴다.
_URL = re.compile(r"https?://\S+")
_X_URL_LENGTH = 23
_X_SINGLE_WEIGHT = ((0, 4351), (8192, 8205), (8208, 8223), (8242, 8247))


def x_length(text: str) -> int:
    """X가 세는 길이. 한글은 두 자, 주소는 길이와 관계없이 23자로 센다."""
    without_urls, urls = _URL.subn("", text)
    return urls * _X_URL_LENGTH + sum(
        1 if any(low <= ord(char) <= high for low, high in _X_SINGLE_WEIGHT) else 2
        for char in without_urls
    )


LENGTH_RULES: dict[str, Callable[[str], int]] = {"characters": len, "x": x_length}


def deadline_text(deadline: date | None, *, always_open: bool) -> str:
    """마감 안내 문구. 마감일을 모르는 공고를 상시 모집으로 적지 않는다."""
    if deadline is not None:
        return f"마감 {deadline.isoformat()}"
    return "상시 모집" if always_open else "마감일은 원문에서 확인"


def render(
    template: str,
    values: Mapping[str, str],
    *,
    max_chars: int,
    measure: Callable[[str], int] = len,
) -> str:
    """틀을 채워 글 한 편으로. 상한을 넘으면 요약 줄을 줄여 맞춘다.

    요약을 줄여도 넘으면 **거절한다.** 그 상태에서 더 줄일 수 있는 것은 링크나 마감뿐인데,
    그 둘이 없는 글은 올려 봐야 읽는 사람이 할 수 있는 일이 없다.
    """
    check(template)
    missing = sorted(set(placeholders_in(template)) - set(values))
    if missing:
        raise TemplateError(f"값이 없는 자리가 있다: {', '.join(missing)}")

    def fill(summary: str) -> str:
        filled = dict(values)
        filled["summary_line"] = summary
        return _tidy(_SLOT.sub(lambda m: filled.get(m.group(1), ""), _COMMENT.sub("", template)))

    summary = values.get("summary_line", "")
    text = fill(summary)
    if measure(text) <= max_chars:
        return text

    # 글자마다 세는 길이가 다를 수 있어 한 글자씩 줄인다. 요약은 짧아서 부담이 없다.
    while summary and measure(text) > max_chars:
        summary = summary[:-1].rstrip()
        text = fill(summary + "…" if summary else "")
    if measure(text) > max_chars:
        raise TemplateError(
            f"요약을 지워도 {measure(text)}자로 상한 {max_chars}자를 넘는다 — 틀의 고정 문구가 길다"
        )
    return text
