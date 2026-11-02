"""
CollectionFailureService — 수집 실패 기록 조회의 서비스 계층.

역할/범위: 지금은 저장소 조회를 그대로 넘긴다. 라우터가 저장소를 직접 알지 않게 하는 계층 규칙
(`docs/layer-responsibilities.md`)을 지키기 위한 얇은 자리다.
"""

from src.core.ports.collection_failure_repository import CollectionFailureRepositoryPort


class CollectionFailureService:
    def __init__(self, repository: CollectionFailureRepositoryPort):
        self._repository = repository

    def list_failures(self, *, source: str | None, limit: int) -> list[dict]:
        return self._repository.find_recent(source=source, limit=limit)
