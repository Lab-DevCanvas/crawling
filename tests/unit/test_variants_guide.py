"""가이드가 적은 것이 **지금도 사실인지** 기계가 본다.

왜 이 시험이 필요한가: 가이드는 처음 보는 사람이 그대로 따라 하는 글이다. 거기 적힌 명령이
사라지거나 조합 이름이 바뀌면, 읽는 사람은 **첫 줄에서 막히고 그 뒤를 읽지 않는다.** 문서가
틀렸다는 사실은 아무것도 실패시키지 않으므로 기계가 봐야 한다.

여기서 보는 것은 "적어 둔 것이 실재하는가"다. 문서의 서술이 옳은지(설명이 적절한지)는 사람이
읽어야 한다 — 그것까지 기계로 보려 하면 시험이 문서를 베끼게 된다.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
GUIDE = CRAWLING_ROOT / "docs" / "rag-variants-guide.md"


@pytest.fixture(scope="module")
def guide() -> str:
    return GUIDE.read_text(encoding="utf-8")


def test_every_variant_the_guide_names_exists(guide):
    """없는 조합 이름을 적어 두면 읽는 사람이 그것을 넣어 보고 거절당한다."""
    from src.shared.config.variants import load_catalog

    known = set(load_catalog().variants)
    # 백틱 안의 낱말 중 조합 이름처럼 보이는 것만 본다(`decision-*` 같은 묶음 표기는 뺀다).
    quoted = set(re.findall(r"`([a-z][a-z0-9-]+)`", guide))
    # `decision-`처럼 **묶음을 가리키는 표기**는 이름이 아니다("decision-으로 시작하는 이름").
    named = {
        word
        for word in quoted
        if word in known or (word.startswith("decision-") and not word.endswith("-"))
    }

    unknown = sorted(word for word in named if word not in known)

    assert not unknown, f"가이드가 없는 조합을 적었다: {unknown}"


def test_the_guide_does_not_hardcode_which_variant_is_the_default(guide):
    """어느 조합이 기본값인지를 글자로 박으면, 바뀐 뒤에도 그 글자가 남아 거짓이 된다.

    조합 **이름**을 적는 것은 괜찮다(무엇이 있는지 보여 줘야 한다). 막아야 하는 것은
    "기본값은 X다"라는 서술이다 — 그 사실은 선언이 소유한다.
    """
    from src.shared.config.variants import load_catalog

    default = load_catalog().default

    assert f"기본값은 `{default}`" not in guide
    assert "선언의 `default`" in guide, "기본값이 어디서 오는지 가리키지 않는다"


@pytest.mark.parametrize(
    "script",
    ["scripts/list_search_variants.py", "scripts/mutation_sweep.py"],
)
def test_every_script_the_guide_tells_you_to_run_exists(script, guide):
    assert script in guide, f"가이드가 {script}를 가리키지 않는다"
    assert (CRAWLING_ROOT / script).is_file()


def test_every_document_the_guide_links_exists(guide):
    """끊긴 링크는 "거기 답이 있다"고 믿게 만든 뒤 아무것도 주지 않는다."""
    missing = [
        link
        for link in re.findall(r"\]\((\./[a-z0-9-]+\.md)\)", guide)
        if not (GUIDE.parent / link).is_file()
    ]

    assert not missing, f"없는 문서를 가리킨다: {missing}"


def test_the_guide_serves_all_three_readers(guide):
    """셋 중 하나가 빠지면 그 독자는 이 문서에서 자기 몫을 찾지 못한다."""
    for heading in ("설정만 바꾸는 사람", "저장소를 다루는 사람", "더하는 사람"):
        assert heading in guide, f"'{heading}' 갈래가 없다"


def test_the_guide_names_the_rejection_layers(guide):
    """어디서 거절되는지를 모르면 실패를 보고 **어디를 고칠지** 알 수 없다."""
    for layer in ("선언을 읽을 때", "조립할 때", "기동할 때", "배포 후"):
        assert layer in guide, f"거절 지점 '{layer}'이 빠졌다"


# ---------------------------------------------------------------------------
# 가이드가 **회차를 돌리는 법**을 적는가
#
# 조합을 갈아끼워 최적을 찾는 것이 목적인데, 돌리는 절차가 문서에 없으면 그 기능은 지은 사람만
# 쓸 수 있다. 그 상태는 아무것도 실패시키지 않으므로 기계가 본다.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["variants", "dataset", "limit"])
def test_the_guide_names_every_value_the_round_takes(name, guide):
    assert f"`{name}`" in guide, f"회차가 받는 {name}을 가이드가 적지 않았다"


@pytest.mark.parametrize("where", ["조합 시험", "알림", "파일"])
def test_the_guide_names_all_three_places_results_appear(where, guide):
    assert where in guide


def test_the_guide_says_the_screen_has_no_run_button(guide):
    """인증 없는 앱에 "누르면 돈이 나가는" 자리를 두지 않았다는 사실이 읽는 사람에게 보여야 한다."""
    assert "돌리는 단추가 없다" in guide


def test_the_guide_separates_no_label_from_zero(guide):
    """ "지표 없음"을 0점으로 읽으면 라벨을 붙이는 동안 모든 조합이 나빠 보인다."""
    assert "0점이 아니라" in guide


def test_the_guide_explains_how_to_add_an_outside_dataset(guide):
    """외부 데이터셋을 붙이는 것이 **적는 일**이라는 사실과 그 세 단계가 있어야 한다."""
    assert "pipelines/evaluation_datasets.toml" in guide
    assert "expected_ids" in guide
    assert 'kind = "jsonl"' in guide


def test_the_guide_warns_that_a_new_generation_is_not_switched_automatically(guide):
    """시험용 세대가 운영 검색에 서면, 비교하려고 돌린 회차가 운영을 바꿔 버린다."""
    assert "전환은 사람이 한다" in guide
