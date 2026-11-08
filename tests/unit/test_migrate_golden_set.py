"""
파일 → 데이터베이스 이전의 계약.

이 이전이 없으면 팀원이 작업대에서 **빈 화면**을 보고, 파일에 있던 질문은 지워질 때 함께
사라진다. 그래서 고정하는 것은 멱등성과, **판정이 적힌 파일을 만나면 멈추는가**다 — 누가 어떤
사유로 매겼는지가 파일에 없어, 옮기면 사유 없는 판정이 정답집에 들어간다.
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


def _source(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "questions.toml"
    path.write_text(body, encoding="utf-8")
    return path


ONE = """
[[questions]]
id = "q-one"
text = "청년 주택 지원이 있어?"
gating = false
expects_empty = true
"""

LABELLED = """
[[questions]]
id = "q-two"
text = "질문"
  [[questions.items]]
  id = "a:1"
  label = "O"
"""


def test_questions_move_as_drafts(module, tmp_path, monkeypatch):
    """파일에는 쓴 사람도 의도도 없다 — 품질로 올리면 "다른 사람이 보고 올렸다"를 꾸며 낸다."""
    db = mongomock.MongoClient()["migrate_test"]
    monkeypatch.setattr(module, "SOURCES", (_source(tmp_path, ONE),))
    monkeypatch.setattr(module, "get_batch_db", lambda: db)

    assert module.main([]) == 0

    [question] = QuestionRepository(db).list_by_status()
    assert (question.question_id, question.status) == ("q-one", "draft")
    assert (question.gating, question.expects_empty) == (False, True)
    assert question.author == module.FILE_AUTHOR
    assert question.intent


def test_running_twice_changes_nothing(module, tmp_path, monkeypatch, capsys):
    """중간에 끊겨도 다시 돌릴 수 있어야 한다."""
    db = mongomock.MongoClient()["migrate_test"]
    monkeypatch.setattr(module, "SOURCES", (_source(tmp_path, ONE),))
    monkeypatch.setattr(module, "get_batch_db", lambda: db)
    module.main([])

    assert module.main([]) == 0

    assert len(QuestionRepository(db).list_by_status()) == 1
    assert "건너뜀 1개" in capsys.readouterr().out


def test_a_file_with_labels_stops_the_migration(module, tmp_path, monkeypatch, capsys):
    """사유 없는 판정은 **틀렸는지 확인할 방법이 없는 정답**이 된다."""
    db = mongomock.MongoClient()["migrate_test"]
    monkeypatch.setattr(module, "SOURCES", (_source(tmp_path, LABELLED),))
    monkeypatch.setattr(module, "get_batch_db", lambda: db)

    assert module.main([]) == 1

    assert QuestionRepository(db).list_by_status() == []
    assert "판정이 적힌 질문" in capsys.readouterr().err


def test_the_same_question_in_two_files_moves_once(module, tmp_path, monkeypatch):
    """두 파일이 같은 질문을 담고 있었다 — 옮긴 뒤에는 하나가 된다."""
    db = mongomock.MongoClient()["migrate_test"]
    first = tmp_path / "a.toml"
    second = tmp_path / "b.toml"
    first.write_text(ONE, encoding="utf-8")
    second.write_text(ONE, encoding="utf-8")
    monkeypatch.setattr(module, "SOURCES", (first, second))
    monkeypatch.setattr(module, "get_batch_db", lambda: db)

    module.main([])

    assert len(QuestionRepository(db).list_by_status()) == 1


def test_the_dry_run_touches_no_database(module, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(module, "SOURCES", (_source(tmp_path, ONE),))

    def _boom():
        raise AssertionError("dry-run이 저장소에 붙었다")

    monkeypatch.setattr(module, "get_batch_db", _boom)

    assert module.main(["--dry-run"]) == 0
    assert "질문 1개를 옮길 것이다" in capsys.readouterr().out
