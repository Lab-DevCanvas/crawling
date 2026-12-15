"""카드 그림을 그려 공개 폴더에 두는 구현. 여기가 **글꼴과 폴더를 아는 유일한 자리**다.

역할/범위: `MarketingCardPort`를 만족한다. 색·크기·글꼴 경로·주소는 전부 선언
(`marketing/cards.toml`)에서 오고, 이 파일은 그 값으로 그리기만 한다.

## 왜 같은 이름이면 다시 그리지 않는가

이름을 소재 식별자와 날짜에서 **결정적으로** 짓는다. 그래서 같은 회차가 재시도되면 같은 파일을
가리킨다 — 재시도마다 새 파일이 쌓이지 않고, 이미 올라간 게시물이 가리키는 주소가 그대로 산다.
파일이 이미 있으면 그리지 않고 그 주소만 돌려준다.

## 왜 파일을 지우지 않는가

올라간 게시물이 그 주소를 가리킨다. 지우면 **이미 올라간 게시물의 이미지가 깨진다.** 그래서
이 자리에는 지우는 길이 없다 — 지우는 일이 필요해지면 그때 사람이 판단한다.

## 왜 글꼴이 없으면 만들지 않는가

글꼴이 없으면 Pillow는 기본 글꼴로 그리고, 기본 글꼴에는 한글이 없다. 그러면 제목 자리에
네모가 찍힌 카드가 **조용히 올라간다.** 읽히지 않는 카드는 올리지 않느니만 못하므로, 없을 때는
만들지 않고 그 사실을 사유로 돌려준다.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from PIL import Image, ImageDraw, ImageFont

from src.core.ports.marketing_card import Card, CardRequest

#: 제목이 아무리 길어도 이 줄 수까지만 그린다. 넘치면 끝을 줄임표로 맺는다 — 작게 보이는
#: 피드에서 다섯 줄이 넘어가면 아무것도 읽히지 않는다.
TITLE_LINES: Final = 5

#: 가장자리 여백. 인스타그램이 미리보기에서 가장자리를 조금 깎는다.
MARGIN: Final = 90

#: 배경을 모형이 그릴 때 기다리는 한도. 넘기면 템플릿으로 떨어진다 — 배경 때문에 회차가
#: 묶이면 그 뒤의 플랫폼이 돌지 못한다.
BACKGROUND_TIMEOUT_SECONDS: Final = 25

#: 배경 그림을 만들어 주는 쪽. 바이트를 돌려주거나, 못 만들면 `None`을 돌려준다.
BackgroundMaker = Callable[[str], bytes | None]


def _wrapped(text: str, font: ImageFont.FreeTypeFont, width: int) -> list[str]:
    """글자 폭을 재어 줄을 나눈다.

    낱말 단위로 나누되, 한 낱말이 한 줄보다 길면 글자 단위로 자른다 — 한글 공고 제목에는
    띄어쓰기 없이 긴 토막이 자주 들어온다.
    """
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if font.getlength(candidate) <= width or not current:
            current = candidate
            while font.getlength(current) > width and len(current) > 1:
                cut = len(current) - 1
                while cut > 1 and font.getlength(current[:cut]) > width:
                    cut -= 1
                lines.append(current[:cut])
                current = current[cut:]
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    if len(lines) > TITLE_LINES:
        lines = lines[:TITLE_LINES]
        lines[-1] = lines[-1][: max(1, len(lines[-1]) - 1)] + "…"
    return lines


@dataclass(frozen=True)
class TemplateCards:
    """선언대로 한 장을 그린다. 글자는 **언제나 글꼴이** 그린다."""

    directory: Path
    public_base: str
    canvas: dict[str, Any]
    font_paths: dict[str, Any]
    background: BackgroundMaker | None = None

    def _name_for(self, request: CardRequest) -> str:
        """소재와 날짜에서 결정적으로 짓는다. 식별자를 그대로 쓰지 않는 이유는 그 안에 경로로
        읽힐 글자가 섞여 올 수 있기 때문이다."""
        seed = f"{request.day}/{request.item_id}".encode()
        return f"{request.day}-{hashlib.sha256(seed).hexdigest()[:16]}.png"

    def card_for(self, request: CardRequest) -> Card:
        regular = Path(str(self.font_paths["regular"]))
        bold = Path(str(self.font_paths["bold"]))
        for font_file in (regular, bold):
            if not font_file.is_file():
                return Card(
                    reason=f"글꼴이 없다({font_file}) — 한글이 네모로 찍히므로 그리지 않았다"
                )

        target = self.directory / self._name_for(request)
        if target.is_file():
            # 이미 있는 것을 다시 그리지 않는다 — 같은 주소가 그대로 살아 있어야 한다.
            return Card(url=f"{self.public_base.rstrip('/')}/{target.name}")

        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            drawn, by_model = self._draw(request, regular=regular, bold=bold)
            drawn.save(target, format="PNG", optimize=True)
        except OSError as error:
            return Card(reason=f"카드를 쓰지 못했다({type(error).__name__})")

        return Card(
            url=f"{self.public_base.rstrip('/')}/{target.name}",
            model_background=by_model,
        )

    def _draw(self, request: CardRequest, *, regular: Path, bold: Path) -> tuple[Image.Image, bool]:
        width = int(self.canvas["width"])
        height = int(self.canvas["height"])
        canvas, by_model = self._canvas_for(request, width=width, height=height)
        pen = ImageDraw.Draw(canvas)

        head_font = ImageFont.truetype(str(regular), int(self.font_paths["head_size"]))
        title_font = ImageFont.truetype(str(bold), int(self.font_paths["title_size"]))
        foot_font = ImageFont.truetype(str(regular), int(self.font_paths["foot_size"]))
        accent = str(self.canvas["accent_color"])
        muted = str(self.canvas["muted_color"])

        pen.text((MARGIN, MARGIN), request.slot_title, font=head_font, fill=accent)

        lines = _wrapped(request.title, title_font, width - MARGIN * 2)
        step = int(self.font_paths["title_size"]) + 18
        top = (height - len(lines) * step) // 2
        for index, line in enumerate(lines):
            pen.text(
                (MARGIN, top + index * step),
                line,
                font=title_font,
                fill=str(self.canvas["title_color"]),
            )

        pen.text(
            (MARGIN, height - MARGIN - int(self.font_paths["foot_size"]) * 2 - 16),
            f"마감 · {request.deadline}",
            font=foot_font,
            fill=accent,
        )
        pen.text(
            (MARGIN, height - MARGIN - int(self.font_paths["foot_size"])),
            str(self.canvas["service_name"]),
            font=foot_font,
            fill=muted,
        )
        return canvas, by_model

    def _canvas_for(
        self, request: CardRequest, *, width: int, height: int
    ) -> tuple[Image.Image, bool]:
        """바탕을 만든다. 모형이 있으면 배경을 맡기고, 실패하면 **단색으로 떨어진다.**

        "모형이 그렸는가"를 객체에 저장하지 않고 함께 돌려주는 이유: 이 구현은 얼려 두었고,
        한 객체가 여러 회차에 쓰인다. 저장하면 앞 회차의 답이 뒤 회차의 보고에 섞인다.
        """
        if self.background is not None:
            try:
                drawn = self.background(request.category)
            except Exception:  # noqa: BLE001 — 배경 때문에 발행이 멈추지 않는다
                drawn = None
            if drawn:
                try:
                    from io import BytesIO

                    picture = Image.open(BytesIO(drawn)).convert("RGB")
                    return picture.resize((width, height)), True
                except Exception:  # noqa: BLE001
                    pass
        return Image.new("RGB", (width, height), str(self.canvas["background"])), False


@dataclass(frozen=True)
class DisabledCards:
    """카드를 만들지 않는다. **조용히 성공하지 않는다** — 왜 없는지를 값으로 말한다."""

    why: str = "카드 선언을 읽지 못했다"

    def card_for(self, request: CardRequest) -> Card:
        return Card(reason=self.why)


def cards_from(declared: dict[str, Any], *, background: BackgroundMaker | None = None) -> Any:
    """선언에서 구현을 만든다. 선언이 모자라면 **끄지 않고** 이유를 든 채로 돈다."""
    try:
        output = declared["output"]
        return TemplateCards(
            directory=Path(str(output["directory"])),
            public_base=str(output["public_base"]),
            canvas=dict(declared["canvas"]),
            font_paths=dict(declared["font"]),
            background=background if str(declared["background"]["source"]) == "model" else None,
        )
    except (KeyError, TypeError) as error:
        return DisabledCards(why=f"카드 선언이 모자라다({type(error).__name__})")
