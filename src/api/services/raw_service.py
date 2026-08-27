"""
RawService — `/raw/{source}` 조회·삭제 API의 비즈니스 로직 계층.

역할/범위: RawRepository(src/common/repositories/raw_repository.py)의 typed 조회 결과(dataclass)를
API 응답용 dict로 변환하고 페이지네이션 상한을 강제한다. source 값 자체의 유효성은 라우터의
RawSource Enum 경로 파라미터가 먼저 걸러내므로(routers/raw.py) 여기서는 다루지 않는다. 생성/수정
API는 없다(raw는 collector 전용 쓰기 경로) — 삭제만 수동 개입 지점으로 제공한다.
"""

from dataclasses import asdict

from src.common.repositories.raw_repository import RawRepository

MAX_PAGE_SIZE = 100


class RawItemNotFoundError(Exception):
    def __init__(self, native_id: str):
        self.native_id = native_id
        super().__init__(f"raw item not found: {native_id}")


class RawService:
    def __init__(self, repository: RawRepository):
        self._repository = repository

    def list_items(self, *, page: int, page_size: int) -> tuple[list[dict], int]:
        page_size = min(page_size, MAX_PAGE_SIZE)
        skip = max(page - 1, 0) * page_size
        items, total = self._repository.find_many_typed(skip=skip, limit=page_size)
        return [asdict(item) for item in items], total

    def get_item(self, native_id: str) -> dict:
        item = self._repository.find_by_native_id_typed(native_id)
        if item is None:
            raise RawItemNotFoundError(native_id)
        return asdict(item)

    def delete_item(self, native_id: str) -> None:
        """잘못 수집된 원본 항목 하나를 삭제한다. 없는 항목이면 RawItemNotFoundError."""
        deleted = self._repository.delete_by_native_id(native_id)
        if not deleted:
            raise RawItemNotFoundError(native_id)
