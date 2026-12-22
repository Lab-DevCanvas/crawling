"""카드뉴스를 그려 공개 폴더에 두는 구현. 여기가 **글꼴과 폴더를 아는 유일한 자리**다.

역할/범위: `MarketingCardPort`를 만족한다. 색·크기·글꼴 경로·주소·고정 문구는 전부 선언
(`marketing/cards.toml`)에서 오고, 분야 색은 회차가 `marketing/digest.toml`에서 읽어 넘긴다.
이 파일은 그 값으로 그리기만 한다.

## 한 벌의 모양 — 사람이 만드는 카드뉴스를 따른다

- **표지**: 무엇의 모음인지(대상과 건수)를 크게. 피드와 프로필 격자에서 이것만 보인다.
- **공고 한 장**: 분야 표시와 남은 날을 맨 위에, 제목을 가장 크게, 그 아래 주최·대상·혜택·접수
  기간. 장마다 번호가 있어 글의 번호와 맞춰 볼 수 있다.
- **마무리**: 저장을 권하고, 서비스가 무엇인지(이름과 한 줄 소개)와 **서비스 주소**를 적는다.
  공고 장 바닥에도 서비스 주소가 있다 — 한 장만 캡처되어 퍼져도 어디서 왔는지 남는다.

4:5 세로(1080×1350)다. 피드에서 가장 크게 보이는 비율이다. 글자는 가장자리 여백 안에만 둔다 —
미리보기와 격자에서 가장자리가 깎인다.

## 왜 같은 열쇠면 다시 그리지 않는가

이름을 날짜와 열쇠에서 **결정적으로** 짓는다. 같은 회차가 재시도되면 같은 파일을 가리킨다 —
재시도마다 새 파일이 쌓이지 않고, 이미 올라간 게시물이 가리키는 주소가 그대로 산다.

## 왜 파일을 지우지 않는가

올라간 게시물이 그 주소를 가리킨다. 지우면 **이미 올라간 게시물의 이미지가 깨진다.**

## 왜 서비스 주소가 없으면 만들지 않는가

카드가 서비스로 데려가는 길은 그 주소뿐이다. 없이 그리면 카드는 멀쩡해 보이고 올라가는 데도
문제가 없어서, 주소가 빠진 채로 매일 올라가도 아무도 모른다. 글꼴과 같이 사유로 돌려준다.

## 왜 글꼴이 없으면 만들지 않는가

글꼴이 없으면 Pillow는 기본 글꼴로 그리고, 기본 글꼴에는 한글이 없다. 그러면 네모가 찍힌
카드가 **조용히 올라간다.** 없을 때는 만들지 않고 그 사실을 사유로 돌려준다.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, Final

from PIL import Image, ImageDraw, ImageFont

from src.core.ports.marketing_card import Deck, DeckRequest, Slide
from src.core.services.marketing.digest_text import SUBSTITUTES as _SUBSTITUTES

#: 가장자리 여백. 미리보기와 프로필 격자가 가장자리를 깎는다.
MARGIN: Final = 90

#: 글꼴 굵기 이름. 선언의 `[font]`가 같은 이름으로 파일을 준다.
WEIGHTS: Final = ("regular", "medium", "bold", "heavy")


@cache
def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def _wrapped(text: str, font: ImageFont.FreeTypeFont, width: int, max_lines: int) -> list[str]:
    """글자 폭을 재어 줄을 나눈다. 넘치면 마지막 줄을 줄임표로 맺는다.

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
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and font.getlength(last + "…") > width:
            last = last[:-1]
        lines[-1] = last.rstrip() + "…"
    return lines


def _drawable(text: str) -> str:
    """글꼴이 그릴 수 있는 글자만 남긴다. 그리지 못하는 글자는 네모로 찍혀 카드가 깨져 보인다.

    한글·영문·숫자·흔한 문장부호만 그린다. 그 밖의 한자는 바꿔 쓰는 표에 있으면 바꾸고,
    없으면 뺀다. 그림 문자(이모지)도 뺀다 — 이 글꼴에는 없다.
    """
    kept = []
    for char in text:
        code = ord(char)
        if char in _SUBSTITUTES:
            kept.append(_SUBSTITUTES[char])
        elif (
            code < 0x2E80
            and not 0x2190 <= code <= 0x2BFF  # 화살표·도형 일부는 글꼴에 없다
            or 0x3000 <= code <= 0x303F
            or 0x3130 <= code <= 0x318F
            or 0xAC00 <= code <= 0xD7A3
            or 0xFF00 <= code <= 0xFFEF
        ):
            kept.append(char)
    return " ".join("".join(kept).split())


def _short(text: str, font: ImageFont.FreeTypeFont, width: int) -> str:
    """한 줄에 들도록 **낱말 경계에서** 줄인다."""
    if font.getlength(text) <= width:
        return text
    words = text.split()
    while len(words) > 1 and font.getlength(" ".join(words) + "…") > width:
        words.pop()
    kept = " ".join(words)
    while kept and font.getlength(kept + "…") > width:
        kept = kept[:-1]
    return kept.rstrip(" ,·|-") + "…"


def address(url: str) -> str:
    """그림에 적는 주소. 눌리지 않는 자리라 `https://`와 끝의 `/`는 읽는 사람에게 소음이다."""
    return url.split("://", 1)[-1].rstrip("/")


def _tint(color: str, amount: float) -> str:
    """색을 흰색 쪽으로 `amount`만큼 옅게."""
    red, green, blue = (int(color[index : index + 2], 16) for index in (1, 3, 5))
    mixed = (round(part + (255 - part) * amount) for part in (red, green, blue))
    return "#" + "".join(f"{part:02X}" for part in mixed)


@dataclass(frozen=True)
class DeckCards:
    """선언대로 한 벌을 그린다. 글자는 **언제나 글꼴이** 그린다."""

    directory: Path
    public_base: str
    canvas: dict[str, Any]
    font_paths: dict[str, Any]
    copy: dict[str, Any]

    # ── 바깥에서 부르는 자리 ─────────────────────────────────────────────

    def deck_for(self, request: DeckRequest) -> Deck:
        if not request.site_url.startswith(("https://", "http://")):
            return Deck(reason="서비스 주소가 없다 — 서비스로 가는 길이 없는 카드는 그리지 않았다")
        for weight in WEIGHTS:
            path = Path(str(self.font_paths.get(weight, "")))
            if not path.is_file():
                return Deck(reason=f"글꼴이 없다({path}) — 한글이 네모로 찍히므로 그리지 않았다")

        seed = f"{request.day}/{request.key}".encode()
        stem = f"{request.day}-{hashlib.sha256(seed).hexdigest()[:12]}"
        total = len(request.slides) + 2
        names = [f"{stem}-{index:02d}.png" for index in range(1, total + 1)]
        base = self.public_base.rstrip("/")
        targets = [self.directory / name for name in names]
        if all(target.is_file() for target in targets):
            # 이미 있는 것을 다시 그리지 않는다 — 같은 주소가 그대로 살아 있어야 한다.
            return Deck(urls=tuple(f"{base}/{name}" for name in names))

        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            pictures = [self.cover(request)]
            pictures += [
                self.slide(request, slide, number=index, total=len(request.slides))
                for index, slide in enumerate(request.slides, start=1)
            ]
            pictures.append(self.outro(request))
            for picture, target in zip(pictures, targets, strict=True):
                picture.save(target, format="PNG", optimize=True)
        except OSError as error:
            return Deck(reason=f"카드를 쓰지 못했다({type(error).__name__})")
        return Deck(urls=tuple(f"{base}/{name}" for name in names))

    # ── 그리는 자리 ──────────────────────────────────────────────────────

    def _f(self, weight: str, size: int) -> ImageFont.FreeTypeFont:
        return _font(str(self.font_paths[weight]), size)

    def _fit(self, text: str, weight: str, size: int, width: int) -> ImageFont.FreeTypeFont:
        """한 줄에 들도록 글자 크기를 줄인다. 주소는 낱말로 끊거나 줄임표로 맺을 수 없다."""
        while size > 20 and self._f(weight, size).getlength(text) > width:
            size -= 2
        return self._f(weight, size)

    def _blank(self, color: str) -> tuple[Image.Image, ImageDraw.ImageDraw]:
        picture = Image.new("RGB", (int(self.canvas["width"]), int(self.canvas["height"])), color)
        return picture, ImageDraw.Draw(picture)

    @property
    def _width(self) -> int:
        return int(self.canvas["width"])

    @property
    def _height(self) -> int:
        return int(self.canvas["height"])

    def _pill(
        self,
        pen: ImageDraw.ImageDraw,
        left: int,
        top: int,
        text: str,
        *,
        font: ImageFont.FreeTypeFont,
        fill: str,
        ink: str,
        pad_x: int = 26,
        height: int = 64,
    ) -> int:
        """둥근 꼬리표 하나. 오른쪽 끝 x를 돌려준다."""
        width = int(font.getlength(text)) + pad_x * 2
        pen.rounded_rectangle(
            (left, top, left + width, top + height), radius=height // 2, fill=fill
        )
        pen.text((left + pad_x, top + height // 2), text, font=font, fill=ink, anchor="lm")
        return left + width

    def cover(self, request: DeckRequest) -> Image.Image:
        dark = str(self.canvas["dark"])
        point = str(self.canvas["point"])
        light = str(self.canvas["on_dark"])
        soft = str(self.canvas["on_dark_muted"])
        picture, pen = self._blank(dark)
        right = self._width - MARGIN

        pen.text((MARGIN, 104), request.brand, font=self._f("heavy", 36), fill=point)
        pen.text(
            (right, 104), request.date_text, font=self._f("medium", 34), fill=soft, anchor="ra"
        )

        # 대상과 건수가 작은 썸네일에서도 읽혀야 한다 — 표지의 일은 그것 하나다.
        top = 220
        pen.text(
            (MARGIN, top),
            str(self.copy["cover_kicker"]).format(audience=request.audience),
            font=self._f("heavy", 46),
            fill=point,
        )
        top += 86
        big = self._f("heavy", 116)
        for line in str(self.copy["cover_title"]).splitlines():
            pen.text((MARGIN, top), line, font=big, fill=light)
            top += 140
        lead = str(self.copy["cover_count_lead"])
        pen.text((MARGIN, top), lead, font=big, fill=light)
        after = MARGIN + int(big.getlength(lead))
        pen.text(
            (after, top), f"{len(request.slides)}{self.copy['cover_unit']}", font=big, fill=point
        )
        top += 160
        pen.text((MARGIN, top), request.count_text, font=self._f("bold", 38), fill=point)
        top += 76

        chip_font = self._f("bold", 27)
        left = MARGIN
        for name, color, amount in request.categories:
            label = f"{name} {amount}"
            width = int(chip_font.getlength(label)) + 40
            if left + width > right:
                left = MARGIN
                top += 64
            left = (
                self._pill(
                    pen,
                    left,
                    top,
                    label,
                    font=chip_font,
                    fill=color,
                    ink="#FFFFFF",
                    pad_x=20,
                    height=52,
                )
                + 12
            )
        top += 92

        # 무엇이 들었는지 전부. 한 줄씩, 낱말 경계에서 줄인다.
        bottom = self._height - 130
        teaser_font = self._f("medium", 31)
        number_font = self._f("bold", 31)
        step = min(50, max(40, (bottom - 70 - top) // max(1, len(request.slides))))
        for index, slide in enumerate(request.slides, start=1):
            teaser = _short(_drawable(slide.title), teaser_font, right - MARGIN - 190)
            pen.text((MARGIN, top), f"{index:02d}", font=number_font, fill=point)
            pen.text((MARGIN + 62, top), teaser, font=teaser_font, fill=light)
            # 마감 임박은 밝은 경고색 — 표지에서 "급한 것"이 먼저 눈에 걸려야 한다.
            closing = slide.kind == "closing"
            pen.text(
                (right, top),
                slide.d_day,
                font=number_font,
                fill=str(self.canvas["urgent_on_dark"]) if closing else soft,
                anchor="ra",
            )
            top += step
        pen.line((MARGIN, bottom - 40, right, bottom - 40), fill="#2E3350", width=2)
        pen.text(
            (MARGIN, bottom), str(self.copy["cover_footer"]), font=self._f("medium", 32), fill=soft
        )
        pen.text((right, bottom), "→", font=self._f("bold", 40), fill=point, anchor="ra")
        return picture

    def slide(self, request: DeckRequest, slide: Slide, *, number: int, total: int) -> Image.Image:
        paper = str(self.canvas["paper"])
        ink = str(self.canvas["ink"])
        muted = str(self.canvas["muted"])
        faint = str(self.canvas["faint"])
        urgent = str(self.canvas["urgent"])
        panel = str(self.canvas["panel"])
        picture, pen = self._blank(paper)
        right = self._width - MARGIN
        width = right - MARGIN
        closing = slide.kind == "closing"
        signal = urgent if closing else slide.color

        pen.rectangle((0, 0, self._width, 18), fill=slide.color)
        tag_font = self._f("bold", 32)
        after = self._pill(
            pen, MARGIN, 96, slide.category, font=tag_font, fill=slide.color, ink="#FFFFFF"
        )
        badge = str(self.copy["badge_closing" if closing else "badge_new"])
        after = self._pill(
            pen, after + 14, 96, badge, font=tag_font, fill=_tint(signal, 0.86), ink=signal
        )
        if slide.region:
            # 지역 한정 공고. 전국 독자가 "나도 되나"를 먼저 알아야 한다.
            self._pill(
                pen,
                after + 14,
                96,
                f"{self.copy['region_mark']}{_drawable(slide.region)}",
                font=tag_font,
                fill=str(self.canvas["region_fill"]),
                ink=str(self.canvas["region_ink"]),
            )
        pen.text(
            (right, 128),
            f"{number:02d} / {total:02d}",
            font=self._f("medium", 30),
            fill=faint,
            anchor="rm",
        )

        # 본문 덩어리의 높이를 먼저 재고, 머리와 바닥 사이 가운데에 놓는다 — 조건이 한 줄뿐인
        # 공고에서 가운데가 휑하게 비지 않게 한다.
        big_text = slide.d_day
        big_font = self._f("heavy", 128)
        title_font = self._f("heavy", 68)
        title_lines = _wrapped(_drawable(slide.title), title_font, width, max_lines=3)
        org_font = self._f("medium", 36)
        org_lines = (
            _wrapped(_drawable(slide.organization), org_font, width, max_lines=1)
            if slide.organization
            else []
        )
        label_font = self._f("bold", 32)
        value_font = self._f("medium", 36)
        pad = 44
        value_left = MARGIN + pad + 130
        rows = [
            (
                str(self.copy[key]),
                _wrapped(_drawable(value), value_font, right - pad - value_left, 2),
            )
            for key, value in (
                ("row_kind" if slide.target_is_kind else "row_target", slide.target),
                ("row_benefit", slide.benefit),
                ("row_period", slide.period),
            )
            if _drawable(value)
        ]
        panel_height = (
            sum(len(lines) * 52 for _, lines in rows) + 30 * (len(rows) - 1) + pad * 2
            if rows
            else 0
        )
        block = (
            170
            + len(title_lines) * 90
            + (56 if org_lines else 0)
            + (40 + panel_height if rows else 0)
            + 48
            + 120
        )
        # 큰 글자의 자리는 **고정한다.** 넘길 때마다 위아래로 움직이면 같은 시리즈로 읽히지 않는다.
        # 남는 높이는 아래로 간다.
        del block
        top = 210

        pen.text((MARGIN - 6, top), big_text, font=big_font, fill=signal)
        top += 170
        for line in title_lines:
            pen.text((MARGIN, top), line, font=title_font, fill=ink)
            top += 90
        for line in org_lines:
            pen.text((MARGIN, top + 6), line, font=org_font, fill=muted)
            top += 56
        if rows:
            top += 40
            pen.rounded_rectangle((MARGIN, top, right, top + panel_height), radius=28, fill=panel)
            line_top = top + pad
            for label, lines in rows:
                pen.text((MARGIN + pad, line_top + 2), label, font=label_font, fill=faint)
                for line in lines:
                    pen.text((value_left, line_top), line, font=value_font, fill=ink)
                    line_top += 52
                line_top += 30
            top += panel_height
        top += 48

        # 마감 띠. 장을 넘기다 가장 먼저 눈에 걸려야 하는 값이다.
        pen.rounded_rectangle((MARGIN, top, right, top + 120), radius=28, fill=_tint(signal, 0.9))
        pen.text(
            (MARGIN + pad, top + 60),
            str(self.copy["banner_label"]),
            font=self._f("bold", 36),
            fill=signal,
            anchor="lm",
        )
        pen.text(
            (right - pad, top + 60),
            _drawable(slide.deadline),
            font=self._f("heavy", 46),
            fill=signal,
            anchor="rm",
        )

        bottom = self._height - 110
        pen.text(
            (MARGIN, bottom),
            request.brand,
            font=self._f("heavy", 30),
            fill=slide.color,
            anchor="lm",
        )
        brand_width = int(self._f("heavy", 30).getlength(request.brand)) + 40
        site = address(request.site_url)
        pen.text(
            (right, bottom),
            site,
            font=self._fit(site, "medium", 28, width - brand_width),
            fill=muted,
            anchor="rm",
        )
        return picture

    def outro(self, request: DeckRequest) -> Image.Image:
        dark = str(self.canvas["dark"])
        point = str(self.canvas["point"])
        light = str(self.canvas["on_dark"])
        soft = str(self.canvas["on_dark_muted"])
        picture, pen = self._blank(dark)
        right = self._width - MARGIN
        pad = 44

        # 위: 저장을 권하는 말과 이 계정이 하는 일. 아래: 서비스가 무엇이고 어디 있는지.
        title_lines = str(self.copy["outro_title"]).splitlines()
        points = list(self.copy["outro_points"])
        link_height = 176
        block = len(title_lines) * 118 + 56 + len(points) * 76 + 48 + link_height
        bottom = self._height - 250
        # 위 여백과 바닥 구분선 사이 가운데에 둔다.
        top = max(110, 110 + (bottom - 40 - 110 - block) // 2)
        big = self._f("heavy", 92)
        for line in title_lines:
            pen.text((MARGIN, top), line, font=big, fill=light)
            top += 118
        top += 56
        row_font = self._f("medium", 38)
        for line in points:
            pen.ellipse((MARGIN, top + 2, MARGIN + 42, top + 44), fill=point)
            pen.line((MARGIN + 10, top + 24, MARGIN + 18, top + 33), fill=dark, width=5)
            pen.line((MARGIN + 18, top + 33, MARGIN + 32, top + 15), fill=dark, width=5)
            pen.text((MARGIN + 66, top), str(line), font=row_font, fill=light)
            top += 76
        top += 48

        # 서비스 주소. 이 게시물에서 읽는 사람이 **갈 수 있는 곳**은 여기 하나다.
        pen.rounded_rectangle(
            (MARGIN, top, right, top + link_height), radius=28, fill=str(self.canvas["panel_dark"])
        )
        pen.text(
            (MARGIN + pad, top + 42),
            str(self.copy["outro_link_label"]),
            font=self._f("bold", 32),
            fill=soft,
        )
        site = address(request.site_url)
        pen.text(
            (MARGIN + pad, top + 98),
            site,
            font=self._fit(site, "heavy", 42, right - MARGIN - pad * 2),
            fill=point,
        )

        pen.line((MARGIN, bottom - 40, right, bottom - 40), fill="#2E3350", width=2)
        pen.text((MARGIN, bottom), request.brand, font=self._f("heavy", 48), fill=point)
        tagline_font = self._f("medium", 31)
        tagline = _short(_drawable(request.tagline), tagline_font, right - MARGIN)
        pen.text((MARGIN, bottom + 68), tagline, font=tagline_font, fill=light)
        pen.text(
            (MARGIN, bottom + 118),
            str(self.copy["outro_footer"]),
            font=self._f("medium", 30),
            fill=soft,
        )
        return picture


@dataclass(frozen=True)
class DisabledCards:
    """카드를 만들지 않는다. **조용히 성공하지 않는다** — 왜 없는지를 값으로 말한다."""

    why: str = "카드 선언을 읽지 못했다"

    def deck_for(self, request: DeckRequest) -> Deck:
        return Deck(reason=self.why)


def cards_from(declared: dict[str, Any]) -> Any:
    """선언에서 구현을 만든다. 선언이 모자라면 **끄지 않고** 이유를 든 채로 돈다."""
    try:
        output = declared["output"]
        return DeckCards(
            directory=Path(str(output["directory"])),
            public_base=str(output["public_base"]),
            canvas=dict(declared["canvas"]),
            font_paths=dict(declared["font"]),
            copy=dict(declared["copy"]),
        )
    except (KeyError, TypeError) as error:
        return DisabledCards(why=f"카드 선언이 모자라다({type(error).__name__})")
