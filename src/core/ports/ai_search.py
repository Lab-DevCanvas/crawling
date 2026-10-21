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
    async def reload(self, ids: list[str]) -> list[SearchCandidate]: ...


class EmbeddingPort(Protocol):
    async def embed(self, text: str, *, document: bool = False) -> list[float]: ...


class VectorRetrieverPort(Protocol):
    async def search(self, vector: list[float], limit: int) -> list[SearchCandidate]: ...


class RerankerPort(Protocol):
    async def rerank(
        self, query: str, candidates: list[SearchCandidate], limit: int
    ) -> list[SearchCandidate]: ...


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
