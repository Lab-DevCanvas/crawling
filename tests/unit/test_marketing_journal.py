"""일지가 **그날 무엇이 있었는지 말하는지** 본다.

이 시험이 지키는 것은 둘이다. 하나는 올리지 않은 날이 일지에서 사라지지 않는 것 — 사라지면
"조용히 멈춘 날"과 "아무 일 없던 날"이 같은 모양이 된다. 다른 하나는 기록이 실패해도 **회차가
죽지 않는 것** — 일지는 글이 이미 바깥에 올라간 뒤에 쓴다.
"""

from __future__ import annotations

import tomllib
from datetime import date
from pathlib import Path
from typing import Any

from src.core.ports.marketing_journal import (
    DRY_RUN,
    NO_CREDENTIALS,
    POSTED,
    SKIPPED,
    TRIED_AND_FAILED,
    PlatformEntry,
    RoundEntry,
)
from src.core.ports.marketing_publisher import SKIP_PREFIX, PublishResult
from src.core.services.marketing.journal import PARTIAL, entry_for, round_state
from src.infra.marketing.notion_journal import DisabledJournal, NotionJournal, journal_from

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
DECLARATION = CRAWLING_ROOT / "marketing" / "journal.toml"

PROPERTIES = {
    "title": "날짜",
    "day": "일자",
    "state": "상태",
    "posted_count": "올린 수",
    "trace": "회차 추적",
}
COLUMNS = {"x": "X", "threads": "Threads"}


class _Transport:
    """부른 것을 받아 두는 자리. 응답은 미리 쥐여 준다."""

    def __init__(self, *answers: tuple[int, dict[str, Any]]) -> None:
        self.answers = list(answers)
        self.calls: list[tuple[str, str, dict[str, Any] | None]] = []

    def __call__(
        self, method: str, path: str, payload: dict[str, Any] | None
    ) -> tuple[int, dict[str, Any]]:
        self.calls.append((method, path, payload))
        return self.answers.pop(0) if self.answers else (200, {})


def _journal(transport: _Transport) -> NotionJournal:
    return NotionJournal(
        database_id="db-1", properties=PROPERTIES, columns=COLUMNS, transport=transport
    )


def _entry(**kwargs: Any) -> RoundEntry:
    return RoundEntry(day=date(2026, 12, 15), **kwargs)


class TestWhatTheStateSays:
    def test_a_dry_run_is_not_reported_as_a_missing_key(self):
        """브레이크가 걸린 날은 **시험 실행**이지 접속 값 없음이 아니다.

        둘을 섞으면 브레이크를 푸는 날 "값이 없다"가 갑자기 "실패"로 바뀌어, 바뀐 것이
        브레이크인지 값인지 알 수 없다.
        """
        entry = entry_for("x", result=None, dry_run=True, has_credentials=False)
        assert entry.state == DRY_RUN

    def test_a_missing_key_is_not_a_failure(self):
        entry = entry_for("x", result=None, dry_run=False, has_credentials=False)
        assert entry.state == NO_CREDENTIALS

    def test_a_skip_from_the_platform_stays_a_skip(self):
        result = PublishResult(platform="x", posted=False, reason=f"{SKIP_PREFIX}: 이미지가 없다")
        entry = entry_for("x", result=result, dry_run=False, has_credentials=True)
        assert entry.state == SKIPPED

    def test_a_real_failure_is_a_failure(self):
        result = PublishResult(platform="x", posted=False, reason="HTTP 401")
        entry = entry_for("x", result=result, dry_run=False, has_credentials=True)
        assert entry.state == TRIED_AND_FAILED
        assert entry.reason == "HTTP 401"

    def test_the_posted_entry_carries_the_url(self):
        result = PublishResult(platform="x", posted=True, url="https://x.com/i/status/1")
        entry = entry_for("x", result=result, dry_run=False, has_credentials=True)
        assert entry.state == POSTED
        assert entry.url == "https://x.com/i/status/1"


class TestWhatTheRowSays:
    def test_a_day_with_both_is_marked_partial(self):
        """올림과 실패가 섞인 날을 가리지 않는다 — 사람이 표에서 찾는 것이 그 날이다."""
        rows = (
            PlatformEntry(platform="x", state=POSTED),
            PlatformEntry(platform="threads", state=TRIED_AND_FAILED),
        )
        assert round_state(rows) == PARTIAL

    def test_a_dry_run_day_is_not_a_skip(self):
        rows = (PlatformEntry(platform="x", state=DRY_RUN),)
        assert round_state(rows) == DRY_RUN

    def test_a_day_with_nothing_is_a_skip(self):
        assert round_state(()) == SKIPPED


class TestWhatGetsSentToNotion:
    def test_a_new_day_creates_a_row_with_the_body(self):
        transport = _Transport((200, {"results": []}), (200, {"url": "https://notion/1"}))
        written = _journal(transport).record(
            _entry(
                platforms=(
                    PlatformEntry(
                        platform="x", state=POSTED, title="공모전", url="https://x/1", body="본문"
                    ),
                )
            )
        )
        assert written.recorded
        assert written.url == "https://notion/1"
        method, path, payload = transport.calls[1]
        assert (method, path) == ("POST", "/pages")
        assert payload is not None
        assert payload["properties"]["일자"]["date"]["start"] == "2026-12-15"
        assert payload["properties"]["올린 수"]["number"] == 1
        # 올린 글이 **전문 그대로** 줄 안쪽에 들어간다.
        assert "본문" in str(payload["children"])

    def test_the_same_day_is_overwritten_not_duplicated(self):
        """회차는 하루에 두 번 깨어난다. 받을 때마다 줄을 만들면 그날을 한눈에 못 본다."""
        transport = _Transport(
            (200, {"results": [{"id": "page-1"}]}),
            (200, {"url": "https://notion/1"}),
            (200, {}),
        )
        written = _journal(transport).record(
            _entry(platforms=(PlatformEntry(platform="x", state=POSTED, body="본문"),))
        )
        assert written.recorded
        methods = [(method, path) for method, path, _ in transport.calls]
        assert ("PATCH", "/pages/page-1") in methods
        # 글 전문은 덮지 않고 **덧붙인다** — 오전 글과 오후 글이 둘 다 남아야 한다.
        assert ("PATCH", "/blocks/page-1/children") in methods

    def test_a_platform_without_a_column_does_not_lose_the_record(self):
        """열을 빠뜨린 날 기록 전체가 사라지면, 그 글은 이미 바깥에 올라간 뒤다."""
        transport = _Transport((200, {"results": []}), (200, {"url": "https://notion/1"}))
        written = _journal(transport).record(
            _entry(platforms=(PlatformEntry(platform="instagram", state=POSTED, body="본문"),))
        )
        assert written.recorded
        _, _, payload = transport.calls[1]
        assert payload is not None
        assert "Instagram" not in payload["properties"]
        assert "본문" in str(payload["children"])

    def test_a_refusal_comes_back_as_a_value_not_an_exception(self):
        transport = _Transport((200, {"results": []}), (400, {"message": "열 이름이 다르다"}))
        written = _journal(transport).record(
            _entry(platforms=(PlatformEntry(platform="x", state=POSTED),))
        )
        assert not written.recorded
        assert "열 이름이 다르다" in written.reason

    def test_a_half_written_row_is_not_called_recorded(self):
        """줄은 고쳤는데 전문을 못 붙인 것을 성공이라 말하면, 사람이 없는 전문을 찾게 된다."""
        transport = _Transport(
            (200, {"results": [{"id": "page-1"}]}),
            (200, {"url": "https://notion/1"}),
            (502, {"message": "잠시 뒤에"}),
        )
        written = _journal(transport).record(
            _entry(platforms=(PlatformEntry(platform="x", state=POSTED, body="본문"),))
        )
        assert not written.recorded
        assert "글 전문" in written.reason


class TestWhenTheJournalIsOff:
    def test_no_token_means_a_disabled_journal(self):
        journal = journal_from(token="", database_id="db-1", properties=PROPERTIES, columns=COLUMNS)
        assert isinstance(journal, DisabledJournal)

    def test_a_disabled_journal_does_not_pretend_to_succeed(self):
        """조용히 성공하면 '노션에 안 남네'를 표를 열어 보고서야 알게 된다."""
        written = DisabledJournal().record(_entry())
        assert not written.recorded
        assert written.reason


class TestTheDeclaration:
    def test_the_declaration_names_every_place_the_code_reads(self):
        """선언에 자리가 빠지면 회차가 글을 올린 **뒤에** 기록에서만 죽는다."""
        declared = tomllib.loads(DECLARATION.read_text(encoding="utf-8"))
        assert set(PROPERTIES) <= set(declared["properties"])
        assert declared["database"]["id"]

    def test_every_declared_platform_has_a_column(self):
        declared = tomllib.loads(DECLARATION.read_text(encoding="utf-8"))
        platforms = tomllib.loads(
            (CRAWLING_ROOT / "marketing" / "platforms.toml").read_text(encoding="utf-8")
        )["platforms"]
        missing = set(platforms) - set(declared["columns"])
        assert not missing, f"노션에 칸이 없는 플랫폼: {missing}"
