"""`scripts/propose_golden_candidates.py`의 계약 테스트.

역할/범위: 용어 추출, 원장 훑기, 출력 형식, 상한, `--dry-run`을 고정한다. 후보를 색인이 아니라
원장에서 뽑는다는 규칙은 구조로 지켜진다 — 여기서 쓰는 것은 `raw_<source>` 컬렉션뿐이다.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import mongomock
import pytest

from src.shared.config.golden_set import load_rag_golden_set

CRAWLING_ROOT = Path(__file__).resolve().parents[2]

NL = chr(10)

QUESTIONS = """
[[questions]]
id = "design-contest"
text = "대학생이 참가할 수 있는 디자인 공모전 알려줘"

[[questions]]
id = "no-match"
text = "남극 기지 요리사 모집 공고 있어?"
expects_empty = true
"""


def _load_module():
    """`scripts/`는 패키지가 아니라 파일 경로로 직접 로드한다."""
    path = CRAWLING_ROOT / "scripts" / "propose_golden_candidates.py"
    spec = importlib.util.spec_from_file_location("propose_golden_candidates_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def module(monkeypatch):
    mod = _load_module()
    # 실제 `.env`를 올리면 프로세스 환경이 바뀌고 되돌려지지 않아 뒤의 시험에 샌다.
    monkeypatch.setattr(mod, "load_env_file", lambda: None)
    return mod


@pytest.fixture
def db():
    database = mongomock.MongoClient()["test_propose"]
    database["raw_linkareer"].insert_many(
        [
            {"source_native_id": "1", "title": "대학생 UI 디자인 공모전", "organization": "A"},
            {"source_native_id": "2", "title": "코딩 마라톤", "organization": "B"},
        ]
    )
    database["raw_bokjiro"].insert_one({"source_native_id": "1", "title": "디자인 지원 사업"})
    return database


@pytest.fixture
def questions_file(tmp_path):
    path = tmp_path / "questions.toml"
    path.write_text(QUESTIONS, encoding="utf-8")
    return path


def test_terms_drop_particles_and_keep_content_words(module):
    terms = module.extract_terms("청년 주택 청약이나 전세 지원 정책이 있어?")

    assert "청약" in terms
    assert "청약이나" not in terms
    assert "전세" in terms
    assert "있어" not in terms
    assert "정책" not in terms


def test_terms_are_deterministic_and_deduplicated(module):
    assert module.extract_terms("디자인 디자인 공모전") == ["디자인", "공모전"]
    assert module.extract_terms("IT 분야 신입") == ["IT", "분야", "신입"]


def test_sweep_finds_a_title_match_and_misses_the_rest(module, db):
    found = module.sweep(db, ["공모전"], 50)

    assert [c.id for c in found] == ["linkareer:1"]
    assert found[0].title == "대학생 UI 디자인 공모전"


def test_ascii_terms_do_not_match_inside_other_words(module, db):
    db["raw_linkareer"].insert_one({"source_native_id": "9", "title": "digital item"})

    assert module.sweep(db, ["IT"], 50) == []


def test_limit_is_honoured_and_stronger_matches_come_first(module, db):
    found = module.sweep(db, ["디자인", "공모전"], 1)

    assert [c.id for c in found] == ["linkareer:1"]


def _run(module, questions_file, output, db, *extra):
    argv = ["--questions", str(questions_file), "--output", str(output), *extra]
    return module.main(argv, db=db)


def test_every_row_is_unjudged_and_the_file_loads_as_a_golden_set(
    module, db, tmp_path, questions_file
):
    output = tmp_path / "out" / "rag.toml"

    assert _run(module, questions_file, output, db) == 0

    text = output.read_text(encoding="utf-8")
    rows = text.count("[[questions.items]]")
    assert rows == text.count(NL + 'label = "unjudged"') > 0
    assert NL + 'label = "O"' not in text and NL + 'label = "X"' not in text
    loaded = {q.id: q for q in load_rag_golden_set(output)}
    assert loaded["design-contest"].unjudged >= {"linkareer:1", "bokjiro:1"}
    assert not loaded["design-contest"].relevant
    assert loaded["no-match"].expects_empty


def test_limit_flag_caps_rows_per_question(module, db, tmp_path, questions_file):
    output = tmp_path / "rag.toml"

    _run(module, questions_file, output, db, "--limit", "1")

    loaded = {q.id: q for q in load_rag_golden_set(output)}
    assert len(loaded["design-contest"].unjudged) == 1


def test_dry_run_writes_nothing_and_needs_no_database(module, tmp_path, questions_file, capsys):
    output = tmp_path / "rag.toml"

    assert _run(module, questions_file, output, None, "--dry-run") == 0

    assert not output.exists()
    printed = capsys.readouterr().out
    assert "design-contest" in printed and "디자인" in printed
