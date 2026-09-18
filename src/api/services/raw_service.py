"""
RawService — `/raw/{source}` 조회·삭제 API의 비즈니스 로직 계층.

역할/범위: RawRepository(src/common/repositories/raw_repository.py)의 typed 조회 결과(dataclass)를
API 응답용 dict로 변환하고 페이지네이션 상한을 강제한다. source 값 자체의 유효성은 라우터의
RawSource Enum 경로 파라미터가 먼저 걸러내므로(routers/raw.py) 여기서는 다루지 않는다. 생성/수정
API는 없다(raw는 collector 전용 쓰기 경로) — 삭제만 수동 개입 지점으로 제공한다.
"""

from dataclasses import asdict

from src.api.errors import NotFoundError
from src.common.repositories.raw_repository import RawRepository

MAX_PAGE_SIZE = 100


class RawItemNotFoundError(NotFoundError):
    def __init__(self, native_id: str):
        self.native_id = native_id
        super().__init__(f"raw item not found: {native_id}")


class RawItemVersionNotFoundError(NotFoundError):
    """`native_id` 자체는 존재하지만, 요청한 `version`이 그 항목의 버전 이력에 없을 때(예: 롤백
    대상 버전 번호를 잘못 지정). `RawItemNotFoundError`("항목 자체가 없음")와 메시지를 구분한다.

    복원 전에는(git history: b38f9af 이전 commit 16ffd2c) `restore_raw_item_version` 라우터가
    `RawItemNotFoundError` 하나로 두 경우("항목이 아예 없음" / "항목은 있지만 그 버전이 없음")를
    뭉뚱그리면서도, 라우터 자체 `HTTPException`에 "raw item or version not found"라는 문구를 따로
    달아 "둘 중 하나"임을 최소한으로나마 알렸다. AppError 중앙화 이후 라우터가 더 이상
    `try/except`로 메시지를 손보지 않게 되면서 이 구분이 `RawItemNotFoundError`의 고정 메시지("raw
    item not found: {native_id}")에 묻혀 사라졌다 — 이 클래스를 새로 만들어 예외 자체에서 다시
    구분한다(리뷰 지적사항)."""

    def __init__(self, native_id: str, version: int):
        self.native_id = native_id
        self.version = version
        super().__init__(
            f"raw item version not found: {native_id} v{version}",
            details={"native_id": native_id, "version": version},
        )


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

    def list_versions(self, native_id: str) -> list[dict]:
        """`native_id`의 버전 이력(과거 버전만, 오래된 순)을 반환한다. 존재하지 않는 native_id면
        RawItemNotFoundError(현재 최신 문서가 없으면 애초에 롤백 대상이 없다는 뜻이라 404로
        응답하는 게 더 명확 — 등록된 적 없는 항목의 "빈 이력"과 구분한다).

        Mongo `_id`(ObjectId)는 JSON으로 직렬화되지 않으므로 응답 전에 제거한다(get_item()이
        typed dataclass 변환으로 이미 이 문제를 피하는 것과 동일한 이유 — 버전 이력 문서는
        dataclass가 없는 raw dict라 여기서 직접 걸러낸다)."""
        if self._repository.find_by_native_id(native_id) is None:
            raise RawItemNotFoundError(native_id)
        versions = self._repository.list_versions(native_id)
        return [{k: v for k, v in doc.items() if k != "_id"} for doc in versions]

    def restore_version(self, native_id: str, version: int) -> None:
        """`native_id`를 과거 `version`으로 되돌린다(REQ-F-028 롤백). 두 가지 404 원인을 구분한다:
        `native_id` 자체가 없으면 RawItemNotFoundError, `native_id`는 있지만 `version`이 그 항목의
        버전 이력에 없으면 RawItemVersionNotFoundError — 중앙 핸들러가 둘 다 404 Problem Details로
        변환하지만 `detail`/`code`가 달라 클라이언트가 원인을 구분할 수 있다(리뷰 지적사항: 이
        구분이 라우터 중심 시절에는 존재했다가 AppError 중앙화 과정에서 한 메시지로 뭉개졌었다).

        존재 확인을 먼저 하는 2단계 방식이라 `restore_version()` 자체의 원자적 조건부 갱신
        (`RawRepository.restore_version()`의 낙관적 잠금)과 사이에 미세한 시간차가 있을 수 있지만
        (그 사이 다른 프로세스가 지워버리는 등), 이 API는 사람이 관리자 화면에서 드물게 트리거하는
        액션이라(모듈 docstring 참고) 그 정도 경합은 무시 가능한 수준이다 — 그런 극단적 경합이
        실제로 발생하면 최종 `restore_version()` 호출이 False를 반환해 여전히 RawItemNotFoundError로
        안전하게 처리된다."""
        if self._repository.find_by_native_id(native_id) is None:
            raise RawItemNotFoundError(native_id)
        if not self._repository.has_version(native_id, version):
            raise RawItemVersionNotFoundError(native_id, version)
        restored = self._repository.restore_version(native_id, version)
        if not restored:
            raise RawItemNotFoundError(native_id)
