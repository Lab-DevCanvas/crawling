"""카드뉴스가 **읽히는 채로** 만들어지고, 만들지 못한 날이 조용히 지나가지 않는지 고정한다.

왜 이것들이 중요한가: Instagram은 그림이 없으면 올라가지 않는다. 그림이 잘못 만들어지는 길은
둘인데 **둘 다 조용하다** — 글꼴이 없으면 글자 자리에 네모가 찍힌 채로 올라가고, 폴더에 쓰지
못하면 아무것도 없이 건너뛴 것처럼 보인다.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest
from PIL import ImageFont

from src.core.ports.marketing_card import Deck, DeckRequest, Slide
from src.infra.marketing.cards import (
    WEIGHTS,
    DeckCards,
    DisabledCards,
    _drawable,
    _wrapped,
    address,
    cards_from,
)
from src.infra.marketing.publishers import InstagramPublisher

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
DECLARATION = CRAWLING_ROOT / "marketing" / "cards.toml"

#: 시험이 도는 기계에서 찾을 수 있는 글꼴 후보. 운영 이미지의 글꼴은 러너에 없을 수 있으므로
#: **그리기 자체**를 보는 시험은 아무 글꼴이나 쓴다 — 이미지가 선언의 글꼴을 설치하는지는
#: `test_the_image_installs_the_fonts_the_declaration_points_at`가 본다.
FONT_CANDIDATES = (
    "/usr/share/fonts/opentype/pretendard/Pretendard-Bold.otf",
    "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/malgunbd.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
)


@pytest.fixture
def any_font() -> dict[str, str]:
    for path in FONT_CANDIDATES:
        if Path(path).is_file():
            return dict.fromkeys(WEIGHTS, path)
    pytest.skip("이 기계에 쓸 수 있는 글꼴이 없다")


@pytest.fixture
def declared() -> dict:
    return tomllib.loads(DECLARATION.read_text(encoding="utf-8"))


def _maker(tmp_path: Path, declared: dict, fonts: dict[str, str]) -> DeckCards:
    return DeckCards(
        directory=tmp_path,
        public_base="https://example.test/marketing/cards",
        canvas=dict(declared["canvas"]),
        font_paths=fonts,
        copy=dict(declared["copy"]),
    )


def _slide(**changes) -> Slide:
    values = {
        "category": "공모전",
        "color": "#E8590C",
        "kind": "closing",
        "d_day": "D-5",
        "title": "대학생 아이디어 공모전",
        "organization": "주최 기관",
        "target": "대학생",
        "benefit": "총 상금 300만원 外",
        "period": "12/1(화) ~ 12/25(금)",
        "deadline": "12월 25일 (금)",
    }
    values.update(changes)
    return Slide(**values)


def _request(**changes) -> DeckRequest:
    values = {
        "day": "2026-12-20",
        "date_text": "12월 20일 (일)",
        "audience": "대학생",
        "count_text": "마감 임박 1 · 새로 열린 공고 1",
        "categories": (("공모전", "#E8590C", 1), ("대외활동", "#2B8A3E", 1)),
        "slides": (_slide(), _slide(kind="new", d_day="D-30", region="서울")),
        "key": "a,b",
        "brand": "OP FINDER",
        "tagline": "공모전·대외활동·채용·청년정책을 매일 모아 주는 서비스",
        "site_url": "https://site.example.test",
    }
    values.update(changes)
    return DeckRequest(**values)


def test_a_missing_font_does_not_make_a_deck(tmp_path, declared):
    """글꼴이 없으면 **그리지 않는다** — 네모가 찍힌 카드는 올리지 않느니만 못하다."""
    maker = _maker(tmp_path, declared, dict.fromkeys(WEIGHTS, "/없는/글꼴.otf"))

    deck = maker.deck_for(_request())

    assert not deck.made and "글꼴" in deck.reason
    assert not list(tmp_path.glob("*.png")), "그리지 않기로 했는데 파일이 남았다"


def test_a_deck_without_the_site_link_is_not_made(tmp_path, declared):
    """주소 없는 카드는 멀쩡해 보여서 조용히 올라간다 — 그리지 않고 사유를 돌려준다."""
    deck = _maker(tmp_path, declared, dict.fromkeys(WEIGHTS, "/없는/글꼴.otf")).deck_for(
        _request(site_url="")
    )

    assert not deck.made and "서비스 주소" in deck.reason


def test_the_closing_and_every_item_card_draw_the_site_link(
    tmp_path, declared, any_font, monkeypatch
):
    """마무리 장에는 주소와 서비스 소개가, 공고 장 바닥에는 주소가 **실제로 그려진다.**"""
    from PIL import ImageDraw

    drawn: list[str] = []
    original = ImageDraw.ImageDraw.text

    def recording(self, xy, text, *args, **kwargs):
        drawn.append(str(text))
        return original(self, xy, text, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", recording)
    maker = _maker(tmp_path, declared, any_font)
    request = _request()

    maker.outro(request)
    assert address(request.site_url) in drawn
    assert request.tagline in drawn
    for slide in request.slides:
        drawn.clear()
        maker.slide(request, slide, number=1, total=len(request.slides))
        assert address(request.site_url) in drawn


def test_the_drawn_address_drops_the_scheme():
    assert address("https://integrated-information-portal.vercel.app/") == (
        "integrated-information-portal.vercel.app"
    )


def test_a_deck_has_a_cover_every_slide_and_a_closing(tmp_path, declared, any_font):
    deck = _maker(tmp_path, declared, any_font).deck_for(_request())

    assert deck.made
    assert len(deck.urls) == len(_request().slides) + 2
    assert len(list(tmp_path.glob("*.png"))) == len(deck.urls)


def test_the_same_deck_on_the_same_day_keeps_its_files(tmp_path, declared, any_font):
    """재시도가 **새 파일을 쌓지 않는다** — 이미 올라간 게시물이 그 주소를 가리킨다."""
    maker = _maker(tmp_path, declared, any_font)

    first = maker.deck_for(_request())
    second = maker.deck_for(_request())

    assert first.urls == second.urls
    assert len(list(tmp_path.glob("*.png"))) == len(first.urls)


def test_a_different_day_gets_different_files(tmp_path, declared, any_font):
    maker = _maker(tmp_path, declared, any_font)

    assert (
        maker.deck_for(_request(day="2026-12-20")).urls
        != maker.deck_for(_request(day="2026-12-21")).urls
    )


def test_file_names_are_ones_the_api_serves(tmp_path, declared, any_font):
    """이름은 열쇠에서 **계산**한다 — 수집한 바깥 값에 경로 글자가 섞여 와도 폴더 밖에 쓰지 않는다."""
    from src.api.routers.marketing_cards import NAME

    deck = _maker(tmp_path, declared, any_font).deck_for(_request(key="../../etc/passwd"))

    for url in deck.urls:
        assert NAME.match(url.rsplit("/", 1)[1]), url
    assert all(path.parent == tmp_path for path in tmp_path.glob("*.png"))


def test_a_long_title_is_cut_not_spilled(any_font):
    font = ImageFont.truetype(any_font["heavy"], 68)

    lines = _wrapped("가" * 400, font, 900, max_lines=3)

    assert len(lines) == 3 and lines[-1].endswith("…")


def test_a_title_without_spaces_still_wraps(any_font):
    font = ImageFont.truetype(any_font["heavy"], 68)

    assert len(_wrapped("공모전안내문" * 20, font, 900, max_lines=3)) > 1


def test_letters_the_font_cannot_draw_are_replaced_or_dropped():
    """글꼴에 없는 글자는 네모로 찍힌다. 흔한 한자는 한글로 바꾸고, 그림 문자는 뺀다."""
    assert _drawable("상금 100만원 外") == "상금 100만원 외"
    assert _drawable("🍀 봉사단 모집 🧣") == "봉사단 모집"


def test_a_broken_declaration_says_why_instead_of_pretending():
    deck = cards_from({"output": {}}).deck_for(_request())

    assert not deck.made and deck.reason


def test_the_disabled_one_never_claims_success():
    assert DisabledCards().deck_for(_request()).made is False
    assert Deck(reason="무엇이든").made is False


def test_instagram_without_a_picture_skips_rather_than_fails():
    """그림이 없는 날은 **건너뜀**이다 — 손댈 곳은 그림 쪽이다."""
    result = InstagramPublisher(access_token="t", account_id="1").publish("글", images=())

    assert result.skipped and "그림" in result.reason


def test_every_publisher_takes_the_picture_and_reply_slots():
    """**모든 구현**이 같은 모양으로 불린다 — 받지 않는 구현이 있으면 회차가 플랫폼 이름으로 분기한다."""
    from src.infra.marketing import publishers as module

    made = [
        module.ThreadsPublisher(access_token="", user_id=""),
        module.InstagramPublisher(access_token="", account_id=""),
        module.LinkedInPublisher(access_token="", author_urn=""),
        module.XPublisher(api_key="", api_secret="", access_token="", access_secret=""),
    ]

    for publisher in made:
        result = publisher.publish("글", images=("https://example.test/a.png",), replies=("댓글",))
        assert result.skipped, f"{publisher.platform}이 그림·댓글 자리를 받지 못했다"


def test_the_declaration_carries_everything_the_maker_reads(declared):
    """선언에 빠진 칸이 있으면 **배포된 뒤에** 드러난다 — 여기서 먼저 막는다."""
    source = (CRAWLING_ROOT / "src" / "infra" / "marketing" / "cards.py").read_text(
        encoding="utf-8"
    )

    assert set(declared) >= {"output", "canvas", "font", "copy"}
    assert set(declared["font"]) >= set(WEIGHTS)
    for table in ("canvas", "copy"):
        used = set(re.findall(rf'self\.{table}\["(\w+)"\]', source))
        used |= set(re.findall(rf"self\.{table}\['(\w+)'\]", source))
        assert used <= set(declared[table]), (
            f"`{table}`에 없는 칸을 읽는다: {used - set(declared[table])}"
        )


def test_the_image_installs_the_fonts_the_declaration_points_at(declared):
    """선언이 가리키는 글꼴을 **이미지가 실제로 설치하는지** 본다.

    이 짝이 어긋나면 배포된 뒤에야 드러나고, 그 모습은 "Instagram만 매일 건너뛴다"이다.
    """
    dockerfile = (CRAWLING_ROOT / "Dockerfile").read_text(encoding="utf-8")
    installer = (CRAWLING_ROOT / "deploy" / "fonts" / "install_fonts.py").read_text(
        encoding="utf-8"
    )
    folder = re.search(r"install_fonts\.py (\S+)", dockerfile.split("RUN", 1)[1])

    assert folder, "이미지가 글꼴 설치를 부르지 않는다"
    for weight in WEIGHTS:
        path = Path(str(declared["font"][weight]))
        assert path.parent.as_posix() == folder.group(1), f"{weight} 글꼴이 설치 폴더 밖을 가리킨다"
        assert f'"{path.name}"' in installer, f"설치 목록에 {path.name}이 없다"


def test_the_round_asks_for_a_deck_before_it_publishes():
    source = (CRAWLING_ROOT / "scripts" / "marketing" / "run_round.py").read_text(encoding="utf-8")

    assert source.index("cards.deck_for(") < source.index(".publish(text, images=")


def test_everything_points_at_the_same_folder():
    """선언·API 배포·회차 래퍼가 **같은 폴더**를 가리키는지 본다.

    하나라도 어긋나면 배포와 발행이 성공한 뒤에 Meta가 그림을 가져가지 못해 거절한다.
    """
    declared = tomllib.loads(DECLARATION.read_text(encoding="utf-8"))
    inside = str(declared["output"]["directory"])
    deploy = (CRAWLING_ROOT / "scripts" / "gcp_deploy.sh").read_text(encoding="utf-8")
    wrapper = (CRAWLING_ROOT / "deploy" / "n8n" / "run-round.sh").read_text(encoding="utf-8")

    assert f":{inside}:ro" in deploy, f"API가 {inside}를 읽도록 걸지 않았다"
    assert f":{inside} \\" in wrapper, f"회차가 {inside}에 쓰도록 걸지 않았다"

    host = "/opt/taco/marketing-cards"
    assert f'CARDS_DIR="{host}"' in deploy
    assert f"MARKETING_CARDS_DIR:-{host}" in wrapper, "두 쪽의 기계 폴더가 다르다"


def test_the_public_address_matches_the_route_the_api_serves():
    declared = tomllib.loads(DECLARATION.read_text(encoding="utf-8"))
    router = (CRAWLING_ROOT / "src" / "api" / "routers" / "marketing_cards.py").read_text(
        encoding="utf-8"
    )

    path = str(declared["output"]["public_base"]).split("://", 1)[1]
    prefix = "/" + path.split("/", 1)[1]

    assert f'prefix="{prefix}"' in router, f"API가 {prefix}를 열지 않는다"
