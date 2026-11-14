"""돌연변이 수단이 **심을 자리를 아직 찾을 수 있는지** 본다.

`scripts/mutation_sweep.py`는 결함을 심어 보호장치가 막는지 센다. 심는 자리를 **문자열로** 적어
두므로, 코드가 바뀌면 그 문자열이 어긋나 "심을 자리를 찾지 못했다"로 조용히 건너뛴다 — 그러면
세는 수가 줄어든 것을 아무도 모른 채 "잡힘 N / 놓침 0"이 나온다. 가장 나쁜 모양이다: 검사가
사라진 것과 통과가 구별되지 않는다.

그 수단 자체는 느려서 관문이 아니지만(묶음마다 시험을 다시 돈다), **앵커가 살아 있는지**를 보는
것은 파일을 읽는 일이라 빠르다. 그래서 그 조각만 관문에 둔다.
"""

from pathlib import Path

import pytest

from scripts.mutation_sweep import MUTATIONS

ROOT = Path(__file__).resolve().parents[2]


def test_the_sweep_has_mutations():
    assert MUTATIONS, "심을 것이 없으면 그 수단은 0건을 세며 초록이 된다"


@pytest.mark.parametrize(("label", "path", "old", "new", "tests"), MUTATIONS)
def test_every_mutation_can_still_be_planted(label, path, old, new, tests):
    """앵커가 사라지면 그 자리는 더 이상 검사되지 않는다 — 수단을 고치라고 여기서 말한다."""
    source = (ROOT / path).read_text(encoding="utf-8")

    assert source.count(old) >= 1, f"'{label}'을 심을 자리가 {path}에 없다"
    assert old != new, f"'{label}'이 아무것도 바꾸지 않는다"


@pytest.mark.parametrize(("label", "path", "old", "new", "tests"), MUTATIONS)
def test_every_mutation_points_at_tests_that_exist(label, path, old, new, tests):
    """깨지는지 볼 시험이 사라졌으면 그 돌연변이는 늘 '놓침'으로 보고된다."""
    for target in tests.split():
        assert (ROOT / target).exists(), f"'{label}'이 가리키는 {target}이 없다"
