"""
SourceConfigRepositoryPort — `SourceConfigService`가 실제로 호출하는 `SourceConfigRepository`
메서드의 추상 인터페이스. `src/core/ports/activity_repository.py`와 동일한 목적/설계 근거
(`docs/architecture.md` 참고).

`is_enabled()`는 여기 포함하지 않는다 — `SourceConfigService`가 호출하지 않기 때문이다. 이
메서드를 쓰는 곳은 수집 배치(`src/core/services/collection/crawl_runner.py`)이고, 그쪽은 별도 Port인
`CrawlStoragePort`(`src/core/ports/crawl_storage.py`)의 `is_source_enabled()`로 같은 기능을
받는다 — Port는 호출자별로 실제 쓰는 메서드만 담는다는 원칙(`docs/architecture.md` 참고).
"""

from typing import Protocol


class SourceConfigRepositoryPort(Protocol):
    def find_many(self) -> list[dict]: ...

    def find_by_id(self, source_id: str) -> dict | None: ...

    def upsert(self, source_id: str, fields: dict) -> dict: ...

    def set_policy_status(self, source_id: str, policy_status: str) -> dict | None: ...

    def set_enabled(self, source_id: str, enabled: bool) -> dict | None: ...
