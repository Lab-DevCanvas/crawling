"""자르는 전략들과 그 등록표.

## 왜 등록표인가

이름이 곧 분기여야 한다. "쓸 수 있는 이름의 목록"만 두고 조립이 이름을 보지 않으면, 선언에
다른 이름을 적어도 **같은 전략이 돌면서 모든 관문이 통과한다** — 그러면 비교가 "차이 없음"을
말하고, 그것이 가장 알아채기 어려운 실패다. 그래서 목록이 아니라 **만드는 함수의 표**로 둔다.

## 모르는 이름은 조용히 넘기지 않는다

선언 파서는 이름이 비었는지만 본다(구현 목록을 알면 선언만 검사하려는 도구가 도메인 전체를
끌고 와야 한다). 그래서 **아는 이름인지 보는 것은 여기**이고, 모르면 거절한다.
"""

from collections.abc import Callable
from typing import Final

from src.core.ports.chunking import ChunkerPort
from src.core.types.ai_search import SearchCandidate
from src.shared.config.variants import CHUNK_STRATEGY_CHAR


class CharChunker:
    """글자 수로 자른다 — 지금 운영에서 도는 방식.

    근거(구조화 필드 묶음과 원문 앞부분)를 줄바꿈으로 이어붙인 뒤 고정 크기로 자르고, 조각이
    경계에서 끊기는 것을 줄이려고 보폭을 크기보다 짧게 둔다(차이가 곧 겹침이다).

    크기·보폭은 **이 전략의 정체**다. 바꾸면 모든 청크 ID가 달라지므로 새 세대로 다시 색인해야
    하고, 그 사실은 `tests/unit/test_chunking_contract.py`의 골든이 마주하게 만든다.
    """

    name = CHUNK_STRATEGY_CHAR
    size: Final = 1600
    stride: Final = 1400

    async def cut(self, candidate: SearchCandidate) -> list[str]:
        text = "\n".join(evidence.original_quote for evidence in candidate.evidence)
        return [text[offset : offset + self.size] for offset in range(0, len(text), self.stride)]


#: 이름 → 만드는 함수. 새 전략을 더할 때 한 줄을 더하고, 그 줄이 그대로 조립에 쓰인다.
CHUNKERS: Final[dict[str, Callable[[], ChunkerPort]]] = {
    CharChunker.name: CharChunker,
}


def build_chunker(name: str) -> ChunkerPort:
    """선언이 고른 전략을 만든다. 모르는 이름은 거절한다."""
    factory = CHUNKERS.get(name)
    if factory is None:
        known = ", ".join(sorted(CHUNKERS))
        raise ValueError(f"모르는 청킹 전략 '{name}' — 쓸 수 있는 것: {known}")
    return factory()
