"""서비스 이야기를 그려 공개 폴더에 두는 구현.

역할/범위: `MarketingStoryPort`를 만족한다. 색과 고정 문구는 `marketing/stories.toml`이, 글꼴과 폴더는
`marketing/cards.toml`이 쥔다 — 공고 카드뉴스와 같은 글꼴로, 같은 자리에 둔다.

공고 카드뉴스와 **일부러 다르게 보인다.** 프로필 격자에서 매일의 모음(어두운 바탕)과 이야기(서비스의 색)가
한눈에 갈린다. 글자는 가장자리 여백 안에만 둔다 — 미리보기와 격자가 가장자리를 깎는다.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from PIL import Image, ImageDraw, ImageFont

from src.core.ports.marketing_card import Deck
from src.core.ports.marketing_story import CHAT, COVER, OUTRO, SCREEN, StoryRequest, StorySlide
from src.infra.marketing.cards import MARGIN, WEIGHTS, _font, _wrapped, address

#: 모서리를 매끄럽게 하려고 크게 그려 줄이는 배수.
_SMOOTH: Final = 4
_EMPHASIS: Final = re.compile(r"(\*[^*]+\*)")


def _rounded(
    picture: Image.Image,
    radius: int,
    *,
    corners: tuple[bool, bool, bool, bool] = (True, True, True, True),
) -> Image.Image:
    size = (picture.width * _SMOOTH, picture.height * _SMOOTH)
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, size[0] - 1, size[1] - 1), radius=radius * _SMOOTH, fill=255, corners=corners
    )
    cut = picture.convert("RGBA")
    cut.putalpha(mask.resize(picture.size, Image.Resampling.LANCZOS))
    return cut


@dataclass(frozen=True)
class StoryCards:
    """선언대로 한 벌을 그린다."""

    directory: Path
    public_base: str
    screens: Path
    canvas: dict[str, Any]
    font_paths: dict[str, Any]
    copy: dict[str, Any]

    def story_for(self, request: StoryRequest) -> Deck:
        if not request.site_url.startswith(("https://", "http://")):
            return Deck(reason="서비스 주소가 없다 — 서비스로 가는 길이 없는 그림은 그리지 않았다")
        needed = [Path(str(self.font_paths.get(weight, ""))) for weight in WEIGHTS]
        needed += [self.screens / one.screen for one in request.slides if one.screen]
        if lost := next((path for path in needed if not path.is_file()), None):
            return Deck(reason=f"그릴 재료가 없다({lost})")

        # 내용이 바뀌면 이름도 바뀐다. 같은 날 고친 그림이 옛 파일에 가려지지 않는다.
        seed = repr(request).encode()
        stem = f"{request.day}-{hashlib.sha256(seed).hexdigest()[:12]}"
        names = [f"{stem}-{index:02d}.png" for index in range(1, len(request.slides) + 1)]
        targets = [self.directory / name for name in names]
        urls = tuple(f"{self.public_base.rstrip('/')}/{name}" for name in names)
        if all(target.is_file() for target in targets):
            # 이미 올라간 게시물이 가리키는 주소다. 다시 그리지 않는다.
            return Deck(urls=urls)
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            for number, (slide, target) in enumerate(zip(request.slides, targets, strict=True), 1):
                self.draw(request, slide, number).save(target, format="PNG", optimize=True)
        except OSError as error:
            return Deck(reason=f"그림을 쓰지 못했다({type(error).__name__})")
        return Deck(urls=urls)

    def draw(self, request: StoryRequest, slide: StorySlide, number: int) -> Image.Image:
        if slide.kind == COVER:
            return self._cover(request, slide)
        if slide.kind == OUTRO:
            return self._outro(request, slide)
        picture, pen = self._page(request, number)
        if slide.kind == SCREEN:
            self._screen(picture, pen, slide)
        elif slide.kind == CHAT:
            self._chat(pen, slide)
        else:
            self._text(pen, slide)
        return picture

    # ── 그리는 자리 ──────────────────────────────────────────────────────

    def _f(self, weight: str, size: int) -> ImageFont.FreeTypeFont:
        return _font(str(self.font_paths[weight]), size)

    def _c(self, name: str) -> str:
        return str(self.canvas[name])

    @property
    def _size(self) -> tuple[int, int]:
        return int(self.canvas["width"]), int(self.canvas["height"])

    @property
    def _right(self) -> int:
        return self._size[0] - MARGIN

    def _title(
        self,
        pen: ImageDraw.ImageDraw,
        text: str,
        top: int,
        *,
        size: int,
        fill: str,
        point: str,
        spacing: float = 1.26,
    ) -> int:
        """제목. 줄은 선언한 대로 나누고, 넘치면 전체 크기를 줄인다. 다음 줄의 위쪽 y를 돌려준다."""
        lines = text.splitlines()
        plain = [line.replace("*", "") for line in lines]
        while size > 40 and max(self._f("heavy", size).getlength(one) for one in plain) > (
            self._right - MARGIN
        ):
            size -= 2
        font = self._f("heavy", size)
        for line in lines:
            left = float(MARGIN)
            for part in _EMPHASIS.split(line):
                strong = part.startswith("*") and part.endswith("*") and len(part) > 2
                shown = part[1:-1] if strong else part
                pen.text((left, top), shown, font=font, fill=point if strong else fill)
                left += font.getlength(shown)
            top += round(size * spacing)
        return top

    def _page(self, request: StoryRequest, number: int) -> tuple[Image.Image, ImageDraw.ImageDraw]:
        """안쪽 장의 바탕: 위에 서비스 이름과 몇 번째 장인지."""
        picture = Image.new("RGB", self._size, self._c("paper"))
        pen = ImageDraw.Draw(picture)
        pen.text(
            (MARGIN, 92),
            request.brand,
            font=self._f("heavy", 32),
            fill=self._c("accent"),
            anchor="lm",
        )
        total = len(request.slides)
        left = self._right - total * 26 + 12
        for index in range(1, total + 1) if total > 1 else ():
            pen.ellipse(
                (left, 85, left + 14, 99),
                fill=self._c("accent") if index == number else self._c("on_accent_soft"),
            )
            left += 26
        return picture, pen

    def _phone(
        self, slide: StorySlide, *, width: int, height: int, bleed: bool = False
    ) -> Image.Image:
        """실제 화면을 둥근 틀에 넣는다. 화면이 틀보다 짧으면 틀도 거기서 맺는다.

        `bleed`면 맺지 않고 화면의 바탕색으로 아래까지 잇는다 — 표지처럼 아래가 잘려 보이는 자리에 쓴다.
        """
        with Image.open(self.screens / slide.screen) as opened:
            shot = opened.convert("RGB")
        if slide.mark:
            ImageDraw.Draw(shot).rounded_rectangle(
                (22, slide.mark[0], shot.width - 22, slide.mark[1]),
                radius=40,
                outline=self._c("mark"),
                width=9,
            )
        edge = 14
        inner = width - edge * 2
        scale = inner / shot.width
        shot = shot.crop((0, min(slide.top, shot.height - 1), shot.width, shot.height))
        shot = shot.resize((inner, round(shot.height * scale)), Image.Resampling.LANCZOS)
        # 둥근 모서리가 첫 줄의 글자를 깎지 않게 위를 비운다.
        tall = max(shot.height + 34, height if bleed else 0)
        padded = Image.new("RGB", (inner, tall), shot.getpixel((2, 0)))
        padded.paste(shot, (0, 34))
        shot = padded
        whole = shot.height + edge * 2 <= height
        shown = shot.crop((0, 0, inner, min(shot.height, height - edge)))
        frame = Image.new(
            "RGB", (width, shown.height + edge * (2 if whole else 1)), self._c("frame")
        )
        ends = (True, True, whole, whole)
        cut = _rounded(shown, 40, corners=ends)
        frame.paste(cut, (edge, edge), cut)
        return _rounded(frame, 54, corners=ends)

    def _cover(self, request: StoryRequest, slide: StorySlide) -> Image.Image:
        width, height = self._size
        picture = Image.new("RGB", (width, height), self._c("accent"))
        pen = ImageDraw.Draw(picture)
        pen.text((MARGIN, 104), slide.kicker, font=self._f("bold", 42), fill=self._c("on_accent"))
        after = self._title(
            pen,
            slide.title,
            196,
            size=122,
            fill=self._c("on_accent"),
            point=self._c("highlight"),
            spacing=1.22,
        )
        # 화면이 아래에서 올라온다. "실제로 있는 것"이라고 첫 장에서 알게 한다.
        top = after + 64
        phone = self._phone(slide, width=780, height=height - top, bleed=True)
        top = max(top, height - phone.height)
        picture.paste(phone, ((width - phone.width) // 2, top), phone)
        band = Image.new("RGBA", (width, 190), (0, 0, 0, 0))
        shade = ImageDraw.Draw(band)
        red, green, blue = (int(self._c("accent_dark")[at : at + 2], 16) for at in (1, 3, 5))
        for row in range(band.height):
            strength = round(245 * min(1.0, row / 100))
            shade.line((0, row, width, row), fill=(red, green, blue, strength))
        picture.paste(band, (0, height - band.height), band)
        line = height - 62
        pen.text(
            (MARGIN, line),
            request.brand,
            font=self._f("heavy", 36),
            fill=self._c("highlight"),
            anchor="lm",
        )
        pen.text(
            (self._right, line),
            f"{self.copy['swipe']} →",
            font=self._f("bold", 34),
            fill=self._c("on_accent"),
            anchor="rm",
        )
        return picture

    def _text(self, pen: ImageDraw.ImageDraw, slide: StorySlide) -> None:
        font = self._f("medium", 45)
        inner = self._right - MARGIN - 150
        wrapped = [_wrapped(line, font, inner, 2) for line in slide.lines]
        block = sum(110 + len(rows) * 58 + 30 for rows in wrapped) + 60
        top = self._middle(slide, block)
        top = self._title(
            pen, slide.title, top, size=88, fill=self._c("ink"), point=self._c("accent")
        )
        top += 60
        for number, rows in enumerate(wrapped, 1):
            tall = 110 + len(rows) * 58
            pen.rounded_rectangle(
                (MARGIN, top, self._right, top + tall), radius=32, fill=self._c("card")
            )
            middle = top + tall // 2
            pen.ellipse(
                (MARGIN + 36, middle - 28, MARGIN + 92, middle + 28), fill=self._c("accent_soft")
            )
            if slide.numbered:
                pen.text(
                    (MARGIN + 64, middle),
                    str(number),
                    font=self._f("heavy", 32),
                    fill=self._c("accent"),
                    anchor="mm",
                )
            else:
                self._dots(pen, MARGIN + 64, middle)
            y = middle - (len(rows) - 1) * 29
            for row in rows:
                pen.text((MARGIN + 122, y), row, font=font, fill=self._c("ink"), anchor="lm")
                y += 58
            top += tall + 30

    def _middle(self, slide: StorySlide, block: int) -> int:
        """제목과 그 아래 덩어리를 함께 놓을 때의 위쪽 y. 아래가 휑하게 비지 않게 가운데에 둔다."""
        title = len(slide.title.splitlines()) * 111
        return max(200, 130 + (self._size[1] - 200 - title - block) // 2)

    def _dots(self, pen: ImageDraw.ImageDraw, left: int, middle: int) -> None:
        """말줄임표 모양. 순서가 없는 상황들을 나열할 때 쓴다."""
        for shift in (-13, 0, 13):
            pen.ellipse(
                (left + shift - 4, middle - 4, left + shift + 4, middle + 4), fill=self._c("accent")
            )

    def _chat(self, pen: ImageDraw.ImageDraw, slide: StorySlide) -> None:
        font = self._f("bold", 58)
        width = 800
        top = self._middle(slide, 560)
        top = self._title(
            pen, slide.title, top, size=88, fill=self._c("ink"), point=self._c("accent")
        )
        top += 90
        for line in slide.lines:
            rows = _wrapped(line, font, width - 120, 5)
            tall = len(rows) * 80 + 96
            left = self._right - width
            # 오른쪽 아래만 각지게 — 내가 보낸 말풍선이다.
            pen.rounded_rectangle(
                (left, top, self._right, top + tall),
                radius=56,
                fill=self._c("accent"),
                corners=(True, True, False, True),
            )
            y = top + 48 + 40
            for row in rows:
                pen.text((left + 60, y), row, font=font, fill=self._c("on_accent"), anchor="lm")
                y += 80
            top += tall + 40
        if slide.note:
            pen.text(
                (self._right, top + 16),
                slide.note,
                font=self._f("medium", 34),
                fill=self._c("muted"),
                anchor="ra",
            )

    def _screen(self, picture: Image.Image, pen: ImageDraw.ImageDraw, slide: StorySlide) -> None:
        top = self._title(
            pen, slide.title, 176, size=72, fill=self._c("ink"), point=self._c("accent")
        )
        if slide.note:
            pen.text(
                (MARGIN, top + 14), slide.note, font=self._f("medium", 34), fill=self._c("muted")
            )
            top += 66
        top += 44
        phone = self._phone(slide, width=860, height=self._size[1] - top)
        picture.paste(phone, ((self._size[0] - phone.width) // 2, top), phone)

    def _outro(self, request: StoryRequest, slide: StorySlide) -> Image.Image:
        picture = Image.new("RGB", self._size, self._c("accent"))
        pen = ImageDraw.Draw(picture)
        pen.text(
            (MARGIN, 92),
            request.brand,
            font=self._f("heavy", 36),
            fill=self._c("highlight"),
            anchor="lm",
        )
        top = self._title(
            pen,
            slide.title,
            250,
            size=108,
            fill=self._c("on_accent"),
            point=self._c("highlight"),
            spacing=1.24,
        )
        pen.text(
            (MARGIN, top + 30), slide.note, font=self._f("medium", 42), fill=self._c("on_accent")
        )

        box = self._size[1] - 480
        pen.rounded_rectangle(
            (MARGIN, box, self._right, box + 200), radius=36, fill=self._c("on_accent")
        )
        pen.text(
            (MARGIN + 48, box + 44),
            str(self.copy["outro_label"]),
            font=self._f("bold", 34),
            fill=self._c("muted"),
        )
        site = address(request.site_url)
        size = 46
        while size > 24 and self._f("heavy", size).getlength(site) > self._right - MARGIN - 96:
            size -= 2
        pen.text(
            (MARGIN + 48, box + 128),
            site,
            font=self._f("heavy", size),
            fill=self._c("accent"),
            anchor="lm",
        )
        pen.text(
            (MARGIN, self._size[1] - 170),
            str(self.copy["outro_follow"]),
            font=self._f("medium", 34),
            fill=self._c("on_accent_soft"),
        )
        return picture


def story_cards_from(
    stories: dict[str, Any], cards: dict[str, Any], *, screens: Path
) -> StoryCards:
    """두 선언에서 구현을 만든다."""
    return StoryCards(
        directory=Path(str(cards["output"]["directory"])),
        public_base=str(cards["output"]["public_base"]),
        screens=screens,
        canvas=dict(stories["canvas"]),
        font_paths=dict(cards["font"]),
        copy=dict(stories["copy"]),
    )
