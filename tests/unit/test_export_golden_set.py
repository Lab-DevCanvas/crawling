"""`scripts/export_golden_set.py`의 내보내기 계약 테스트.

가장 중요한 것은 **왕복**이다: 내보낸 파일을 정답집 읽기가 그대로 받아야 한다. 모양이 어긋나면
다음 평가 회차가 읽는 시점에 깨진다.
"""

from __future__ import annotations

import importlib.util
import sys
from datetime import UTC, datetime
from pathlib import Path

import mongomock
import pytest

from src.core.services.evaluation.judgements import Judgement
from src.infra.repositories.judgement_repository import JudgementRepository
from src.shared.config.golden_set import load_rag_golden_set
from src.shared.config.judgement_scales import active_scale

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)
#: 같은 사람이 생각을 바꾼 시각. 같은 시각의 다른 값은 접을 수 없어 충돌로 남는다.
LATER = datetime(2026, 11, 1, 10, 0, tzinfo=UTC)

EXISTING = """# 사람이 쓴 머리 설명

[[questions]]
id = "q1"
text = "첫 질문"

[[questions]]
id = "q2"
text = "맞는 답이 없는 질문"
expects_empty = true
gating = false
"""


def _load_module():
    """`scripts/`는 패키지가 아니라 파일 경로로 직접 로드한다."""
    path = CRAWLING_ROOT / "scripts" / "export_golden_set.py"
    spec = importlib.util.spec_from_file_location("export_golden_set_under_test", path)
    module = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _judgement(
    question="q1", item="a", value="O", by="kim", rationale="이유", at=None
) -> Judgement:
    return Judgement(question, item, active_scale().name, value, rationale, by, at or NOW)


@pytest.fixture
def env(tmp_path, monkeypatch):
    module = _load_module()
    db = mongomock.MongoClient()["test_export"]
    monkeypatch.setattr(module, "load_env_file", lambda: None)
    monkeypatch.setattr(module, "get_batch_db", lambda: db)
    path = tmp_path / "rag.toml"
    path.write_text(EXISTING, encoding="utf-8")
    return module, JudgementRepository(db), db, path


def test_the_exported_file_round_trips_through_the_loader(env):
    module, repository, _, path = env
    repository.add(_judgement(item="a", value="O"))
    repository.add(_judgement(item="b", value="X"))

    assert module.main(["--output", str(path)]) == 0

    questions = {q.id: q for q in load_rag_golden_set(path)}
    assert questions["q1"].relevant == {"a"}
    assert questions["q1"].irrelevant == {"b"}


def test_a_conflicted_item_is_unjudged_and_named_in_the_header(env):
    module, repository, _, path = env
    repository.add(_judgement(item="a", value="O", by="kim"))
    repository.add(_judgement(item="a", value="X", by="lee"))

    assert module.main(["--output", str(path)]) == 0

    text = path.read_text(encoding="utf-8")
    header = text.split("[[questions]]")[0]
    assert '"q1" / "a"' in header
    assert load_rag_golden_set(path)[0].unjudged == {"a"}


def test_question_definitions_survive_the_export(env):
    module, repository, _, path = env
    repository.add(_judgement(question="q2", item="z", value="X"))

    assert module.main(["--output", str(path)]) == 0

    questions = {q.id: q for q in load_rag_golden_set(path)}
    assert questions["q2"].text == "맞는 답이 없는 질문"
    assert questions["q2"].expects_empty is True
    assert questions["q2"].gating is False
    assert "사람이 쓴 머리 설명" in path.read_text(encoding="utf-8")


def test_a_second_export_does_not_stack_generated_blocks(env):
    module, repository, _, path = env
    repository.add(_judgement())

    module.main(["--output", str(path)])
    first = path.read_text(encoding="utf-8")
    module.main(["--output", str(path)])

    assert path.read_text(encoding="utf-8") == first


def test_a_judgement_for_a_missing_question_fails_loudly(env, capsys):
    module, repository, _, path = env
    repository.add(_judgement(question="ghost"))

    assert module.main(["--output", str(path)]) == 1

    assert "ghost" in capsys.readouterr().err
    assert path.read_text(encoding="utf-8") == EXISTING


def test_dry_run_writes_nothing_and_reports_counts(env, capsys):
    module, repository, _, path = env
    repository.add(_judgement(item="a", value="O"))
    repository.add(_judgement(item="b", value="O", by="kim"))
    repository.add(_judgement(item="b", value="X", by="lee"))

    assert module.main(["--output", str(path), "--dry-run"]) == 0

    assert path.read_text(encoding="utf-8") == EXISTING
    assert "질문 1개, 확정 1개, 충돌 1개" in capsys.readouterr().out


def test_an_empty_rationale_blocks_the_export(env, capsys):
    module, repository, db, path = env
    repository.add(_judgement(item="a"))
    db["evaluation_judgements"].insert_one(
        {
            "question_id": "q1",
            "item_id": "b",
            "scale": active_scale().name,
            "value": "O",
            "rationale": "  ",
            "judged_by": "park",
            "judged_at": NOW,
        }
    )

    assert module.main(["--output", str(path)]) == 1

    assert "park" in capsys.readouterr().err
    assert path.read_text(encoding="utf-8") == EXISTING


def test_an_export_that_would_erase_settled_judgements_is_refused(env, capsys):
    """흐름이 한 방향이라 데이터베이스가 출처지만, 데이터베이스가 비는 것은 출처가 아니다.

    엉뚱한 곳에 붙거나 환경이 비었을 때 그 손실을 정답집으로 번지게 두면, 모든 지표의 밑바닥이
    되돌릴 수 없이 사라진다. 그래서 지우는 내보내기는 사람이 의도를 말해야 성립한다.
    """
    module, repository, _, path = env
    repository.add(_judgement(item="a", value="O"))
    assert module.main(["--output", str(path)]) == 0
    assert load_rag_golden_set(path)[0].relevant == {"a"}

    # 판정이 사라진 상태(=데이터베이스가 비었다)를 흉내낸다.
    empty = _load_module()
    import mongomock as _mongomock

    blank = _mongomock.MongoClient()["blank"]
    empty.load_env_file = lambda: None  # type: ignore[assignment]
    empty.get_batch_db = lambda: blank  # type: ignore[assignment]

    assert empty.main(["--output", str(path)]) == 1
    assert "확정이 사라진다" in capsys.readouterr().err
    # 거절했으니 파일은 그대로다.
    assert load_rag_golden_set(path)[0].relevant == {"a"}


def test_a_deliberate_removal_is_allowed_when_said_out_loud(env):
    """실제로 지운 경우에는 지워져야 한다 — 막는 것은 사고이고, 의도는 막지 않는다."""
    module, repository, _, path = env
    repository.add(_judgement(item="a", value="O"))
    assert module.main(["--output", str(path)]) == 0

    import mongomock as _mongomock

    empty = _load_module()
    blank = _mongomock.MongoClient()["blank"]
    empty.load_env_file = lambda: None  # type: ignore[assignment]
    empty.get_batch_db = lambda: blank  # type: ignore[assignment]

    assert empty.main(["--output", str(path), "--allow-removals"]) == 0
    assert load_rag_golden_set(path)[0].relevant == frozenset()


def test_losing_an_unjudged_item_is_not_treated_as_a_loss(env):
    """미판정은 확정된 적이 없어 잃을 것이 없다 — 그것까지 막으면 첫 내보내기가 늘 거절된다."""
    module, repository, _, path = env
    repository.add(_judgement(item="a", value="O"))

    # 기존 파일에 미판정 항목만 있던 상태에서 확정이 하나 들어오는 것은 손실이 아니다.
    assert module.main(["--output", str(path)]) == 0


def test_an_export_that_would_flip_a_settled_judgement_is_refused(env, capsys):
    """사라짐만 막으면 **O였던 항목이 X로 바뀌는 것은 소리 없이 지나간다.**

    둘 다 사람이 매긴 것을 코드가 덮는 일이고, 정답집은 모든 지표의 밑바닥이다. 파일을 손으로
    고쳤고 데이터베이스가 그것을 모르는 경우가 정확히 이 모양이다.
    """
    module, repository, _, path = env
    repository.add(_judgement(item="a", value="O"))
    assert module.main(["--output", str(path)]) == 0

    # 파일은 O인데 데이터베이스가 X로 바뀐 상태 — 한 방향 흐름이라 파일이 덮인다.
    repository.add(_judgement(item="a", value="X", by="kim", at=LATER))

    assert module.main(["--output", str(path)]) == 1
    assert "O -> X로 뒤집힌다" in capsys.readouterr().err
    assert load_rag_golden_set(path)[0].relevant == {"a"}


def test_a_flip_goes_through_when_the_intent_is_stated(env):
    module, repository, _, path = env
    repository.add(_judgement(item="a", value="O"))
    assert module.main(["--output", str(path)]) == 0
    repository.add(_judgement(item="a", value="X", by="kim", at=LATER))

    assert module.main(["--output", str(path), "--allow-removals"]) == 0
    assert load_rag_golden_set(path)[0].irrelevant == {"a"}
