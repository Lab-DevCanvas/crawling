"""회차 진입점의 **판정**을 고정한다 — 무엇을 올리고, 무엇을 세고, 어떤 코드로 끝나는가.

이 파일이 생긴 이유: `scripts/marketing/run_round.py`에는 시험이 하나도 없었는데 회차의 판정이
전부 거기 있었다. 그중 둘은 틀리면 **매일 초록인데 아무 글도 나가지 않는** 상태가 된다 — 이
저장소가 반복해 당한 부류라, 종료 코드 0/1/2를 글자로 묶어 둔다.

회차는 플랫폼마다 **하루 한 편**, 공고 여러 건을 묶은 모음을 올린다.
"""

from __future__ import annotations

import json
import pathlib
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import mongomock
import pytest

from scripts.marketing import run_round
from scripts.orchestration import marketing
from src.core.ports.marketing_publisher import PublishResult
from src.core.services.marketing.limits import POSTS_COLLECTION, month_key
from src.shared.config import Settings, get_settings


class _Posts:
    """올리기만 하는 대역. 네트워크를 쓰지 않는다.

    `has_credentials()`가 있는 이유: 회차는 **키가 들어왔는지**를 구현에 물어 올릴지 정한다.
    대역이 거짓을 돌려주면 "키가 아직 없다"로 보고되는 쪽을 볼 수 있다.
    """

    def __init__(self, platform: str, *, credentials: bool = True) -> None:
        self.platform = platform
        self.sent: list[str] = []
        #: 그림 자리로 무엇이 넘어왔는가(카드뉴스 주소들).
        self.pictures: list[tuple[str, ...]] = []
        #: 댓글로 이어 붙인 글.
        self.replies: list[tuple[str, ...]] = []
        self._credentials = credentials

    def has_credentials(self) -> bool:
        return self._credentials

    def publish(self, text: str, *, images=(), replies=()) -> PublishResult:
        self.sent.append(text)
        self.pictures.append(tuple(images))
        self.replies.append(tuple(replies))
        return PublishResult(
            platform=self.platform,
            posted=True,
            url=f"https://example.invalid/{self.platform}/{len(self.sent)}",
            post_id=f"{self.platform}-{len(self.sent)}",
        )


@pytest.fixture
def database() -> Any:
    return mongomock.MongoClient()["taco"]


#: 원장에 두는 기본 건수. 모음 하나를 채울 만큼(`digest.toml`의 `min_size` 이상).
STORED = 6


def _store(
    database: Any,
    *,
    days_left: int | None = 5,
    fresh: bool = False,
    category: str = "contest",
    count: int = STORED,
) -> None:
    """원장에 공고 여러 건을 둔다. 회차가 보는 필드만 채운다. 분야를 섞어 한 분야 상한에 걸리지
    않게 한다."""
    now = datetime.now(UTC)
    end = "" if days_left is None else (now + timedelta(days=days_left)).date().isoformat()
    categories = [category, "job", "youth-policy"]
    database["common_activities"].insert_many(
        [
            {
                "opportunity_id": f"op-{index}",
                "title": f"공모전 {index}",
                "summary": "요약 한 줄",
                "detail_url": f"https://example.invalid/op-{index}",
                "category": categories[index % len(categories)],
                "period_end": end,
                "last_seen_at": now,
                "first_collected_at": now if fresh else now - timedelta(days=9),
            }
            for index in range(count)
        ]
    )


@pytest.fixture
def brake_released(monkeypatch: pytest.MonkeyPatch) -> None:
    """전체 브레이크를 푼다 — **실제로 켜는 방법과 같은 방법으로.**

    기본값이 "올리지 않는다"이므로, 올라가는 쪽을 보는 시험은 브레이크를 풀어야 한다. 코드를
    고쳐 푸는 대신 환경값을 쓰는 이유: 운영에서 켜는 일이 환경값 하나이고, 시험이 다른 길로
    켜면 그 길만 검증된다.
    """
    monkeypatch.setenv("MARKETING_DRY_RUN", "false")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _declared_platforms() -> tuple[str, ...]:
    """회차가 **실제로 조립하는** 플랫폼 이름들.

    글자로 박아 두지 않는 이유: 다섯 번째 플랫폼이 생기면 이 시험이 그것을 그냥 지나친다 —
    대역이 넷뿐이니 새 플랫폼은 시험 안에서 아예 존재하지 않고, 모든 확인이 초록이다.

    설정을 들여다보지 않는 대역을 넘기는 이유: `_publishers()`가 읽는 것은 이름뿐이고, 여기서
    필요한 것도 이름뿐이다. 비밀값을 만들어 끼우면 이 시험이 설정 모양에 묶인다.
    """

    class _Anything:
        def __getattr__(self, _name: str) -> str:
            return ""

    return tuple(run_round._publishers(_Anything()))


@pytest.fixture
def wired(
    monkeypatch: pytest.MonkeyPatch,
    database: Any,
    brake_released: None,
    tmp_path: Path,
) -> dict[str, _Posts]:
    """회차가 바깥에 닿는 자리(원장·게시·알림·쪽지)를 대역으로 바꾼다.

    쪽지 자리를 옮기는 이유: 옮기지 않으면 시험이 **사람의 홈 폴더에** 파일을 남긴다. 시험이
    기계에 흔적을 남기면, 그 흔적 때문에 다음 시험의 결과가 달라지는 날이 온다.
    """
    built = {name: _Posts(name) for name in _declared_platforms()}
    monkeypatch.setattr(run_round, "get_batch_db", lambda: database)
    monkeypatch.setattr(run_round, "_publishers", lambda _settings: built)
    monkeypatch.setattr(run_round, "_report", lambda *_args, **_kwargs: False)
    monkeypatch.setattr(run_round, "RECEIPT", tmp_path / "marketing-last-round.json")
    return built


def _run(monkeypatch: pytest.MonkeyPatch, *arguments: str) -> int:
    monkeypatch.setattr("sys.argv", ["run_round.py", *arguments])
    return run_round.main()


# --- 종료 코드 ------------------------------------------------------------------


def test_an_empty_ledger_ends_red(monkeypatch: pytest.MonkeyPatch, wired: dict) -> None:
    """쓸 공고가 없는 것은 **손댈 곳이 있는 실패**다 — 수집이 멈췄다는 뜻일 수 있다."""
    assert _run(monkeypatch, "--dry-run") == 1


def test_an_undeclared_platform_is_refused(monkeypatch: pytest.MonkeyPatch, wired: dict) -> None:
    assert _run(monkeypatch, "--platform", "mastodon") == 2


def test_a_round_that_made_text_ends_green(
    monkeypatch: pytest.MonkeyPatch, wired: dict, database: Any
) -> None:
    _store(database)

    assert _run(monkeypatch, "--dry-run", "--platform", "x") == 0
    assert wired["x"].sent == [], "시험 실행은 아무것도 올리지 않는다"


# --- 게시 여부 ------------------------------------------------------------------


def test_dry_run_makes_text_without_posting(
    monkeypatch: pytest.MonkeyPatch, wired: dict, database: Any
) -> None:
    _store(database)
    _run(monkeypatch, "--dry-run")

    assert all(not stub.sent for stub in wired.values())


def test_only_a_platform_with_keys_posts(
    monkeypatch: pytest.MonkeyPatch, database: Any, brake_released: None
) -> None:
    """**키가 들어온 곳에만 올린다.** 켜는 일이 비밀값 저장소에서 끝나야 하기 때문이다.

    선언에 사람이 켜는 칸을 두면 그 한 줄을 바꾸는 일이 배포가 된다(선언이 이미지에 실려 간다).
    그래서 스위치를 키 유무로 옮겼고, 이 시험이 그 규칙을 지킨다.
    """
    built = {
        "x": _Posts("x"),
        "threads": _Posts("threads", credentials=False),
        "instagram": _Posts("instagram", credentials=False),
        "linkedin": _Posts("linkedin", credentials=False),
    }
    monkeypatch.setattr(run_round, "get_batch_db", lambda: database)
    monkeypatch.setattr(run_round, "_publishers", lambda _settings: built)
    monkeypatch.setattr(run_round, "_report", lambda *_args, **_kwargs: False)
    _store(database)

    assert _run(monkeypatch) == 0

    assert len(built["x"].sent) == 1, "하루 한 편"
    assert not built["threads"].sent and not built["linkedin"].sent


def test_the_brake_holds_by_default(monkeypatch: pytest.MonkeyPatch, database: Any) -> None:
    """키가 다 있어도 **브레이크가 풀리기 전에는 나가지 않는다.**

    기본값이 틀렸을 때의 비용이 비대칭이다 — 꺼 둔 채 틀리면 글이 안 올라갈 뿐이지만, 켜 둔 채
    틀리면 잘못된 글이 바깥에 올라가 되돌릴 수 없다.
    """
    built = {name: _Posts(name) for name in ("threads", "instagram", "linkedin", "x")}
    monkeypatch.setattr(run_round, "get_batch_db", lambda: database)
    monkeypatch.setattr(run_round, "_publishers", lambda _settings: built)
    monkeypatch.setattr(run_round, "_report", lambda *_args, **_kwargs: False)
    monkeypatch.delenv("MARKETING_DRY_RUN", raising=False)
    get_settings.cache_clear()
    _store(database)

    assert _run(monkeypatch) == 0
    assert all(not double.sent for double in built.values())
    get_settings.cache_clear()


def test_a_past_deadline_is_never_used(
    monkeypatch: pytest.MonkeyPatch, wired: dict, database: Any
) -> None:
    """끝난 공고를 알려 주는 글은 읽는 사람에게 해롭다."""
    _store(database, days_left=-1)

    assert _run(monkeypatch, "--dry-run") == 1


# --- 월 상한 -------------------------------------------------------------------


def test_what_went_out_is_recorded(
    monkeypatch: pytest.MonkeyPatch, wired: dict, database: Any
) -> None:
    _store(database)
    _run(monkeypatch, "--platform", "x")

    written = list(database[POSTS_COLLECTION].find({}))
    # 실린 공고마다 한 줄, 한 편은 같은 열쇠로 묶인다 — 다음 날 같은 공고가 다시 실리지 않게.
    assert len(written) >= 1
    assert {row["platform"] for row in written} == {"x"}
    assert len({row["post_key"] for row in written}) == 1
    assert written[0]["month"] == month_key(datetime.now(UTC).date())


def test_a_full_month_stops_posting(
    monkeypatch: pytest.MonkeyPatch, wired: dict, database: Any
) -> None:
    """건당 돈이 나가는 곳이라, 상한을 채운 달에는 더 올리지 않는다."""
    _store(database)
    database[POSTS_COLLECTION].insert_many(
        [{"platform": "x", "month": month_key(datetime.now(UTC).date())} for _ in range(30)]
    )

    assert _run(monkeypatch, "--platform", "x") == 0, "상한은 실패가 아니다"
    assert wired["x"].sent == []


def test_last_month_does_not_count(
    monkeypatch: pytest.MonkeyPatch, wired: dict, database: Any
) -> None:
    _store(database)
    database[POSTS_COLLECTION].insert_many(
        [{"platform": "x", "month": "2001-01"} for _ in range(30)]
    )
    _run(monkeypatch, "--platform", "x")

    assert len(wired["x"].sent) == 1


# --- 선언과 구현의 짝 -----------------------------------------------------------


def test_a_platform_without_a_publisher_is_refused_before_anything_goes_out(
    monkeypatch: pytest.MonkeyPatch, database: Any
) -> None:
    """글을 만든 뒤 `KeyError`로 죽으면 앞의 플랫폼에는 이미 올라간 채 알림이 가지 않는다."""
    _store(database)
    monkeypatch.setattr(run_round, "get_batch_db", lambda: database)
    monkeypatch.setattr(run_round, "_report", lambda *_args, **_kwargs: False)
    monkeypatch.setattr(run_round, "_publishers", lambda _settings: {"x": _Posts("x")})

    assert _run(monkeypatch) == 2


# --- 꼬리말은 선언에서 온다 -----------------------------------------------------


def test_the_tail_comes_from_the_declaration(
    monkeypatch: pytest.MonkeyPatch, wired: dict, database: Any
) -> None:
    """문구가 코드에 박혀 있으면 한 줄 고치는 일이 배포가 된다 — 그 약속을 글이 지키는지 본다."""
    tails = run_round._declaration("hashtags.toml")
    _store(database)
    # 꼬리말을 다섯 개까지 받는 플랫폼에서 본다 — Threads는 선언대로 첫 하나만 싣는다.
    _run(monkeypatch, "--platform", "linkedin")

    declared = {
        tag
        for line in [*tails["hashtags"].values(), tails["default"], tails["base"]]
        for tag in line.split()
    }
    posted = [word for word in wired["linkedin"].sent[0].split() if word.startswith("#")]

    assert tails["hashtags"]["contest"].split()[0] in posted, "실린 분야의 꼬리말이 없다"
    assert set(posted) <= declared, "선언에 없는 꼬리말이 붙었다"


def test_an_unknown_category_falls_back_to_the_declared_default(
    monkeypatch: pytest.MonkeyPatch, wired: dict, database: Any
) -> None:
    """원장에는 선언에 없는 분야가 남아 있을 수 있다 — 그때 글 끝이 비면 그대로 올라간다."""
    tails = run_round._declaration("hashtags.toml")
    _store(database, category="재분류-이전-이름")
    _run(monkeypatch, "--platform", "linkedin")

    for tag in tails["default"].split():
        assert tag in wired["linkedin"].sent[0]


# --- 보고와 쪽지 -----------------------------------------------------------------


def test_a_round_that_did_nothing_sends_nothing(
    monkeypatch: pytest.MonkeyPatch, database: Any, tmp_path: Path
) -> None:
    """키가 없어 아무것도 올리지 못한 회차는 **조용하다.** 그 회차의 내용은 "오늘도 아무것도
    안 했다"뿐이고, 그것을 매일 보내면 정작 올라간 글도 묻힌다."""
    sent: list[str] = []
    monkeypatch.setattr(
        "scripts.orchestration.notifications.automation_report",
        lambda *_args, **kwargs: sent.append(str(kwargs.get("title"))) or True,
    )

    outcome = run_round._report(
        _settings_with_webhook(),
        today=date(2026, 12, 9),
        posted=[],
        broke=[],
        report=["**마케팅 회차**"],
    )

    assert outcome is False
    assert sent == []


def test_a_round_that_posted_sends_the_url_and_the_text(monkeypatch: pytest.MonkeyPatch) -> None:
    """주소만 보내면 눌러서 확인해야 하고, 내용만 보내면 올라갔는지 알 수 없다."""
    captured: dict[str, object] = {}
    monkeypatch.setattr(
        "scripts.orchestration.notifications.automation_report",
        lambda *_args, **kwargs: captured.update(kwargs) or True,
    )

    run_round._report(
        _settings_with_webhook(),
        today=date(2026, 12, 9),
        posted=[("threads", "제목", "https://threads.example/1", "올린 글 본문")],
        broke=[],
        report=["**마케팅 회차**"],
        n8n_execution_id="e9",
    )

    body = chr(10).join(str(line) for line in captured["lines"])
    assert "https://threads.example/1" in body
    assert "올린 글 본문" in str(captured["attachments"][0].text)  # type: ignore[index]


def test_the_round_leaves_a_receipt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """쪽지가 없으면 침묵 감시가 **돌았는지 아닌지**를 판단할 근거를 잃는다."""
    monkeypatch.setattr(run_round, "RECEIPT", tmp_path / "receipt.json")

    run_round._leave_receipt(
        posted=1, failed=0, today=date(2026, 12, 9), status=marketing.RAN_WITHOUT_TROUBLE
    )

    written = json.loads((tmp_path / "receipt.json").read_text(encoding="utf-8"))
    assert written["posted"] == 1
    assert written["finished_at"]
    assert written["status"] == marketing.RAN_WITHOUT_TROUBLE
    assert written["quiet_rounds"] == 0, "올린 회차는 조용한 회차가 아니다"


def test_the_receipt_carries_the_error_that_stopped_the_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """깨운 DAG는 다른 기계에서 실행되므로, 예외는 이 기록으로만 전달된다."""
    monkeypatch.setattr(run_round, "RECEIPT", tmp_path / "receipt.json")
    try:
        raise KeyError("slot")
    except KeyError as error:
        run_round._leave_receipt(
            posted=0, failed=0, today=date(2026, 12, 9), status="깨짐", error=error
        )

    written = json.loads((tmp_path / "receipt.json").read_text(encoding="utf-8"))
    assert written["error"]["exception"] == "KeyError"
    assert written["error"]["frames"][0]["file"] == "tests/unit/test_marketing_round.py"


def test_a_round_that_made_no_text_says_so_in_the_receipt(
    monkeypatch: pytest.MonkeyPatch, wired: dict, database: Any
) -> None:
    def broken(*_args: Any, **_kwargs: Any) -> str:
        raise run_round.TemplateError("틀이 깨졌다")

    monkeypatch.setattr(run_round, "compose", broken)
    _store(database)

    assert _run(monkeypatch, "--dry-run", "--platform", "x") == 1
    written = json.loads(run_round.RECEIPT.read_text(encoding="utf-8"))
    assert written["status"] != marketing.RAN_WITHOUT_TROUBLE
    assert "틀이 깨졌다" in written["problems"][0]


def test_a_receipt_that_cannot_be_written_does_not_break_the_round(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """쪽지를 못 남겼다고 올라간 글을 되돌릴 수는 없다 — 그 실패는 회차를 깨뜨리지 않는다."""
    blocked = tmp_path / "nope" / "receipt.json"
    monkeypatch.setattr(run_round, "RECEIPT", blocked)
    monkeypatch.setattr(
        pathlib.Path, "mkdir", lambda *_a, **_k: (_ for _ in ()).throw(OSError("막혔다"))
    )

    run_round._leave_receipt(posted=0, failed=0, today=date(2026, 12, 9), status="돌았다")


def _settings_with_webhook():
    """알림 주소만 들어 있는 설정. 한 자리로 모았다는 사실을 함께 지킨다."""
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        automation_webhook_url="https://discord.example/api/webhooks/1/abc",
    )


def test_idle_rounds_are_counted_so_a_quiet_system_is_not_green_forever(tmp_path, monkeypatch):
    """`posted: 0`이 매일 찍히는 상태가 영원히 초록이었다 — 브레이크가 걸려 있거나 키가
    하나도 없거나 쓸 공고가 없는 날들이 그렇게 보인다. 날짜를 거슬러 볼 수 있는 자리가
    없으므로(쪽지 한 장이 전부다) **쓰는 쪽이 센다.**
    """
    receipt = tmp_path / "receipt.json"
    monkeypatch.setattr(run_round, "RECEIPT", receipt)

    for _round in range(3):
        run_round._leave_receipt(
            posted=0, failed=0, today=date(2026, 12, 9), status="키가 아직 없다"
        )

    assert json.loads(receipt.read_text(encoding="utf-8"))["quiet_rounds"] == 3

    run_round._leave_receipt(
        posted=1, failed=0, today=date(2026, 12, 9), status=marketing.RAN_WITHOUT_TROUBLE
    )

    assert json.loads(receipt.read_text(encoding="utf-8"))["quiet_rounds"] == 0, (
        "한 편이 올라간 회차가 셈을 0으로 돌려야 한다 — 그러지 않으면 셈이 영원히 자란다"
    )


# --- 하루 한 편 · 카드뉴스 · 원장 읽기 -------------------------------------------


def test_a_platform_posts_once_a_day(
    monkeypatch: pytest.MonkeyPatch, wired: dict, database: Any
) -> None:
    """수집은 하루 두 번 돈다. 낮 회차가 올렸으면 저녁 회차는 쉰다."""
    _store(database, count=12)

    _run(monkeypatch, "--platform", "threads")
    _run(monkeypatch, "--platform", "threads")

    assert len(wired["threads"].sent) == 1


def test_one_post_carries_several_items(
    monkeypatch: pytest.MonkeyPatch, wired: dict, database: Any
) -> None:
    _store(database)
    _run(monkeypatch, "--platform", "threads")

    assert len(wired["threads"].sent) == 1
    assert database[POSTS_COLLECTION].count_documents({"platform": "threads"}) >= 5
    assert wired["threads"].replies[0], "원문 주소를 댓글로 잇지 않았다"


def test_a_picture_platform_gets_the_whole_deck(
    monkeypatch: pytest.MonkeyPatch, wired: dict, database: Any
) -> None:
    from src.core.ports.marketing_card import Deck

    class _Deck:
        def deck_for(self, request):
            return Deck(
                urls=tuple(f"https://cards.test/{i}.png" for i in range(len(request.slides) + 2))
            )

    monkeypatch.setattr(run_round, "cards_from", lambda _declared: _Deck())
    _store(database)
    _run(monkeypatch, "--platform", "instagram")

    assert len(wired["instagram"].pictures[0]) >= 7, "표지·공고·마무리가 한 벌로 가지 않았다"


def test_every_post_and_deck_carry_the_site_link(
    monkeypatch: pytest.MonkeyPatch, wired: dict, database: Any
) -> None:
    """**올라가는 글과 카드 모두** 서비스 주소를 싣는다 — 설정의 값 그대로.

    회차를 끝까지 돌려 본다. 글을 만드는 함수만 보면, 회차가 그 함수에 주소를 넘기지 않는
    배선 실수를 잡지 못한다.
    """
    from src.core.ports.marketing_card import Deck

    asked: list[Any] = []

    class _Deck:
        def deck_for(self, request):
            asked.append(request)
            return Deck(urls=("https://cards.test/1.png",))

    monkeypatch.setenv("MARKETING_SITE_URL", "https://site.example.test")
    get_settings.cache_clear()
    monkeypatch.setattr(run_round, "cards_from", lambda _declared: _Deck())
    _store(database)
    _run(monkeypatch, "--platform", "threads")
    _run(monkeypatch, "--platform", "instagram")

    for name in ("threads", "instagram"):
        assert wired[name].sent, f"{name}에 올라간 글이 없다"
        assert "https://site.example.test" in wired[name].sent[0], f"{name} 글에 주소가 없다"
    assert asked and all(one.site_url == "https://site.example.test" for one in asked)
    assert all(one.tagline for one in asked), "카드에 서비스 소개가 넘어가지 않았다"


def test_an_empty_site_link_posts_nothing(
    monkeypatch: pytest.MonkeyPatch, wired: dict, database: Any
) -> None:
    """주소가 비면 글을 만들지 않는다 — 주소 없는 게시물이 조용히 나가지 않는다."""
    monkeypatch.setenv("MARKETING_SITE_URL", "")
    get_settings.cache_clear()
    _store(database)
    _run(monkeypatch, "--platform", "threads")

    assert wired["threads"].sent == []


def test_no_deck_means_no_instagram_post(
    monkeypatch: pytest.MonkeyPatch, wired: dict, database: Any
) -> None:
    """그림이 없으면 올라가지 않는 플랫폼은 그날 건너뛴다(실패로 올리지 않는다)."""
    from src.core.ports.marketing_card import Deck

    class _NoDeck:
        def deck_for(self, request):
            return Deck(reason="글꼴이 없다")

    monkeypatch.setattr(run_round, "cards_from", lambda _declared: _NoDeck())
    _store(database)

    assert _run(monkeypatch, "--platform", "instagram") == 0
    assert wired["instagram"].sent == []


def test_too_few_items_skip_the_day_without_failing(
    monkeypatch: pytest.MonkeyPatch, wired: dict, database: Any
) -> None:
    _store(database, count=2)

    assert _run(monkeypatch, "--platform", "threads") == 0
    assert wired["threads"].sent == []


def test_items_only_for_teenagers_are_not_read() -> None:
    raw = {
        "opportunity_id": "a",
        "title": "청소년 캠프 모집",
        "detail_url": "https://example.invalid/a",
        "period_end": "2099-01-01",
        "eligibility_rule": {"manual_checks": ["청소년"]},
    }

    assert run_round._item_from(raw, today=date(2026, 12, 20)) is None


def test_a_listing_address_loses_its_listing_parameters() -> None:
    link = "https://www.all-con.co.kr/view/contest/1?page=1&sortname=cl_order&sortorder=asc&t=1&ct=&sc="

    assert run_round._tidy_link(link) == "https://www.all-con.co.kr/view/contest/1?t=1"
    assert run_round._tidy_link("https://example.invalid/a") == "https://example.invalid/a"


def test_a_degraded_round_is_reported_even_when_nothing_was_posted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent: list[Any] = []
    monkeypatch.setattr(
        run_round.notifications, "automation_report", lambda *_a, **k: sent.append(k) or True
    )

    assert run_round._report(
        run_round.get_settings(),
        today=run_round.date(2026, 12, 16),
        posted=[],
        broke=[],
        troubles=["`x` 요약 모델 호출 실패(HTTPError 404)"],
        report=[],
    )
    assert sent[0]["severity"] is run_round.notifications.Severity.WARNING
    assert any("404" in line for line in sent[0]["lines"])


def test_an_old_single_item_post_does_not_count_as_todays_digest(
    monkeypatch: pytest.MonkeyPatch, wired: dict, database: Any
) -> None:
    """공고 한 건짜리 예전 게시물은 그날의 모음이 아니다 — 그것 때문에 모음이 하루 밀리지 않는다."""
    database[POSTS_COLLECTION].insert_one(
        {"platform": "threads", "posted_at": datetime.now(UTC), "item_id": "old:1"}
    )
    _store(database)

    _run(monkeypatch, "--platform", "threads")

    assert len(wired["threads"].sent) == 1


@pytest.mark.parametrize("empty", ["기타", " 없음 ", "-"])
def test_an_empty_benefit_is_left_out(empty: str) -> None:
    raw = {
        "opportunity_id": "a",
        "title": "공모전 모집",
        "detail_url": "https://example.invalid/a",
        "period_end": "2027-01-10",
        "benefits": [{"type": "상금", "amount": empty}],
    }

    assert run_round._item_from(raw, today=date(2026, 12, 20)).benefit == ""


def test_a_story_goes_out_in_a_later_round_and_does_not_block_the_digest(
    monkeypatch: pytest.MonkeyPatch, wired: dict, database: Any
) -> None:
    """아침 회차는 공고 모음을, 저녁 회차는 때가 된 이야기를 올린다."""
    from src.core.ports.marketing_card import Deck

    class _Stories:
        def story_for(self, request):
            return Deck(urls=("https://cards.test/1.png",))

    monkeypatch.setattr(run_round, "story_cards_from", lambda *_a, **_k: _Stories())
    _store(database)
    _run(monkeypatch, "--platform", "threads")
    assert len(wired["threads"].sent) == 1, "모음을 올린 직후에는 이야기를 올리지 않는다"

    posts = database[POSTS_COLLECTION]
    posts.update_many({}, {"$set": {"posted_at": datetime.now(UTC) - timedelta(days=1)}})
    posts.update_many({}, {"$set": {"kind": "old"}})
    monkeypatch.setattr(run_round, "_posted_today", lambda *_a, **_k: True)
    assert _run(monkeypatch, "--platform", "threads") == 0
    assert "utm_campaign=story-" in wired["threads"].sent[-1]
    assert posts.count_documents({"kind": "story"}) == 1


def test_a_story_is_not_todays_digest(database: Any) -> None:
    now = datetime.now(UTC)
    database[POSTS_COLLECTION].insert_one(
        {"platform": "threads", "posted_at": now, "post_key": "s", "kind": "story"}
    )
    assert not run_round._posted_today(database, "threads", today=now.date())


def test_a_broken_story_does_not_break_the_round(
    monkeypatch: pytest.MonkeyPatch, wired: dict, database: Any
) -> None:
    """회차가 깨지면 재시도가 돌고, 이미 올린 공고 모음까지 고장으로 보고된다."""

    def broken(*_args: Any, **_kwargs: Any) -> None:
        raise ValueError("틀린 선언")

    monkeypatch.setattr(run_round, "stories_from", broken)
    _store(database)
    assert _run(monkeypatch, "--platform", "threads") == 0
    assert len(wired["threads"].sent) == 1


@pytest.mark.parametrize("name", ["journal.toml", "hashtags.toml", "cards.toml"])
def test_a_broken_declaration_stops_the_round_before_anything_is_posted(
    monkeypatch: pytest.MonkeyPatch, wired: dict, database: Any, name: str
) -> None:
    """게시한 뒤에 깨지면 보고 없이 끝나고 회차가 다시 돌아 같은 글을 또 올릴 수 있다."""
    read = run_round._declaration

    def broken(asked: str) -> dict[str, Any]:
        if asked == name:
            raise ValueError(name)
        return read(asked)

    monkeypatch.setattr(run_round, "_declaration", broken)
    _store(database)
    with pytest.raises(ValueError, match=name):
        _run(monkeypatch, "--platform", "threads")
    assert wired["threads"].sent == []
