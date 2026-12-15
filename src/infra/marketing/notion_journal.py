"""하루치 기록을 **Notion 표에 남기는** 구현.

이 파일만 Notion을 안다 — 부르는 주소, 속성의 모양, 줄을 찾는 법. 도메인은 `RoundEntry` 하나만
넘긴다(`src/core/ports/marketing_journal.py`).

## 같은 날을 두 번 받으면

**줄은 덮고, 글 전문은 덧붙인다.** 회차는 하루에 두 번 깨어나므로 둘 다 필요하다 — 줄의 숫자와
처지는 그날의 최신이어야 하고(덮는다), 오전에 올린 글과 오후에 올린 글은 둘 다 남아야 한다
(덧붙인다). 덧붙이는 쪽에 회차 주소를 머리글로 달아, 같은 회차가 재시도로 두 번 적히면 사람이
알아볼 수 있게 한다.

## 왜 부르는 자리를 주입받는가

시험이 네트워크를 타지 않게 하기 위함이다. 이 어댑터가 고장 나는 방식은 대부분 **보내는 모양이
틀린 것**이지 네트워크가 아니다 — 그 모양을 시험이 보려면 보낸 것을 받아 볼 자리가 있어야 한다.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Final

from src.core.ports.marketing_journal import JournalResult, PlatformEntry, RoundEntry
from src.core.services.marketing.journal import round_state

API_ROOT: Final = "https://api.notion.com/v1"
#: 이 날짜를 고정해 두는 이유: Notion은 판마다 응답의 모양을 바꾼다. 비워 두면 **계정이 어느
#: 판을 쓰느냐에 따라** 같은 코드가 다르게 동작한다.
API_VERSION: Final = "2022-06-28"
TIMEOUT_SECONDS: Final = 20
#: 한 칸에 넣는 글자의 상한. Notion의 한 조각 상한이 2000자라, 넘기면 통째로 거절된다.
CELL_LIMIT: Final = 1800
#: 한 덩이에 넣는 글 전문의 상한. 긴 글은 여러 덩이로 쪼갠다.
BLOCK_LIMIT: Final = 1800

#: (method, path, payload) → (status, body)
Transport = Callable[[str, str, dict[str, Any] | None], tuple[int, dict[str, Any]]]


def _http(token: str) -> Transport:
    """진짜로 Notion을 부르는 자리."""

    def call(method: str, path: str, payload: dict[str, Any] | None) -> tuple[int, dict[str, Any]]:
        request = urllib.request.Request(  # noqa: S310
            API_ROOT + path,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={
                "Authorization": f"Bearer {token}",
                "Notion-Version": API_VERSION,
                "Content-Type": "application/json",
            },
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", "replace")
            try:
                return error.code, json.loads(body)
            except ValueError:
                return error.code, {"message": body[:300]}

    return call


def _text(value: str, *, link: str = "") -> list[dict[str, Any]]:
    """Notion이 읽는 글자 조각. 빈 글자는 **빈 목록**이어야 한다(빈 조각은 거절된다)."""
    if not value:
        return []
    content = value[:CELL_LIMIT]
    text: dict[str, Any] = {"content": content}
    if link:
        text["link"] = {"url": link}
    return [{"type": "text", "text": text}]


def _cell(entry: PlatformEntry) -> list[dict[str, Any]]:
    """칸 하나에 들어가는 글자.

    처지를 앞에 두는 이유: 표를 훑을 때 사람이 먼저 보는 것이 "올라갔나"이지 제목이 아니다.
    주소가 있으면 그 글자에 링크를 건다 — 칸을 눌러 바로 글로 갈 수 있다.
    """
    tail = entry.title or entry.reason
    return _text(f"{entry.state} · {tail}" if tail else entry.state, link=entry.url)


def _chunks(text: str) -> list[str]:
    """긴 글을 덩이 상한에 맞게 쪼갠다."""
    return [text[at : at + BLOCK_LIMIT] for at in range(0, len(text), BLOCK_LIMIT)] or [""]


@dataclass(frozen=True)
class NotionJournal:
    """Notion 표 한 장에 하루치를 남긴다."""

    database_id: str
    #: 코드가 아는 자리 → 노션 열 이름. 선언(`marketing/journal.toml`)이 소유한다.
    properties: Mapping[str, str]
    #: 플랫폼 이름 → 노션 열 이름.
    columns: Mapping[str, str]
    transport: Transport = field(default_factory=lambda: _http(""))

    def record(self, entry: RoundEntry) -> JournalResult:
        """하루치를 남긴다. **실패해도 예외를 올리지 않는다.**"""
        try:
            found = self._find(entry.day.isoformat())
            if found:
                return self._update(found, entry)
            return self._create(entry)
        except Exception as error:  # noqa: BLE001
            return JournalResult(recorded=False, reason=f"{type(error).__name__}: {error}")

    def _find(self, day: str) -> str:
        """그날 줄이 이미 있으면 그 식별자."""
        status, body = self.transport(
            "POST",
            f"/databases/{self.database_id}/query",
            {
                "filter": {"property": self.properties["day"], "date": {"equals": day}},
                "page_size": 1,
            },
        )
        if status != 200:
            raise RuntimeError(f"줄을 찾지 못했다(HTTP {status}): {_message(body)}")
        results = body.get("results") or []
        return str(results[0]["id"]) if results else ""

    def _properties(self, entry: RoundEntry) -> dict[str, Any]:
        day = entry.day.isoformat()
        names = self.properties
        built: dict[str, Any] = {
            names["title"]: {"title": _text(day)},
            names["day"]: {"date": {"start": day}},
            names["state"]: {"select": {"name": round_state(entry.platforms)}},
            names["posted_count"]: {"number": entry.posted_count},
            names["trace"]: {"url": entry.trace_url or None},
        }
        for platform in entry.platforms:
            column = self.columns.get(platform.platform)
            # 열이 없는 플랫폼은 **칸 없이** 지나간다. 여기서 멈추면 열 하나를 빠뜨린 날
            # 기록 전체가 사라지는데, 그 글은 이미 바깥에 올라간 뒤다.
            if column:
                built[column] = {"rich_text": _cell(platform)}
        return built

    def _children(self, entry: RoundEntry) -> list[dict[str, Any]]:
        """줄을 열면 보이는 것 — 플랫폼마다 **올라간 글 그대로.**"""
        blocks: list[dict[str, Any]] = [
            {
                "object": "block",
                "type": "heading_3",
                "heading_3": {
                    "rich_text": _text(
                        f"{entry.day.isoformat()} 회차 · 올림 {entry.posted_count}건",
                        link=entry.trace_url,
                    )
                },
            }
        ]
        for platform in entry.platforms:
            label = f"{platform.platform} — {platform.state}"
            detail = platform.url or platform.reason
            blocks.append(
                {
                    "object": "block",
                    "type": "heading_3",
                    "heading_3": {"rich_text": _text(label, link=platform.url)},
                }
            )
            if detail and not platform.url:
                blocks.append(_paragraph(detail))
            if platform.item_id:
                blocks.append(_paragraph(f"공고: {platform.item_id}"))
            for chunk in _chunks(platform.body) if platform.body else []:
                blocks.append(_quote(chunk))
        return blocks

    def _create(self, entry: RoundEntry) -> JournalResult:
        status, body = self.transport(
            "POST",
            "/pages",
            {
                "parent": {"database_id": self.database_id},
                "properties": self._properties(entry),
                "children": self._children(entry),
            },
        )
        if status != 200:
            return JournalResult(recorded=False, reason=f"HTTP {status}: {_message(body)}")
        return JournalResult(recorded=True, url=str(body.get("url", "")))

    def _update(self, page_id: str, entry: RoundEntry) -> JournalResult:
        status, body = self.transport(
            "PATCH", f"/pages/{page_id}", {"properties": self._properties(entry)}
        )
        if status != 200:
            return JournalResult(recorded=False, reason=f"HTTP {status}: {_message(body)}")
        appended, appended_body = self.transport(
            "PATCH", f"/blocks/{page_id}/children", {"children": self._children(entry)}
        )
        if appended != 200:
            # 줄은 고쳐졌고 전문만 못 붙었다. **남긴 것으로 세지 않는다** — 반쪽 기록을
            # 성공이라 말하면 사람이 전문을 찾다가 없는 것을 발견한다.
            return JournalResult(
                recorded=False,
                url=str(body.get("url", "")),
                reason=f"줄은 고쳤으나 글 전문을 붙이지 못했다(HTTP {appended}): "
                f"{_message(appended_body)}",
            )
        return JournalResult(recorded=True, url=str(body.get("url", "")))


def _paragraph(value: str) -> dict[str, Any]:
    return {"object": "block", "type": "paragraph", "paragraph": {"rich_text": _text(value)}}


def _quote(value: str) -> dict[str, Any]:
    return {"object": "block", "type": "quote", "quote": {"rich_text": _text(value)}}


def _message(body: Mapping[str, Any]) -> str:
    """Notion이 돌려준 거절 사유. **토큰은 응답에 실리지 않는다.**"""
    return str(body.get("message") or body.get("code") or body)[:200]


@dataclass(frozen=True)
class DisabledJournal:
    """일지가 꺼져 있을 때. **조용히 성공하지 않는다.**

    조용히 성공하면 "노션에 안 남네"를 사람이 표를 열어 보고서야 알게 된다. 값이 없다는 사실을
    결과에 담아 회차 보고가 한 줄로 말하게 한다.
    """

    reason: str = "일지 설정이 없다(NOTION_TOKEN 또는 표 식별자)"

    def record(self, entry: RoundEntry) -> JournalResult:  # noqa: ARG002
        return JournalResult(recorded=False, reason=self.reason)


def journal_from(
    *, token: str, database_id: str, properties: Mapping[str, str], columns: Mapping[str, str]
) -> NotionJournal | DisabledJournal:
    """설정이 갖춰졌으면 진짜 일지를, 아니면 꺼진 일지를 준다. **조립은 여기서만 한다.**"""
    if not (token and database_id):
        return DisabledJournal()
    return NotionJournal(
        database_id=database_id,
        properties=properties,
        columns=columns,
        transport=_http(token),
    )
