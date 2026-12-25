"""실제 AI 검색 파이프라인이 사용하는 공급자 독립 Port."""

from typing import Protocol

from src.core.types.ai_search import (
    FragmentSelection,
    GeneratedAnswer,
    RelevanceSelection,
    SearchCandidate,
    SearchCommand,
    SearchIntent,
)


class QueryInterpreterPort(Protocol):
    async def interpret(self, command: SearchCommand, as_of: str) -> SearchIntent: ...


class KeywordRetrieverPort(Protocol):
    async def retrieve(self, intent: SearchIntent, limit: int) -> list[SearchCandidate]: ...
    async def within(self, intent: SearchIntent) -> list[str] | None:
        """조건에 맞을 수 있는 공고 번호. 미리 알 수 없으면 `None`이고, 그러면 뽑은 뒤에 거른다."""
        ...

    async def reload(self, ids: list[str]) -> list[SearchCandidate]: ...


class EmbeddingPort(Protocol):
    async def embed(self, text: str, *, document: bool = False) -> list[float]: ...


class VectorRetrieverPort(Protocol):
    async def search(
        self, vector: list[float], limit: int, within: list[str] | None = None
    ) -> list[SearchCandidate]:
        """가까운 공고. `within`이 있으면 **그 안에서만** 찾는다."""
        ...


class RerankerPort(Protocol):
    #: 이 순서가 최종인가. 거짓이면 뒤에서 유형마다 한 자리씩 남겨 둔다.
    final_order: bool

    async def rerank(
        self, query: str, candidates: list[SearchCandidate], limit: int
    ) -> list[SearchCandidate]:
        """앞자리 `limit`건을 새 순서로 돌려준다. 몇 건까지 볼지는 구현이 정한다.

        빈 목록은 "맞는 공고가 없다"는 판단이다. 순서를 매기지 못했으면 예외로 알린다.
        """
        ...


class GeneratorPort(Protocol):
    async def generate(
        self,
        command: SearchCommand,
        intent: SearchIntent,
        candidates: list[SearchCandidate],
        as_of: str,
    ) -> GeneratedAnswer: ...


class SearchIndexWriterPort(Protocol):
    def cached_embeddings(self) -> dict[str, list[float]]: ...
    def checkpoint(self, chunk_id: str, vector: list[float]) -> None: ...
    def replace(self, records: list[tuple[str, SearchCandidate, list[float]]]) -> None: ...


class RelevancePort(Protocol):
    async def select_relevant(
        self, command: SearchCommand, intent: SearchIntent, candidates: list[SearchCandidate]
    ) -> RelevanceSelection: ...


class RelevanceSelectionPort(Protocol):
    async def select_fragments(self, instructions: str, data: dict) -> FragmentSelection: ...
