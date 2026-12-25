"""순위가 있는 결과를 등급으로 잰다 — nDCG.

찾아낸 수만 세면 맞는 공고가 첫째에 있든 열째에 있든 같은 점수가 된다. 사람은 위에서부터 읽으므로
위에 있을수록 크게 센다. 어떤 조합을 쓸지 정하는 근거이지 관문의 지표가 아니다.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence


def ndcg(selected: Sequence[str], grades: Mapping[str, int], *, depth: int) -> float | None:
    """0~1. 맞는 공고가 하나도 없는 질문은 잴 수 없어 `None`이다.

    등급이 없는 공고는 0으로 센다. 아직 보지 않은 것을 빼고 세면 엉뚱한 공고를 낼수록 점수가 오른다.
    """
    best = _gain(sorted(grades.values(), reverse=True)[:depth])
    if not best:
        return None
    return _gain([grades.get(item, 0) for item in selected[:depth]]) / best


def _gain(grades: Sequence[int]) -> float:
    return sum((2**grade - 1) / math.log2(place + 2) for place, grade in enumerate(grades))
