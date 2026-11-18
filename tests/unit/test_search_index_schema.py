"""세대 표에 칸을 더하는 문장이 **실제로 나가는지**를 데이터베이스 없이 본다.

## 왜 이 시험이 필요한가

이 데이터베이스에는 마이그레이션 도구가 없다. 표는 `CREATE TABLE IF NOT EXISTS`가 만드는데,
그 문장은 **이미 있는 표에 칸을 더하지 못한다** — 즉 새 환경에서는 칸이 생기고 운영에서는
생기지 않는, 환경마다 다른 스키마가 조용히 만들어진다. 그 차이는 실제 데이터베이스를 붙여야
드러나고, 통합 시험은 로컬 접속 문자열이 없으면 건너뛴다(`test_search_index_repository.py`).

그래서 여기서는 가짜 연결로 **나간 문장을 받아 적어** 확인한다. 값을 검사하는 것이 아니라
"그 문장이 빠졌는가"를 막는 시험이다.
"""

import pytest

from src.infra.repositories.search_index_repository import (
    SearchIndexRepository,
    _sql_safe_strategy,
)
from src.shared.config.variants import CHUNK_STRATEGY_CHAR


class _Recorder:
    """나간 문장만 모으는 가짜 연결."""

    def __init__(self) -> None:
        self.statements: list[str] = []

    def execute(self, sql, params=None):
        self.statements.append(" ".join(sql.split()))
        return self

    def fetchone(self):
        return None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def _initialize() -> list[str]:
    recorder = _Recorder()
    repository = SearchIndexRepository("", "test-generation", "test-model", 2, CHUNK_STRATEGY_CHAR)
    repository._connect = lambda: recorder  # type: ignore[method-assign]
    repository.initialize()
    return recorder.statements


def test_initialize_adds_the_strategy_column():
    """칸을 더하는 문장이 없으면 운영 세대는 전략을 영원히 기억하지 못한다."""
    altered = [s for s in _initialize() if s.startswith("ALTER TABLE rag_generations")]

    assert len(altered) == 1
    assert "ADD COLUMN IF NOT EXISTS chunk_strategy text NOT NULL" in altered[0]


def test_the_column_default_backfills_legacy_generations():
    """기본값이 곧 백필이다 — 이 값이 빠지면 대조를 켜는 순간 기존 세대가 전부 불일치가 된다."""
    altered = next(s for s in _initialize() if s.startswith("ALTER TABLE rag_generations"))

    assert f"DEFAULT '{CHUNK_STRATEGY_CHAR}'" in altered


def test_initialize_can_run_again():
    """매 기동마다 돌아도 되는 문장만 쓴다 — 배치와 워커가 둘 다 이것을 부른다."""
    for statement in _initialize():
        assert "IF NOT EXISTS" in statement or statement.startswith("CREATE EXTENSION")


def test_a_strategy_name_that_could_break_the_statement_is_rejected():
    """DDL은 바인딩 파라미터를 받지 않아 값을 문장에 박는다. 박을 수 있는 모양만 받는다."""
    assert _sql_safe_strategy("fields-v1") == "fields-v1"
    for bad in ("", "char v1", "char'v1", "Char-v1", "char_v1"):
        with pytest.raises(ValueError):
            _sql_safe_strategy(bad)


@pytest.mark.parametrize(
    "identity,dimensions,valid",
    [
        (("model", 2, "char-v1"), (2,), True),
        (None, (2,), False),
        (("other", 2, "char-v1"), (2,), False),
        (("model", 2, "char-v1"), None, False),
        (("model", 2, "char-v1"), (3,), False),
    ],
)
def test_deployment_readiness_rejects_missing_or_incompatible_generation(
    monkeypatch, identity, dimensions, valid
):
    from unittest.mock import MagicMock

    connection = MagicMock()
    connection.__enter__.return_value = connection
    connection.execute.return_value.fetchone.side_effect = [identity, dimensions]
    repo = SearchIndexRepository("", "active", "model", 2, "char-v1")
    monkeypatch.setattr(repo, "_connect", lambda: connection)
    if valid:
        repo.verify_ready()
        assert "vector_dims" in connection.execute.call_args_list[-1].args[0]
    else:
        with pytest.raises(ValueError):
            repo.verify_ready()
