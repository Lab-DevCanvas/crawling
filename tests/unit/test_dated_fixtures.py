"""보관 기간이 있는 저장소를 쓰는 시험에 **지나간 날짜를 적어 두지 않는다.**

왜 이 시험이 있는가: `search_queries`의 순서 시험이 2026-11-08을 적어 두고 통과하다가,
그 날로부터 보관 기간(30일)이 지난 날 아침에 **코드가 바뀌지 않았는데** 깨졌다. 저장소가
기간이 지난 문서를 지우므로 그 시험은 날짜를 적은 순간부터 만료 예정이었고, 그 사실은
깨지는 날까지 아무 곳에도 드러나지 않았다.

막는 방법: 그런 파일에서는 시각을 **지금에서 거슬러** 잡는다(`datetime.now(UTC) - ...`).
앞날의 날짜는 막지 않는다 — 만료되지 않으므로 같은 함정이 아니다.
"""

from __future__ import annotations

import ast
import pathlib
from datetime import UTC, date, datetime

TESTS = pathlib.Path(__file__).resolve().parents[1]

#: 보관 기간(TTL)으로 문서를 지우는 저장소들. 이 이름이 보이는 시험 파일이 검사 대상이다.
EXPIRING = (
    "audit_repository",
    "collection_failure_repository",
    "crawl_job_repository",
    "search_query_log_repository",
    "search_trace_repository",
    "session_store_mongo",
    "source_quota_repository",
)


def _past_dates(source: str) -> list[str]:
    """`datetime(2026, 11, 8, ...)`처럼 **이미 지나간** 날짜 리터럴들."""
    today = datetime.now(UTC).date()
    found = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        name = (
            node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        )
        if name != "datetime" or len(node.args) < 3:
            continue
        parts = [a.value for a in node.args[:3] if isinstance(a, ast.Constant)]
        if len(parts) != 3 or not all(isinstance(p, int) for p in parts):
            continue
        try:
            written = date(*parts)
        except ValueError:
            continue
        if written < today:
            found.append(f"{written.isoformat()} (줄 {node.lineno})")
    return found


def test_no_test_writes_a_past_date_for_an_expiring_store():
    offenders = {}
    for path in sorted(TESTS.rglob("test_*.py")):
        source = path.read_text(encoding="utf-8")
        if not any(name in source for name in EXPIRING):
            continue
        dates = _past_dates(source)
        if dates:
            offenders[path.relative_to(TESTS).as_posix()] = dates

    assert not offenders, (
        "보관 기간이 있는 저장소를 쓰는 시험이 지나간 날짜를 적어 두었다 — 그 날짜가 기간을 "
        f"넘기는 날 저장소가 문서를 지우고 시험이 까닭 없이 깨진다: {offenders}. "
        "시각을 지금에서 거슬러 잡는다(`datetime.now(UTC) - timedelta(...)`)."
    )


def test_the_check_sees_a_past_date():
    """검사가 실제로 무는지 — 결함을 넣어 본다."""
    assert _past_dates("from datetime import datetime\nx = datetime(2020, 1, 1, 12, 0)\n")


def test_a_future_date_is_left_alone():
    """앞날의 날짜는 만료되지 않으므로 같은 함정이 아니다(실제로 2099년을 쓰는 시험이 있다)."""
    assert not _past_dates("from datetime import datetime\nx = datetime(2099, 1, 1, 12, 0)\n")
