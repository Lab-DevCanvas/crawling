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

import logging
from functools import lru_cache

from pymongo import MongoClient
from pymongo.database import Database

from src.api.core.config import get_settings

logger = logging.getLogger("taco_infocroll.api")

# REQ-DA-001 완료조건 "데이터 계약의 필수 필드가 DB 제약과 일치한다" — 지금까지 이 저장소의 필수
# 필드 검증은 pydantic(API 요청/응답 계층)에만 있었고 DB 레벨 제약은 유니크 인덱스뿐이었다(필수
# 필드 자체를 강제하는 제약은 없었음). MongoDB JSON Schema validator로 그 갭을 메운다 —
# `docs/mongodb-schema.md` "REQ-DA-001" 절 참고.
_COMMON_ACTIVITY_VALIDATOR = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": [
            "opportunity_id",
            "source",
            "source_native_id",
            "category",
            "period_status",
            "first_collected_at",
            "last_seen_at",
            "schema_version",
            "processing_version",
        ],
        "properties": {
            "opportunity_id": {"bsonType": "string"},
            "source": {"bsonType": "string"},
            "source_native_id": {"bsonType": "string"},
            "category": {"bsonType": "string"},
            "period_status": {"bsonType": "string"},
            "schema_version": {"bsonType": "int"},
            "processing_version": {"bsonType": "int"},
        },
    }
}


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
    """앱 시작 시 1회 호출 — common_activities의 (source, source_native_id) 복합 유니크 인덱스와
    필수 필드 검증기(validator)가 없으면 생성한다(있으면 no-op). 애플리케이션 코드의 upsert
    로직뿐 아니라 DB 레벨에서도 중복/필수 필드 누락을 막아, 버그나 동시 실행으로 인한 잘못된
    삽입까지 방어한다(docs/mongodb-schema.md 참고).

    raw_<source> 컬렉션의 유니크 인덱스는 여기서 만들지 않는다 — RawRepository.__init__()이
    인스턴스화 시점에 자체적으로 만든다(src/common/repositories/raw_repository.py).
    """
    db = get_db()
    db["common_activities"].create_index(
        [("source", 1), ("source_native_id", 1)],
        unique=True,
        name="uniq_source_source_native_id",
    )
    _ensure_common_activity_validator(db)


def _ensure_common_activity_validator(db: Database) -> None:
    """REQ-DA-001 — `common_activities`에 필수 필드 JSON Schema validator를 건다(collMod).

    `validationLevel="moderate"`를 쓴다 — 이미 이 필드 집합을 만족하는 문서(대부분의 문서,
    `ActivityRepository.upsert_one()`을 거친 것)에 대한 이후 쓰기만 검증하고, 아직 이 검증기가
    생기기 전에 저장된 레거시 문서(있다면)는 다시 upsert되기 전까지 그대로 둔다 — 이 저장소
    전반의 "레코드 없음/구버전 문서 = 즉시 깨뜨리지 않는다" 원칙과 동일하다
    (`docs/mongodb-schema.md` "REQ-DA-001" 절, `CommonActivity.publish_status` 기본값 설계와
    같은 논리).

    `db.command("collMod", ...)`는 실제 MongoDB(Atlas 포함)에서만 지원된다 — 테스트에서 쓰는
    `mongomock`은 이 명령을 지원하지 않아 예외를 던지므로, 여기서 잡아 경고 로그만 남기고
    계속 진행한다(인덱스 생성과 독립적으로 실패해도 나머지 기동을 막지 않음 — `lifespan`이
    `ensure_indexes()` 전체를 이미 한 번 더 감싸는 것과 같은 방어적 설계 원칙)."""
    try:
        db.command(
            "collMod",
            "common_activities",
            validator=_COMMON_ACTIVITY_VALIDATOR,
            validationLevel="moderate",
            validationAction="error",
        )
    except Exception as e:  # noqa: BLE001 — mongomock 등 validator 미지원 드라이버에서도 기동은 계속돼야 함
        logger.warning("common_activities validator 설정 실패(무시하고 계속 진행함): %s", e)
