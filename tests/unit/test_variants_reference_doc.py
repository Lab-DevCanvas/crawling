"""조합 명세가 선언과 어긋나지 않는지.

"지금 어떤 조합이 있고 각각 무엇을 포기하는가"는 **선언이 이미 알고 있다.** 문서에 손으로
옮기면 조합을 더할 때 두 곳을 고쳐야 하고, 한쪽만 고친 날 문서가 거짓이 된다 — 그 거짓은 이
조합을 돌려 보려는 사람이 가장 먼저 읽는 자리에 있다.
"""

from __future__ import annotations

from scripts.gen_variants_reference import OUTPUT, main, render
from src.core.services.evaluation.dataset_catalog import load_catalog as load_datasets
from src.shared.config.variants import STAGE_NAMES, load_catalog


def test_the_committed_document_matches_the_declaration():
    assert OUTPUT.read_text(encoding="utf-8") == render()


def test_the_check_mode_agrees():
    assert main(["--check"]) == 0


def test_every_declared_variant_appears():
    """선언에 있는데 문서에 없으면, 그 조합은 **있는 줄 모르는** 조합이 된다."""
    text = OUTPUT.read_text(encoding="utf-8")

    for name in load_catalog().variants:
        assert f"### {name}" in text, f"{name}이 명세에 없다"


def test_every_stage_appears_in_human_words():
    """선언의 키 이름만 적으면 처음 보는 사람에게 뜻이 없다."""
    from scripts.gen_variants_reference import _STAGE_LABELS

    text = OUTPUT.read_text(encoding="utf-8")

    assert set(_STAGE_LABELS) == set(STAGE_NAMES), "단계 이름과 사람 말이 어긋났다"
    for label in _STAGE_LABELS.values():
        assert label in text


def test_the_default_variant_is_marked():
    text = OUTPUT.read_text(encoding="utf-8")

    assert f"### {load_catalog().default} (운영 기본값)" in text


def test_variants_that_need_a_new_generation_are_called_out():
    """자르는 방식이 다른 조합을 그냥 돌리면 **아무 말 없이 틀린 결과**가 나온다."""
    catalog = load_catalog()
    base = catalog.variants[catalog.default].index
    needs = [
        name
        for name, variant in catalog.variants.items()
        if variant.index and base and variant.index.chunker != base.chunker
    ]
    text = OUTPUT.read_text(encoding="utf-8")

    assert needs, "자르는 방식이 다른 조합이 하나도 없다 — 이 확인이 공회전한다"
    assert "세대를 새로 만들어야 재는 조합" in text
    for name in needs:
        assert f"- `{name}`" in text


def test_every_dataset_appears():
    text = OUTPUT.read_text(encoding="utf-8")

    for name in load_datasets().datasets:
        assert f"`{name}`" in text


def test_the_document_says_no_label_is_not_zero():
    """지표 없음을 0점으로 읽으면 라벨을 붙이는 동안 모든 조합이 나빠 보인다."""
    assert "0점이 아니라" in OUTPUT.read_text(encoding="utf-8")


def test_the_fingerprints_are_printed():
    """이름이 같아도 해시가 다르면 다른 것이 돈다 — 그 값을 견줄 자리가 문서에 있어야 한다."""
    from src.shared.config.variants import variant_fingerprint

    text = OUTPUT.read_text(encoding="utf-8")
    catalog = load_catalog()

    for variant in catalog.variants.values():
        assert f"`{variant_fingerprint(variant)}`" in text


def test_the_generator_rewrites_the_document(tmp_path, monkeypatch):
    import scripts.gen_variants_reference as module

    target = tmp_path / "reference.md"
    monkeypatch.setattr(module, "OUTPUT", target)

    assert module.main([]) == 0
    assert "검색 조합 명세" in target.read_text(encoding="utf-8")


def test_a_drifted_document_is_reported(tmp_path, monkeypatch, capsys):
    """손으로 고친 문서를 통과시키면 다음 생성에서 그 손질이 조용히 사라진다."""
    import scripts.gen_variants_reference as module

    target = tmp_path / "reference.md"
    target.write_text("손으로 고친 글", encoding="utf-8")
    monkeypatch.setattr(module, "OUTPUT", target)

    assert module.main(["--check"]) == 1
    assert "어긋났다" in capsys.readouterr().err
