"""
MongoRawDocumentReader — `RawDocumentReaderPort`(`src/core/ports/raw_document_reader.py`)의
MongoDB 구현체.

역할/범위: MongoDB 핸들 하나를 들고 있다가 소스명을 받아 그 소스의 `RawRepository`를 만들어
단건·묶음 조회를 위임하는 얇은 어댑터다. 읽기 경로에서는 인덱스를 생성하지 않는다.
정제 배치가 "어떤 raw 문서를 언제 읽는지"는
`src/core/services/refinement/refinement_runner.py`가 정하고, 여기서는 소스 → 컬렉션 대응만 안다.
"""

from pymongo.database import Database

from src.infra.repositories.raw_repository import RawRepository


class MongoRawDocumentReader:
    def __init__(self, db: Database):
        self._db = db

    def find_raw_documents(self, source: str, ids: list[str]) -> dict[str, dict]:
        return RawRepository(self._db, source, ensure_indexes=False).find_by_native_ids(ids)

    def find_raw_document(self, source: str, native_id: str) -> dict | None:
        return RawRepository(self._db, source, ensure_indexes=False).find_by_native_id(native_id)
