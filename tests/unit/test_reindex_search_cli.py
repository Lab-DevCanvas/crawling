"""`scripts/reindex_search.py`가 인덱스 상태를 사실대로 보고하는지 고정한다.

역할/범위: 인덱스를 **만드는** 일은 `ensure_indexes()`의 몫이라 여기서는 대체한다(그쪽 검증은
tests/unit/test_search_index_repository.py). 이 파일이 고정하는 것은 그 뒤의 보고다 — 어떤
인덱스가 실제로 있는지, 공개 문서가 몇 건인지.

왜 그게 계약인가: 이 스크립트를 돌리는 상황은 "인덱스가 드롭됐을지도 모른다"는 사고 직후다.
없는 인덱스를 OK로 찍으면 복구된 줄 알고 넘어가게 되고, 그다음 증상은 검색 결과가 조용히
비는 것으로만 드러난다. 공개 문서 집계도 같다 — `publish_status` 필드가 아직 없는 문서는
공개로 취급해야 하므로(정제 전 문서가 전부 사라져 보이면 안 된다) 그 규칙이 틀리면 운영자가
정제 상태를 잘못 읽는다.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

CRAWLING_ROOT = Path(__file__).resolve().parents[2]

ALL_SEARCH_INDEXES = (
    "idx_text_search",
    "idx_category",
    "idx_regions",
    "idx_period_status",
    "idx_period_range",
    "idx_publish_status",
)


def _load_module():
    """`scripts/`는 패키지가 아니라 파일 경로로 직접 로드한다(scripts/checks/만 패키지다)."""
    path = CRAWLING_ROOT / "scripts" / "reindex_search.py"
    spec = importlib.util.spec_from_file_location("reindex_search_under_test", path)
    module = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def cli(fake_db, monkeypatch):
    module = _load_module()
    ensured: list[bool] = []
    monkeypatch.setattr(module, "get_batch_db", lambda: fake_db)
    monkeypatch.setattr(module, "ensure_indexes", lambda db=None: ensured.append(True))
    module.ensured = ensured
    return module


def _status_lines(output: str) -> dict[str, str]:
    lines = {}
    for line in output.splitlines():
        stripped = line.strip()
        if stripped.startswith("- idx_"):
            name, status = stripped[2:].split(": ", 1)
            lines[name] = status
    return lines


def test_missing_indexes_are_reported_as_missing(cli, fake_db, capsys):
    """사고 직후에 돌리는 명령이다 — 없는 인덱스를 OK로 찍으면 복구된 줄 알고 넘어간다."""
    fake_db["common_activities"].create_index([("category", 1)], name="idx_category")
    fake_db["common_activities"].create_index([("regions", 1)], name="idx_regions")

    cli.main()
    statuses = _status_lines(capsys.readouterr().out)

    assert cli.ensured == [True]
    assert set(statuses) == set(ALL_SEARCH_INDEXES)
    assert statuses["idx_category"] == "OK"
    assert statuses["idx_regions"] == "OK"
    assert statuses["idx_text_search"] == "MISSING"
    assert statuses["idx_period_range"] == "MISSING"


def test_all_indexes_present_reports_all_ok(cli, fake_db, capsys):
    for name in ALL_SEARCH_INDEXES:
        fake_db["common_activities"].create_index([(name, 1)], name=name)

    cli.main()

    assert set(_status_lines(capsys.readouterr().out).values()) == {"OK"}


def test_documents_without_publish_status_count_as_published(cli, fake_db, capsys):
    """정제 전 문서는 `publish_status`가 없다 — 비공개로 세면 운영자가 상태를 잘못 읽는다."""
    fake_db["common_activities"].insert_many(
        [
            {"source": "a", "source_native_id": "1", "publish_status": "PUBLISHED"},
            {"source": "a", "source_native_id": "2", "publish_status": "REVIEW_REQUIRED"},
            {"source": "a", "source_native_id": "3"},
        ]
    )

    cli.main()

    assert "전체 문서 3건 중 공개(PUBLISHED 취급) 문서 2건" in capsys.readouterr().out
