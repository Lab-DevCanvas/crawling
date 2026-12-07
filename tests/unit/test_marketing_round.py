"""회차 진입점의 **판정**을 고정한다 — 무엇을 올리고, 무엇을 세고, 어떤 코드로 끝나는가.

이 파일이 생긴 이유: `scripts/marketing/run_round.py`에는 시험이 하나도 없었는데 회차의 판정이
전부 거기 있었다. 그중 둘은 틀리면 **매일 초록인데 아무 글도 나가지 않는** 상태가 된다 — 이
저장소가 반복해 당한 부류라, 종료 코드 0/1/2를 글자로 묶어 둔다.

모델은 부르지 않는다(비밀값이 없으면 `None`이고, 그때도 앞 두 자리는 살아 있어야 한다).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import mongomock
import pytest

from scripts.marketing import run_round
from src.core.ports.marketing_publisher import PublishResult
from src.core.services.marketing.limits import POSTS_COLLECTION, month_key


class _Posts:
    """올리기만 하는 대역. 네트워크를 쓰지 않는다."""

    def __init__(self, platform: str) -> None:
        self.platform = platform
        self.sent: list[str] = []

    def publish(self, text: str) -> PublishResult:
        self.sent.append(text)
        return PublishResult(
            platform=self.platform, posted=True, url=f"https://example.invalid/{len(self.sent)}"
        )


@pytest.fixture
def database() -> Any:
    return mongomock.MongoClient()["taco"]


def _store(
    database: Any, *, days_left: int | None = 20, fresh: bool = True, category: str = "contest"
) -> None:
    """원장에 공고 한 건을 둔다. 회차가 보는 필드만 채운다."""
    now = datetime.now(UTC)
    end = "" if days_left is None else (now + timedelta(days=days_left)).date().isoformat()
    database["common_activities"].insert_one(
        {
            "opportunity_id": "op-1",
            "title": "공모전 하나",
            "summary": "요약 한 줄",
            "detail_url": "https://example.invalid/op-1",
            "category": category,
            "period_end": end,
            "last_seen_at": now,
            "first_collected_at": now if fresh else now - timedelta(days=9),
        }
    )


@pytest.fixture
def wired(monkeypatch: pytest.MonkeyPatch, database: Any) -> dict[str, _Posts]:
    """회차가 바깥에 닿는 두 자리(원장·게시)를 대역으로 바꾼다."""
    built = {name: _Posts(name) for name in ("threads", "instagram", "linkedin", "x")}
    monkeypatch.setattr(run_round, "get_batch_db", lambda: database)
    monkeypatch.setattr(run_round, "_publishers", lambda _settings: built)
    monkeypatch.setattr(run_round, "_notify", lambda *_args, **_kwargs: None)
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


def test_only_a_ready_platform_posts(
    monkeypatch: pytest.MonkeyPatch, wired: dict, database: Any
) -> None:
    """선언이 아직 켜지 않은 곳에는 올리지 않는다 — 앱 심사를 기다리는 것이 지금의 정상이다."""
    _store(database)
    assert _run(monkeypatch) == 0

    assert len(wired["x"].sent) == 1
    assert not wired["threads"].sent and not wired["linkedin"].sent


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
    assert len(written) == 1
    assert written[0]["platform"] == "x"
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
    monkeypatch.setattr(run_round, "_notify", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(run_round, "_publishers", lambda _settings: {"x": _Posts("x")})

    assert _run(monkeypatch) == 2


# --- 꼬리말은 선언에서 온다 -----------------------------------------------------


def test_the_tail_comes_from_the_declaration(
    monkeypatch: pytest.MonkeyPatch, wired: dict, database: Any
) -> None:
    """문구가 코드에 박혀 있으면 한 줄 고치는 일이 배포가 된다 — 그 약속을 글이 지키는지 본다."""
    tails = run_round._declaration("hashtags.toml")
    _store(database)
    _run(monkeypatch, "--platform", "x")

    assert tails["hashtags"]["contest"] in wired["x"].sent[0]


def test_an_unknown_category_falls_back_to_the_declared_default(
    monkeypatch: pytest.MonkeyPatch, wired: dict, database: Any
) -> None:
    """원장에는 선언에 없는 분야가 남아 있을 수 있다 — 그때 글 끝이 비면 그대로 올라간다."""
    tails = run_round._declaration("hashtags.toml")
    _store(database, category="재분류-이전-이름")
    _run(monkeypatch, "--platform", "x")

    assert tails["default"] in wired["x"].sent[0]
