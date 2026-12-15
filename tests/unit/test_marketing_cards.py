"""카드 그림이 **읽히는 채로** 만들어지고, 만들지 못한 날이 조용히 지나가지 않는지 고정한다.

왜 이것들이 중요한가: Instagram은 그림이 없으면 올라가지 않는다. 그림이 잘못 만들어지는 길은
둘인데 **둘 다 조용하다** — 글꼴이 없으면 제목 자리에 네모가 찍힌 채로 올라가고, 폴더에 쓰지
못하면 아무것도 없이 건너뛴 것처럼 보인다.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
from PIL import ImageFont

from src.core.ports.marketing_card import Card, CardRequest
from src.infra.marketing.cards import DisabledCards, TemplateCards, _wrapped, cards_from
from src.infra.marketing.publishers import InstagramPublisher

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
DECLARATION = CRAWLING_ROOT / "marketing" / "cards.toml"


#: 시험이 도는 기계에서 찾을 수 있는 글꼴 후보. 운영 이미지가 쓰는 글꼴(나눔)은 러너에 없을 수
#: 있으므로, **그리기 자체**를 보는 시험은 아무 글꼴이나 쓴다 — 한글이 그려지는지는 글꼴이
#: 결정하고, 그것은 아래 `test_the_image_installs_the_font_the_declaration_points_at`가 본다.
FONT_CANDIDATES = (
    (
        "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
        "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
    ),
    (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ),
    ("C:/Windows/Fonts/malgun.ttf", "C:/Windows/Fonts/malgunbd.ttf"),
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
)


@pytest.fixture
def font_pair() -> dict[str, str]:
    for regular, bold in FONT_CANDIDATES:
        if Path(regular).is_file() and Path(bold).is_file():
            return {"regular": regular, "bold": bold}
    pytest.skip("이 기계에 쓸 수 있는 글꼴이 없다")


@pytest.fixture
def declared() -> dict:
    return tomllib.loads(DECLARATION.read_text(encoding="utf-8"))


def _request(**changes) -> CardRequest:
    values = {
        "slot_title": "오늘 새로 들어온 것",
        "title": "대학생 아이디어 공모전",
        "deadline": "2027-01-15",
        "category": "contest",
        "item_id": "abc123",
        "day": "2026-12-15",
    }
    values.update(changes)
    return CardRequest(**values)


def test_a_missing_font_does_not_make_a_card(tmp_path, declared):
    """글꼴이 없으면 **그리지 않는다.**

    Pillow는 글꼴이 없으면 기본 글꼴로 그리고, 거기에는 한글이 없다. 그대로 두면 제목 자리에
    네모가 찍힌 카드가 조용히 올라간다 — 읽히지 않는 카드는 올리지 않느니만 못하다.
    """
    maker = TemplateCards(
        directory=tmp_path,
        public_base="https://example.test/cards",
        canvas=dict(declared["canvas"]),
        font_paths={**declared["font"], "regular": "/없는/글꼴.ttf", "bold": "/없는/글꼴.ttf"},
    )

    card = maker.card_for(_request())

    assert not card.made
    assert "글꼴" in card.reason
    assert not list(tmp_path.glob("*.png")), "그리지 않기로 했는데 파일이 남았다"


def test_the_same_material_on_the_same_day_keeps_one_file(tmp_path, declared, font_pair):
    """재시도가 **새 파일을 쌓지 않는다.**

    이름을 소재와 날짜에서 결정적으로 짓는 이유가 이것이다. 회차가 두 번 돌면 같은 주소를
    가리켜야 한다 — 이미 올라간 게시물이 그 주소를 가리키고 있다.
    """
    maker = TemplateCards(
        directory=tmp_path,
        public_base="https://example.test/cards",
        canvas=dict(declared["canvas"]),
        font_paths={**declared["font"], **font_pair},
    )

    first = maker.card_for(_request())
    second = maker.card_for(_request())

    assert first.made and first.url == second.url
    assert len(list(tmp_path.glob("*.png"))) == 1


def test_a_different_day_gets_a_different_file(tmp_path, declared, font_pair):
    """날짜가 다르면 다른 파일이다 — 어제 올린 게시물의 그림을 덮어쓰지 않는다."""
    maker = TemplateCards(
        directory=tmp_path,
        public_base="https://example.test/cards",
        canvas=dict(declared["canvas"]),
        font_paths={**declared["font"], **font_pair},
    )

    first = maker.card_for(_request(day="2026-12-15"))
    second = maker.card_for(_request(day="2026-12-16"))

    assert first.url != second.url


def test_the_name_cannot_carry_a_path(tmp_path, declared, font_pair):
    """소재 식별자에 경로로 읽힐 글자가 섞여 와도 **폴더 밖에 쓰지 않는다.**

    식별자는 수집한 바깥 값이다. 그대로 이름에 쓰면 `../`가 섞여 들어오는 날 폴더 밖에 파일이
    생긴다 — 그래서 이름은 식별자에서 **계산**하고, 식별자를 그대로 쓰지 않는다.
    """
    maker = TemplateCards(
        directory=tmp_path,
        public_base="https://example.test/cards",
        canvas=dict(declared["canvas"]),
        font_paths={**declared["font"], **font_pair},
    )

    card = maker.card_for(_request(item_id="../../etc/passwd"))

    assert card.made
    written = list(tmp_path.glob("*.png"))
    assert len(written) == 1
    assert written[0].parent == tmp_path, "폴더 밖에 썼다"


def test_a_long_title_is_cut_not_spilled(declared, font_pair):
    """긴 제목은 줄 수 상한에서 맺는다 — 넘치면 피드에서 아무것도 읽히지 않는다."""
    font = ImageFont.truetype(font_pair["bold"], int(declared["font"]["title_size"]))

    lines = _wrapped("가" * 400, font, 900)

    assert len(lines) <= 5
    assert lines[-1].endswith("…")


def test_a_title_without_spaces_still_wraps(declared, font_pair):
    """띄어쓰기 없는 긴 토막도 나뉜다 — 한글 공고 제목에 자주 들어온다."""
    font = ImageFont.truetype(font_pair["bold"], int(declared["font"]["title_size"]))

    lines = _wrapped("공모전안내문" * 20, font, 900)

    assert len(lines) > 1


def test_a_broken_declaration_says_why_instead_of_pretending():
    """선언이 모자라면 **조용히 성공하지 않는다.** 왜 그림이 없는지가 보고에 남아야 한다."""
    maker = cards_from({"output": {}})

    card = maker.card_for(_request())

    assert not card.made and card.reason


def test_the_disabled_one_never_claims_success():
    assert DisabledCards().card_for(_request()).made is False


def test_instagram_without_a_picture_skips_rather_than_fails():
    """그림이 없는 날은 **건너뜀**이다.

    실패로 적으면 손댈 곳이 이 플랫폼에 있다는 말이 되는데, 실제로 손댈 곳은 그림 쪽이다.
    """
    publisher = InstagramPublisher(access_token="t", account_id="1")

    result = publisher.publish("글", image_url="")

    assert result.skipped and "그림" in result.reason


def test_every_publisher_takes_the_picture_slot():
    """**모든 구현**이 그림 자리를 받는다.

    받지 않는 구현이 하나라도 있으면 회차가 플랫폼 이름으로 분기해야 하고, 그 분기는 플랫폼이
    하나 늘 때마다 늘어난다. 그리고 그 어긋남은 **올리는 순간에만** 드러난다 — 앞의 플랫폼에는
    이미 글이 올라간 채다.
    """
    from src.infra.marketing import publishers as module

    made = [
        module.ThreadsPublisher(access_token="", user_id=""),
        module.InstagramPublisher(access_token="", account_id=""),
        module.LinkedInPublisher(access_token="", author_urn=""),
        module.XPublisher(api_key="", api_secret="", access_token="", access_secret=""),
    ]

    for publisher in made:
        result = publisher.publish("글", image_url="https://example.test/a.png")
        assert result.skipped, f"{publisher.platform}이 그림 자리를 받지 못했다"


def test_the_declaration_carries_everything_the_maker_reads(declared):
    """선언에 빠진 칸이 있으면 **배포된 뒤에** 드러난다 — 여기서 먼저 막는다."""
    assert set(declared) >= {"output", "canvas", "font", "background"}
    assert set(declared["output"]) >= {"directory", "public_base"}
    assert set(declared["font"]) >= {"regular", "bold", "title_size", "head_size", "foot_size"}
    assert set(declared["canvas"]) >= {
        "width",
        "height",
        "background",
        "title_color",
        "accent_color",
        "muted_color",
        "service_name",
    }


def test_the_prompt_never_carries_the_title(declared):
    """배경 프롬프트에 **제목을 넣지 않는다** — 넣으면 모형이 그 제목을 글자로 그리려 한다."""
    prompt = str(declared["background"]["prompt"])

    assert "{title}" not in prompt
    assert "{category}" in prompt
    assert "글자" in prompt, "글자를 넣지 말라는 말이 빠졌다"


def test_a_card_without_a_url_is_not_made():
    assert Card(reason="무엇이든").made is False


def test_the_image_installs_the_font_the_declaration_points_at():
    """선언이 가리키는 글꼴을 **이미지가 실제로 설치하는지** 본다.

    이 짝이 어긋나면 배포된 뒤에야 드러나고, 그 모습은 "Instagram만 매일 건너뛴다"이다. 러너에
    그 글꼴이 없어도 이 검사는 돈다 — 파일이 아니라 **선언과 이미지의 합의**를 보기 때문이다.
    """
    declared = tomllib.loads(DECLARATION.read_text(encoding="utf-8"))
    dockerfile = (CRAWLING_ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert "fonts-nanum" in dockerfile, "이미지가 한글 글꼴을 설치하지 않는다"
    for key in ("regular", "bold"):
        path = str(declared["font"][key])
        assert "/nanum/" in path, f"선언의 {key} 글꼴이 설치하는 꾸러미 밖을 가리킨다: {path}"


def test_the_round_asks_for_a_card_before_it_publishes():
    """회차가 **올리기 전에** 그림을 만드는지 본다.

    순서가 뒤집히면 그림 없이 올리려 들고, 그 거절은 매일 같은 실패로 쌓인다.
    """
    source = (CRAWLING_ROOT / "scripts" / "marketing" / "run_round.py").read_text(encoding="utf-8")

    asked = source.index("cards.card_for(")
    published = source.index("publish(text, image_url=")

    assert asked < published, "그림을 만들기 전에 올리고 있다"


def test_everything_points_at_the_same_folder():
    """선언·API 배포·회차 래퍼가 **같은 폴더**를 가리키는지 본다.

    세 자리가 걸려 있다: 회차 컨테이너가 그 폴더에 쓰고, API 컨테이너가 같은 폴더를 읽어
    내놓고, 선언이 컨테이너 안에서 보이는 경로를 말한다. 하나라도 어긋나면 **배포가 성공하고
    발행도 성공한 뒤에** Meta가 그림을 가져가지 못해 거절한다 — 그때 드러나는 모습은
    "Instagram만 매일 실패한다"이고, 원인은 어디에도 적혀 있지 않다.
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
    """선언의 공개 주소와 API가 여는 경로가 같은지 본다 — 다르면 404가 돌아온다."""
    declared = tomllib.loads(DECLARATION.read_text(encoding="utf-8"))
    router = (CRAWLING_ROOT / "src" / "api" / "routers" / "marketing_cards.py").read_text(
        encoding="utf-8"
    )

    path = str(declared["output"]["public_base"]).split("://", 1)[1]
    prefix = "/" + path.split("/", 1)[1]

    assert f'prefix="{prefix}"' in router, f"API가 {prefix}를 열지 않는다"
