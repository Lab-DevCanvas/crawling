"""
RawDocumentReaderPort — 정제 배치(`src/core/services/refinement/refinement_runner.py`)가 공통 활동 문서에
대응하는 원본(raw) 문서를 읽기 위한 추상 인터페이스. `src/core/ports/activity_repository.py`와
동일한 목적/설계 근거(`docs/architecture.md` 참고).

`src/core/ports/raw_repository.py`의 `RawRepositoryPort`와 달리 `source`를 인자로 받는다 —
정제 배치는 처리 중인 문서의 소스가 실행 시점에 정해지므로 소스별 저장소를 그때그때 골라야
한다. 어떤 소스가 어느 컬렉션에 대응하는지는 구현체(`src/infra/raw_document_reader.py`)만 안다.
"""

from typing import Protocol


class RawDocumentReaderPort(Protocol):
    def find_raw_documents(self, source: str, ids: list[str]) -> dict[str, dict]:
        """한 소스의 최신 원문을 고유 ID별로 읽는다."""
        ...

    def find_raw_document(self, source: str, native_id: str) -> dict | None:
        """해당 소스의 원본 문서를 소스 고유 ID로 찾는다. 없으면 None."""
        ...
