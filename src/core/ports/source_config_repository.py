"""
SourceConfigRepositoryPort — `SourceConfigService`가 실제로 호출하는 `SourceConfigRepository`
메서드의 추상 인터페이스. `src/core/ports/activity_repository.py`와 동일한 목적/설계 근거
(`docs/architecture.md` 참고).

`is_enabled()`는 여기 포함하지 않는다 — `SourceConfigService`가 아니라
`src/core/services/crawl_runner.py`(scripts 경유로 단독 실행되는 오케스트레이션 로직)가 구체 클래스를
직접 사용하는 지점이라, 서비스 계층 Port 계약에는 들어가지 않는다(이 파일 상단 및
`docs/architecture.md` "Port에 넣지 않은 메서드" 절 참고).
"""

from typing import Protocol


class SourceConfigRepositoryPort(Protocol):
    def find_many(self) -> list[dict]: ...

    def find_by_id(self, source_id: str) -> dict | None: ...

    def upsert(self, source_id: str, fields: dict) -> dict: ...

    def set_policy_status(self, source_id: str, policy_status: str) -> dict | None: ...

    def set_enabled(self, source_id: str, enabled: bool) -> dict | None: ...
