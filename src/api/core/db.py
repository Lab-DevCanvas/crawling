"""
MongoDB 클라이언트 — pymongo(동기) 싱글턴 연결.

역할/범위: 이 파일 하나만 MongoClient를 생성한다. 서비스/리포지토리 계층은 여기서 export하는
`get_db()`만 통해 DB 핸들을 받고, 직접 MongoClient(...)를 새로 만들지 않는다(연결 낭비 방지).

동기 드라이버(pymongo)를 선택한 이유: collector 계층이 전부 동기 코드(httpx 동기 호출)이고, 데모 단계의
CRUD 트래픽 규모에서 async(motor) 도입 이득이 크지 않다고 판단(문서화 시점 확정, docs/mongodb-schema.md
"드라이버 선택" 절 참고). FastAPI는 동기 엔드포인트를 자동으로 threadpool에서 실행하므로 별도 조치 없이도
이벤트 루프를 막지 않는다. 트래픽이 늘어나 async 전환이 필요해지면 이 파일만 motor로 교체하면 된다 —
서비스/리포지토리 계층은 이 파일이 제공하는 인터페이스(get_db)만 알고 있어 교체 영향이 이 파일에 갇힌다.
"""

from functools import lru_cache

from pymongo import MongoClient
from pymongo.database import Database

from src.api.core.config import get_settings


@lru_cache
def get_client() -> MongoClient:
    settings = get_settings()
    # serverSelectionTimeoutMS를 짧게 잡는다(기본 pymongo 값은 30초) — 로컬 데모에서 MongoDB가 아직
    # 안 떠 있을 때 앱이 30초씩 멈춘 것처럼 보이지 않고 빠르게 에러로 알 수 있게 하기 위함.
    return MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=settings.mongodb_server_selection_timeout_ms)


def get_db() -> Database:
    """FastAPI Depends()에서 사용하는 DB 핸들 provider."""
    settings = get_settings()
    return get_client()[settings.mongodb_db_name]


def ensure_indexes() -> None:
    """앱 시작 시 1회 호출 — 필수 인덱스가 없으면 생성한다(있으면 no-op).

    - common_activities: (source, source_native_id) 복합 유니크 인덱스 — 중복 저장 방지의 실제 강제 지점.
      애플리케이션 코드의 upsert 로직뿐 아니라 DB 레벨에서도 중복을 막아, 버그나 동시 실행으로 인한
      중복 삽입까지 방어한다(docs/mongodb-schema.md 참고).
    - raw_<source> 컬렉션: 사이트별 raw 컬렉션도 동일하게 source_native_id 단일 필드에 유니크 인덱스를 둔다
      (raw 컬렉션 안에서는 source가 이미 컬렉션명으로 고정되므로 복합키가 필요 없음).
    """
    db = get_db()
    db["common_activities"].create_index(
        [("source", 1), ("source_native_id", 1)],
        unique=True,
        name="uniq_source_source_native_id",
    )
