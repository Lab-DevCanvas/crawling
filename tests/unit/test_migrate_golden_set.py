"""
파일 → 데이터베이스 이전의 계약.

이 스크립트는 **한 번 돌면 끝나는** 작업이고, 그래서 틀려도 아무도 다시 보지 않는다. 실제로
한동안 "옮김 0개"를 성공으로 보고하고 있었다 — 읽을 파일이 이미 지워진 뒤였다. 그 상태가
다시 생기지 않게 고정한다.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import mongomock
import pytest

from src.infra.repositories.golden_authoring_repository import QuestionRepository

CRAWLING_ROOT = Path(__file__).resolve().parents[2]


def _load_module():
    path = CRAWLING_ROOT / "scripts" / "migrate_golden_set.py"
    spec = importlib.util.spec_from_file_location("migrate_golden_set_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def module(monkeypatch):
    loaded = _load_module()
    monkeypatch.setattr(loaded, "load_env_file", lambda: None)
    return loaded


def test_it_actually_carries_the_questions(module):
    """옮길 것을 **스크립트가 들고 있다** — 읽을 파일은 지워졌고 이미지에는 git 이력이 없다."""
    assert len(module.MOVED) == 5
    for question_id, text, intent, _empty in module.MOVED:
        assert question_id and text.strip() and intent.strip()


def test_the_empty_result_question_is_marked(module):
    """맞는 답이 없는 것이 정답인 질문 — 그 표시가 빠지면 빈 결과 지표가 거꾸로 읽힌다."""
    marked = {question_id for question_id, _t, _i, empty in module.MOVED if empty}

    assert marked == {"no-match"}


def test_questions_move_as_drafts(module, monkeypatch):
    """파일에는 쓴 사람이 없다 — 품질로 올리면 "다른 사람이 보고 올렸다"를 꾸며 낸다."""
    db = mongomock.MongoClient()["migrate_test"]
    monkeypatch.setattr(module, "get_batch_db", lambda: db)

    assert module.main([]) == 0

    moved = QuestionRepository(db).list_by_status()
    assert len(moved) == len(module.MOVED)
    assert {q.status for q in moved} == {"draft"}
    assert {q.author for q in moved} == {module.FILE_AUTHOR}


def test_running_twice_changes_nothing(module, monkeypatch, capsys):
    """중간에 끊겨도 다시 돌릴 수 있어야 한다."""
    db = mongomock.MongoClient()["migrate_test"]
    monkeypatch.setattr(module, "get_batch_db", lambda: db)
    module.main([])

    assert module.main([]) == 0

    assert len(QuestionRepository(db).list_by_status()) == len(module.MOVED)
    assert f"건너뜀 {len(module.MOVED)}개" in capsys.readouterr().out


def test_the_dry_run_touches_no_database(module, monkeypatch, capsys):
    def _boom():
        raise AssertionError("dry-run이 저장소에 붙었다")

    monkeypatch.setattr(module, "get_batch_db", _boom)

    assert module.main(["--dry-run"]) == 0
    assert "질문 5개를 옮길 것이다" in capsys.readouterr().out
