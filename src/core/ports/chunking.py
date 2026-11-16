"""
ChunkerPort — 공고의 근거를 **어떻게 자를지**의 계약.

왜 Port인가: 자르는 방식이 검색 품질을 크게 가르는데, 지금은 한 가지 방식이 색인 코드 안에
상수로 박혀 있어 다른 방식을 재 볼 수 없다. 자르는 쪽을 갈아끼울 수 있게 하는 것이 이 계약의
목적이다.

왜 단계(`src/core/ports/ai_search.py`)에 두지 않는가: 그 Port들은 **요청 하나를 처리하는 자리**
이고, 자르는 일은 색인 배치만 한다. 요청 경로가 쓰지 않는 것을 그 목록에 넣으면 조립표에
아무도 부르지 않는 배선을 등록해야 한다. 선언에서는 모델·차원과 **같은 급**으로 적는다
(`[variants.<이름>.index]`) — 셋 모두 "이 벡터가 무엇인가"를 말한다.

왜 비동기인가: 맥락을 붙이는 전략은 자르는 동안 공급자를 부른다. 지금 쓰는 전략은 부르지
않지만, 계약을 나중에 비동기로 바꾸면 그때 모든 호출자를 고쳐야 한다.

**청크 ID는 이 계약이 만들지 않는다.** ID 모양(`{공고}:{전략}:{내용 해시}`)은 임베딩 캐시의
키라서 한 곳에서만 만들어야 한다(`src/core/services/search_indexing.py`). 전략은 "어떻게
자르는가"와 "자기 이름"만 정한다.
"""

from typing import Protocol

from src.core.types.ai_search import SearchCandidate


class ChunkerPort(Protocol):
    #: 선언(`index.chunker`)에 적는 이름이자 청크 ID의 전략 칸이고, 세대 행에 적히는 값이다.
    #: 셋이 같은 값이어야 한다 — 다르면 캐시가 미스가 되거나 전략이 섞인 세대가 생긴다.
    name: str

    async def cut(self, candidate: SearchCandidate) -> list[str]:
        """공고 하나의 근거를 조각들로 자른다. 순서는 보존한다."""
        ...
