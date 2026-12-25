"""한국어 공고의 낱말 순위 — 글자 두 개씩 끊은 조각으로 점수(BM25)를 매긴다.

역할/범위: 이미 읽은 공고 필드로 색인을 만들고 질문에 순위를 돌려준다. 무엇을 읽어 오는지와 언제
다시 만드는지는 `src/infra/search_catalog.py`가 맡는다. 저장소·네트워크에 접근하지 않는다.

## 왜 낱말이 아니라 두 글자 조각인가

한국어는 조사와 합성어 때문에 공백으로 끊은 말이 서로 맞지 않는다. 원문의 "청년월세지원"이나
"해커톤을"은 질문의 "월세", "해커톤"과 다른 낱말이 된다. 두 글자씩 끊으면 둘 다 "월세", "해커"를
공유한다. 형태소 분석기와 견준 결과는 같았고(docs/rag-search-comparison.md), 분석기는 100MB가
넘는 사전을 상주시킨다. 그래서 사전이 필요 없는 쪽을 쓴다.

영문·숫자는 끊지 않는다. `IT`가 `item`과 맞으면 안 된다.
"""

from __future__ import annotations

import math
import re
from array import array
from collections import Counter
from collections.abc import Iterable, Sequence

#: 단어 빈도의 포화 속도와 글 길이 보정. BM25가 흔히 쓰는 값이고 따로 맞추지 않았다.
_K1 = 1.2
_B = 0.75

_RUNS = re.compile(r"[가-힣]+|[a-z0-9+#]+")


def pieces(text: str) -> list[str]:
    """글을 색인 조각으로 끊는다. 색인과 질문이 **같은 함수**를 써야 서로 맞는다."""
    result: list[str] = []
    for run in _RUNS.findall(text.casefold()):
        if len(run) == 1 or not "가" <= run[0] <= "힣":
            result.append(run)
        else:
            result.extend(run[i : i + 2] for i in range(len(run) - 1))
    return result


class LexicalIndex:
    """공고 번호(입력 순서)로 답하는 읽기 전용 색인."""

    def __init__(self, documents: Iterable[Sequence[tuple[str, int]]]):
        """공고마다 `(글, 비중)` 목록을 받는다. 비중 4는 그 글이 네 번 나온 것과 같다."""
        self._postings: dict[str, tuple[array, array]] = {}
        lengths: list[int] = []
        for number, fields in enumerate(documents):
            counts: Counter[str] = Counter()
            for text, weight in fields:
                for piece in pieces(text):
                    counts[piece] += weight
            lengths.append(counts.total())
            for piece, count in counts.items():
                numbers, frequencies = self._postings.setdefault(piece, (array("I"), array("I")))
                numbers.append(number)
                frequencies.append(count)
        average = (sum(lengths) / len(lengths) if lengths else 0) or 1
        self._norms = array("f", (_K1 * (1 - _B + _B * n / average) for n in lengths))

    def __len__(self) -> int:
        return len(self._norms)

    def scores(self, query: str) -> dict[int, float]:
        """질문 조각이 하나라도 든 공고의 점수. 드문 조각일수록 크게 센다."""
        total = len(self._norms)
        result: dict[int, float] = {}
        for piece in dict.fromkeys(pieces(query)):
            if piece not in self._postings:
                continue
            numbers, frequencies = self._postings[piece]
            rarity = math.log(1 + (total - len(numbers) + 0.5) / (len(numbers) + 0.5))
            for number, count in zip(numbers, frequencies, strict=True):
                gain = rarity * count * (_K1 + 1) / (count + self._norms[number])
                result[number] = result.get(number, 0.0) + gain
        return result
