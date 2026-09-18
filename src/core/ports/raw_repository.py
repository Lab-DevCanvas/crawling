"""
RawRepositoryPort — `RawService`가 실제로 호출하는 `RawRepository` 메서드의 추상 인터페이스.

`src/core/ports/activity_repository.py`와 동일한 목적/설계 근거(`docs/architecture.md` 참고).
`find_many_typed()`/`find_by_native_id_typed()`의 반환값은 소스마다 다른 dataclass
(`src/core/types/persistence/raw/*.py`)로 동적으로 정해지므로(`RAW_DTO_MAP` 참고), 구체 클래스와
동일하게 특정 타입으로 좁히지 않고 `Any`로 선언한다(`RawService.list_items()`/`get_item()`이
`dataclasses.asdict()`로 바로 넘기므로 `object`로는 mypy가 `DataclassInstance` 프로토콜을
만족시키지 못한다고 판단해 타입 에러가 난다 — 구체 클래스의 무타입 반환과 실질적으로 동일한
느슨함을 Port에서도 유지한다).
"""

from typing import Any, Protocol


class RawRepositoryPort(Protocol):
    def find_many_typed(self, *, skip: int = 0, limit: int = 50) -> tuple[list[Any], int]: ...

    def find_by_native_id_typed(self, native_id: str) -> Any | None: ...

    def find_by_native_id(self, native_id: str) -> dict | None: ...

    def delete_by_native_id(self, native_id: str) -> bool: ...

    def list_versions(self, native_id: str) -> list[dict]: ...

    def has_version(self, native_id: str, version: int) -> bool: ...

    def restore_version(self, native_id: str, version: int) -> bool: ...
