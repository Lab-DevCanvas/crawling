"""회차 진입점의 **판정**을 고정한다 — 무엇을 올리고, 무엇을 세고, 어떤 코드로 끝나는가.

이 파일이 생긴 이유: `scripts/marketing/run_round.py`에는 시험이 하나도 없었는데 회차의 판정이
전부 거기 있었다. 그중 둘은 틀리면 **매일 초록인데 아무 글도 나가지 않는** 상태가 된다 — 이
저장소가 반복해 당한 부류라, 종료 코드 0/1/2를 글자로 묶어 둔다.

모델은 부르지 않는다(비밀값이 없으면 `None`이고, 그때도 앞 두 자리는 살아 있어야 한다).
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
        #: 그림 자리로 무엇이 넘어왔는가. 한 플랫폼(Instagram)만 그림이 있어야 올라가므로,
        #: 나머지는 빈 글자를 받고 버린다 — 그 사실을 볼 수 있어야 한다.
        self.pictures: list[str] = []
        self._credentials = credentials

    def has_credentials(self) -> bool:
        return self._credentials

    def publish(self, text: str, *, image_url: str = "") -> PublishResult:
        self.sent.append(text)
        self.pictures.append(image_url)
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

    assert len(built["x"].sent) == 1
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

    monkeypatch.setattr(run_round, "render", broken)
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


# --- 요약 한 줄 -----------------------------------------------------------------


def test_a_failing_model_never_puts_the_whole_notice_into_the_post() -> None:
    """모델이 실패해도 글은 나가되, 공고 전문이 아니라 짧은 앞부분이어야 하고 실패가 적혀야 한다."""
    long = "대학생 누구나 참가할 수 있는 환경 공모전이다. " + "세부 안내를 길게 적는다 " * 200
    troubles: list[str] = []

    class _Notice:
        title = "환경 공모전"
        summary = long

    def refuse(_prompt: str) -> str:
        raise RuntimeError("없는 모델")

    line = run_round._summary_line(_Notice(), model=refuse, platform="threads", troubles=troubles)

    assert line and len(line) <= 140
    assert troubles and "threads" in troubles[0]
    # 요청 내용이 섞일 수 있는 본문은 싣지 않는다.
    assert "없는 모델" not in troubles[0]


def test_a_working_model_leaves_no_trouble() -> None:
    class _Notice:
        title = "환경 공모전"
        summary = "원문"

    troubles: list[str] = []
    line = run_round._summary_line(
        _Notice(),
        model=lambda _p: "대학생 환경 공모전, 상금 백만 원.",
        platform="x",
        troubles=troubles,
    )

    assert line == "대학생 환경 공모전, 상금 백만 원."
    assert troubles == []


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
