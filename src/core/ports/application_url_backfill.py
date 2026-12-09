"""지원 URL 보충 배치가 사용하는 원본 조회·조건부 보충 계약."""

from typing import Protocol


class ApplicationUrlRawRepository(Protocol):
    def application_url_candidates(
        self, *, today: str, include_expired: bool, after: str, limit: int
    ) -> list[dict]: ...

    def fill_application_url(self, native_id: str, url: str | None) -> dict: ...


class ApplicationUrlActivityRepository(Protocol):
    def fill_application_url(
        self, source: str, native_id: str, url: str, *, dry_run: bool
    ) -> str: ...
