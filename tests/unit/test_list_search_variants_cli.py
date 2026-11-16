"""조합 목록 진입점.

가이드가 **첫 명령으로** 가리키는 자리다. 여기서 터지면 처음 보는 사람은 그 뒤를 읽지 않는다.
"""

from __future__ import annotations

import pytest

from scripts import list_search_variants
from src.shared.config.variants import load_catalog


def test_the_listing_shows_every_declared_variant(capsys):
    assert list_search_variants.main([]) == 0

    out = capsys.readouterr().out
    for name in load_catalog().variants:
        assert name in out, f"{name}이 목록에 없다"


def test_the_listing_says_which_one_is_the_default(capsys):
    """기본값을 모르면 "지금 무엇이 도는가"를 이 출력에서 알 수 없다."""
    list_search_variants.main([])

    out = capsys.readouterr().out

    assert "운영 기본값" in out
    assert load_catalog().default in out


def test_one_variant_can_be_asked_for_in_detail(capsys):
    """목록은 한 줄만 보여 준다 — 전체 설명과 단계는 이 경로로 본다."""
    assert list_search_variants.main(["--name", "keyword-only", "--stages"]) == 0

    out = capsys.readouterr().out

    assert "keyword-only" in out
    assert "vector_retriever" in out, "단계별 구현을 보여 주지 않았다"


def test_an_unknown_name_is_refused_and_lists_what_exists(capsys):
    """오타를 냈을 때 **무엇이 있는지** 함께 알려 준다 — 그러지 않으면 다시 추측한다."""
    code = list_search_variants.main(["--name", "없는-조합"])

    out = capsys.readouterr().out

    assert code == 1
    assert "없는-조합" in out
    assert load_catalog().default in out


@pytest.mark.parametrize("arguments", [[], ["--stages"]])
def test_the_fingerprint_is_shown(arguments, capsys):
    """이름만으로는 "지금 저 기계에서 도는 것"과 같은지 말할 수 없다."""
    list_search_variants.main(arguments)

    out = capsys.readouterr().out

    assert "[" in out and ":" in out
