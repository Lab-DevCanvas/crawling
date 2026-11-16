"""
배치 진입점들이 쓸 변형을 **한 곳에서** 읽는지 고정한다.

이 코드는 진입점 셋에 **바이트까지 같은 모습으로 복사돼 있었다.** 복사본은 조용히 갈라진다 —
한 곳의 거절 조건만 고치면 나머지는 옛 조건으로 남고, 그러면 **어떤 진입점으로 돌렸는지에 따라
결과가 달라진다.** 색인은 벡터가 생기긴 하므로 그 차이가 곧바로 보이지 않아 더 위험하다.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from scripts.variant_cli import chunker_or_exit, index_settings_or_exit
from src.shared.config.variants import IndexSettings

CRAWLING_ROOT = Path(__file__).resolve().parents[2]

#: 쓸 변형을 골라야 하는 배치 진입점들.
BATCH_ENTRY_POINTS = (
    "index_ai_search.py",
    "run_search_sync.py",
    "preview_search_facts.py",
)

#: 그 선택을 소유하는 곳.
OWNER = "scripts/variant_cli.py"


def _functions_defined_in(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    }


@pytest.mark.parametrize("entry_point", BATCH_ENTRY_POINTS)
def test_no_entry_point_defines_its_own_variant_reader(entry_point):
    """자기 판본을 들고 있으면 그 진입점만 다른 조건으로 돈다."""
    path = CRAWLING_ROOT / "scripts" / entry_point
    assert path.is_file(), f"{entry_point}가 없다 — 이 확인이 공회전한다"

    own = {name for name in _functions_defined_in(path) if "index_settings" in name}

    assert not own, f"{entry_point}가 자기 판본을 들고 있다: {sorted(own)} — {OWNER}를 쓸 것"


@pytest.mark.parametrize("entry_point", BATCH_ENTRY_POINTS)
def test_every_entry_point_reads_through_the_owner(entry_point):
    """불러오지 않으면서 통과하면, 그 진입점은 변형을 **아무 데서도** 읽지 않는 것이다."""
    source = (CRAWLING_ROOT / "scripts" / entry_point).read_text(encoding="utf-8")

    assert "index_settings_or_exit" in source, f"{entry_point}가 쓸 변형을 {OWNER}로 읽지 않는다"


def test_a_variant_without_vectors_is_refused():
    """조용히 넘기면 벡터 없는 조합에 색인을 돌려 **아무것도 만들지 않고 성공으로 끝난다.**"""
    with pytest.raises(SystemExit, match="색인을 돌릴 변형이 아니다"):
        index_settings_or_exit("keyword-only")


def test_the_default_variant_yields_a_usable_setting():
    """거절만 하고 아무것도 돌려주지 않으면 색인이 영원히 돌지 않는다."""
    settings = index_settings_or_exit("")

    assert settings.model
    assert settings.dimension > 0


# ---------------------------------------------------------------------------
# 색인 배치가 **모르는 전략 이름을 거절하는가**
#
# 조용히 기본 전략으로 떨어지면 선언이 말하는 것과 실제로 만든 벡터가 갈리고, 그 세대는
# "무엇으로 만든 것인지 말할 수 없는 색인"이 된다. 거절하는 바로 그 줄이 시험되지 않았다.
# ---------------------------------------------------------------------------
def test_an_unknown_chunker_name_stops_the_batch(monkeypatch):
    """선언이 모르는 이름을 적었을 때, 배치는 **멈춘다**(기본 전략으로 떨어지지 않는다)."""
    monkeypatch.setattr(
        "scripts.variant_cli.index_settings_or_exit",
        lambda requested: IndexSettings(
            model="gemini-embedding-001", dimension=1536, chunker="없는-전략-v9"
        ),
    )

    with pytest.raises(SystemExit) as raised:
        chunker_or_exit("x")

    assert "없는-전략-v9" in str(raised.value)
