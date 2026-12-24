"""문서의 플랫폼 표가 **선언과 같은 것을 말하는지** 본다.

왜 이 시험이 있는가: 팀과 공유하는 문서가 "지금 어디에 올릴 수 있나"를 표로 들고 있다. 그 표는
`marketing/platforms.toml`을 따라 적은 것이라, 선언을 고치고 표를 두고 가면 **읽는 사람이 틀린
상태를 사실로 받아들인다** — 심사가 끝나 발행이 켜졌는데 문서는 여전히 "대기"라고 말하거나, 그
반대가 된다. 둘 중 어느 쪽도 아무것도 실패시키지 않는다.

표를 두지 않고 선언만 가리키는 쪽이 간단하지만, 이 표는 **플랫폼 심사 상태를 사람에게 알리는
자리**라 한눈에 보여야 한다. 그래서 표를 두고, 어긋남은 기계가 막는다.
"""

from __future__ import annotations

import pathlib
import tomllib

CRAWLING_ROOT = pathlib.Path(__file__).resolve().parents[2]
DOCUMENT = CRAWLING_ROOT / "docs" / "marketing-automation.md"
DECLARATION = CRAWLING_ROOT / "marketing" / "platforms.toml"

#: 표를 여는 머리글. 바뀌면 이 시험이 표를 찾지 못하므로 함께 고친다.
TABLE_HEADER = (
    "| 플랫폼 | 사람이 먼저 할 일 | 글자 상한 | 글 모양 | 분야 순서 | 월 상한 | 서비스 이야기 |"
)


def _rows() -> dict[str, list[str]]:
    """문서의 플랫폼 표 — 표시 이름 → 칸 목록."""
    lines = DOCUMENT.read_text(encoding="utf-8").splitlines()
    start = lines.index(TABLE_HEADER)
    rows = {}
    for line in lines[start + 2 :]:
        if not line.startswith("|"):
            break
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        rows[cells[0].strip("*")] = cells[1:]
    return rows


def _declared() -> dict[str, dict]:
    return tomllib.loads(DECLARATION.read_text(encoding="utf-8"))["platforms"]


def test_the_table_lists_every_declared_platform():
    assert set(_rows()) == {entry["display_name"] for entry in _declared().values()}, (
        "문서의 플랫폼 표와 선언이 다른 플랫폼을 말한다 — "
        f"{DOCUMENT.name}의 표와 {DECLARATION.name}을 맞춘다"
    )


def test_each_row_says_what_the_declaration_says():
    rows = _rows()
    for name, entry in _declared().items():
        cells = rows[entry["display_name"]]
        blocked, chars, style, prefers, cap, stories = cells
        if entry["blocked_by"]:
            assert blocked.strip() == entry["blocked_by"], f"{name}: 사람이 먼저 할 일이 어긋난다"
        assert chars == str(entry["max_chars"]), f"{name}: 글자 상한이 어긋난다"
        assert style == str(entry.get("style", "full")), f"{name}: 글 모양이 어긋난다"
        told = {"deck": "그림 전부", "screens": "실제 화면만"}.get(entry.get("stories", ""), "—")
        assert stories == told, f"{name}: 서비스 이야기를 올리는 방식이 어긋난다"
        assert [part.strip() for part in prefers.split(",")] == list(entry["prefers"]), (
            f"{name}: 분야 순서가 어긋난다"
        )
        declared_cap = entry.get("monthly_post_cap")
        expected = "없음" if declared_cap is None else f"{declared_cap}건"
        assert cap == expected, f"{name}: 월 상한이 어긋난다"


def test_the_document_points_at_the_declaration_as_the_owner():
    """표가 선언을 베낀 것이라는 사실이 문서에 적혀 있어야 한다 — 없으면 표가 원본으로 읽힌다."""
    assert "marketing/platforms.toml" in DOCUMENT.read_text(encoding="utf-8")


def test_the_declaration_has_no_switch_a_human_flips():
    """켜는 칸을 선언에 두면, 켜는 일이 **배포**가 된다(선언은 이미지에 실려 간다)."""
    for name, entry in _declared().items():
        assert "publish_ready" not in entry, (
            f"{name}: 켜는 칸이 선언에 돌아왔다 — 스위치는 비밀값 저장소의 키다"
        )
