"""원본 상세와 공통 표시 내용의 보충 저장 계약. 구현은 저장 계층에 둔다."""

from typing import Protocol


class DetailRawRepository(Protocol):
    def detail_candidates(self, *, after: str, limit: int) -> list[dict]: ...
    def fill_missing_details(self, native_id: str, patch: dict) -> dict: ...


class DetailActivityRepository(Protocol):
    def fill_collected_content(
        self, source: str, native_id: str, content: dict | None, period: dict, *, dry_run: bool
    ) -> str: ...
