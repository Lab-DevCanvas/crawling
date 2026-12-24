"""
MongoDB 클라이언트 — pymongo(동기) 싱글턴 연결.

역할/범위: 이 파일 하나만 MongoClient를 생성한다. 서비스/리포지토리 계층은 여기서 export하는
`get_db()`만 통해 DB 핸들을 받고, 직접 MongoClient(...)를 새로 만들지 않는다(연결 낭비 방지).

`src/api/` 안이 아니라 `src/infra/`에 있는 이유: API 서버(`src/api/deps.py`, `src/api/main.py`)와
API 서버 없이 단독 실행되는 배치 스크립트(`scripts/run_collectors.py` 등)가 같은 연결 지점을
써야 하는데, 스크립트가 `src.api`를 import하면 계층 방향이 뒤집힌다
(`scripts/check_layer_imports.py`가 강제하는 규칙). 저장 기술을 아는 코드는 전부 `src/infra/`에
둔다는 규칙(`docs/layer-responsibilities.md`)과도 일치한다.

동기 드라이버(pymongo)를 선택한 이유: collector 계층이 전부 동기 코드(httpx 동기 호출)이고, 데모 단계의
CRUD 트래픽 규모에서 async(motor) 도입 이득이 크지 않다고 판단(문서화 시점 확정, docs/mongodb-schema.md
"드라이버 선택" 절 참고). FastAPI는 동기 엔드포인트를 자동으로 threadpool에서 실행하므로 별도 조치 없이도
이벤트 루프를 막지 않는다. 트래픽이 늘어나 async 전환이 필요해지면 이 파일만 motor로 교체하면 된다 —
서비스/리포지토리 계층은 이 파일이 제공하는 인터페이스(get_db)만 알고 있어 교체 영향이 이 파일에 갇힌다.
"""

import logging
from functools import lru_cache
from typing import Final

from pymongo import MongoClient
from pymongo.database import Database

from src.core.types.persistence.keyword_search import (
    KEYWORD_SEARCH_FIELD_WEIGHTS,
    KEYWORD_SEARCH_FIELDS,
)
from src.infra.mongo_trail import CommandTrail
from src.shared.config import get_settings

logger = logging.getLogger("taco_infocroll.api")

# 데이터 계약의 필수 필드를 DB 제약과 일치시킨다 — 필수 필드 검증이 pydantic(API 요청/응답
# 계층)에만 있고 DB 레벨 제약은 유니크 인덱스뿐이면 API를 거치지 않는 쓰기 경로(수집 배치 등)에서
# 필드 누락을 잡을 수 없다. MongoDB JSON Schema validator로 그 갭을 메운다 —
# `docs/mongodb-schema.md`의 필수 필드 절 참고.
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
    """API 요청 경로의 연결. 서버 선택 제한을 짧게 둔다(기본 pymongo 값은 30초) — DB가 없을 때 요청이
    멈춘 것처럼 보이지 않고 빠르게 에러로 알 수 있게 하기 위함이다."""
    settings = get_settings()
    return MongoClient(
        settings.mongodb_uri,
        serverSelectionTimeoutMS=settings.mongodb_server_selection_timeout_ms,
        event_listeners=[CommandTrail()],
    )


@lru_cache
def get_trace_client() -> MongoClient:
    settings = get_settings()
    return MongoClient(
        settings.search_trace_mongodb_uri or settings.mongodb_uri,
        serverSelectionTimeoutMS=1500,
        connectTimeoutMS=1500,
        socketTimeoutMS=1500,
    )


def get_trace_db() -> Database:
    return get_trace_client()[get_settings().mongodb_db_name]


def get_db() -> Database:
    """FastAPI Depends()에서 사용하는 DB 핸들 provider."""
    settings = get_settings()
    return get_client()[settings.mongodb_db_name]


@lru_cache
def get_batch_client() -> MongoClient:
    """배치 경로의 연결. 기다릴 사용자가 없으므로 드라이버 기본값 수준으로 기다린다 — 짧은 제한은 첫
    응답이 조금만 늦어도 그 소스의 회차를 통째로 잃게 한다."""
    settings = get_settings()
    return MongoClient(
        settings.mongodb_uri,
        serverSelectionTimeoutMS=settings.mongodb_batch_server_selection_timeout_ms,
    )


def get_batch_db() -> Database:
    """`scripts/`의 배치 진입점이 쓰는 DB 핸들."""
    settings = get_settings()
    return get_batch_client()[settings.mongodb_db_name]


def ensure_indexes(db: Database | None = None) -> None:
    """앱 시작 시 1회 호출 — common_activities의 (source, source_native_id) 복합 유니크 인덱스와
    필수 필드 검증기(validator)가 없으면 생성한다(있으면 no-op). 애플리케이션 코드의 upsert
    로직뿐 아니라 DB 레벨에서도 중복/필수 필드 누락을 막아, 버그나 동시 실행으로 인한 잘못된
    삽입까지 방어한다(docs/mongodb-schema.md 참고).

    raw_<source> 컬렉션의 유니크 인덱스는 여기서 만들지 않는다 — RawRepository.__init__()이
    인스턴스화 시점에 자체적으로 만든다(src/infra/repositories/raw_repository.py).

    세션 컬렉션의 TTL 인덱스는 **여기서 만들지 않는다.** 이 함수는 수집 cron
    (`scripts/run_collectors.py`)과 재색인 스크립트가 **예외를 감싸지 않고** 부르므로, 여기에
    인증용 인덱스를 넣으면 그 생성이 실패할 때 인증과 무관한 배치가 함께 죽는다 — 수집의 성공이
    인증 기능에 묶이는 것은 그 배치가 받아들일 이유가 없는 결합이다. 그 인덱스는 API 기동 경로가
    만든다(`src/api/main.py`의 lifespan — 거기서는 실패가 경고로 끝난다).
    """
    db = db if db is not None else get_db()
    db["common_activities"].create_index(
        [("source", 1), ("source_native_id", 1)],
        unique=True,
        name="uniq_source_source_native_id",
    )
    _ensure_common_activity_validator(db)
    _ensure_search_indexes(db)
    if get_settings().ai_index_events_enabled:
        from src.infra.repositories.search_event_repository import SearchEventRepository

        SearchEventRepository(db).initialize()


#: 검색·목록 조회가 쓰는 인덱스의 이름 — **보고하는 쪽의 단일 출처**.
#:
#: 만드는 일은 아래 함수가 하고(키와 옵션이 필요하다), 이 이름 목록은 "다 생겼는가"를 묻는 쪽이
#: 읽는다. 전에는 그 목록이 재색인 스크립트와 그 시험에 각각 적혀 있어, 인덱스를 더해도 보고에는
#: 나타나지 않았다. 목록과 실제로 만들어진 것이 어긋나지 않는지는 시험이 본다.
SEARCH_INDEX_NAMES: Final = (
    "idx_text_search",
    "idx_category",
    "idx_main_category",
    "idx_sub_categories",
    "idx_regions",
    "idx_period_status",
    "idx_period_range",
    "idx_publish_status",
    "idx_last_seen_at",
)


def _ensure_search_indexes(db: Database) -> None:
    """키워드·필터 검색을 위한 네이티브 MongoDB 인덱스. 별도 검색 엔진(Elasticsearch 등)을 두지
    않고 이 컬렉션 위에 직접 인덱스를 건다 — Atlas M0(무료 티어)도 `$text` 인덱스와 일반 인덱스를
    그대로 지원하므로 추가 비용 없이 "제목·기관·요약은 텍스트 색인, 날짜·지역·카테고리는 필터
    필드"라는 검색 설계를 충족한다(`docs/mongodb-schema.md`의 검색 인덱스 절 참고).
    인덱스 생성은 이미 있는 문서를 건드리지 않고 멱등적이라(같은 이름으로
    재호출해도 no-op) 매 앱 기동/매 collector 실행마다 호출해도 안전하다 — 별도의 "인덱서
    워커"가 색인 상태를 동기화할 필요가 없다(쓰기 자체가 인덱스도 함께 갱신하는 MongoDB의
    기본 동작).

    텍스트 인덱스는 컬렉션당 하나만 만들 수 있어 키워드 검색 대상 필드를 하나의 복합 텍스트
    인덱스로 묶는다. 그 필드 목록과 가중치는 여기서 다시 나열하지 않고
    `src/core/types/persistence/keyword_search.py`의 단일 출처를 읽는다 — 쿼리 쪽 정규식 폴백이
    보는 필드 집합과 어긋나지 않게 하기 위함이다. `default_language="none"`을 쓰는 이유: MongoDB의 언어별
    스테밍/불용어 제거 목록에 한국어가 없어 지원되지 않는 language 문자열을 넘기면 에러가 나고,
    "none"은 모든 언어에 안전하게 적용되면서 스테밍 없이 공백/구두점 기준 토큰화만 수행해 한국어
    텍스트에도 (완벽하진 않지만) 합리적으로 동작한다."""
    col = db["common_activities"]
    col.create_index(
        [(field, "text") for field in KEYWORD_SEARCH_FIELDS],
        name="idx_text_search",
        default_language="none",
        weights=dict(KEYWORD_SEARCH_FIELD_WEIGHTS),
    )
    # 날짜·지역·카테고리 필터는 각각 단일 필드 인덱스로 충분하다(조합 필터는 검색 API가 실제로
    # 어떤 조합을 자주 쓰는지 관찰한 뒤 복합 인덱스로 최적화해도 늦지 않다 — 지금은 각 필드가
    # 독립적으로도 자주 걸릴 후보라 단일 인덱스부터).
    col.create_index("main_category", name="idx_main_category")
    col.create_index("sub_categories", name="idx_sub_categories")
    col.create_index("category", name="idx_category")
    col.create_index("regions", name="idx_regions")
    col.create_index("period_status", name="idx_period_status")
    col.create_index([("period_start", 1), ("period_end", 1)], name="idx_period_range")
    # publish_status — 비노출/삭제/취소를 검색 결과에 반영하는 기본 필터. 검색은
    # 항상 publish_status=PUBLISHED만 대상으로 하므로(예외: 관리자 include_unpublished) 이 인덱스가
    # find_many()/search 경로 대부분에서 쓰인다.
    col.create_index("publish_status", name="idx_publish_status")
    # 목록 조회의 **기본 정렬 키**다(`ActivitySearchRepository.find_many`가 `last_seen_at` 내림차순
    # 으로 돌려준다). 인덱스가 없으면 필터로 좁힌 집합을 매번 메모리에서 정렬하고, 그 비용은
    # 문서 수에 비례한다 — 평가 작업대가 원장 전체를 쪽 단위로 훑기 시작하면 그것이 드러난다.
    col.create_index([("last_seen_at", -1)], name="idx_last_seen_at")


def _ensure_common_activity_validator(db: Database) -> None:
    """`common_activities`에 필수 필드 JSON Schema validator를 건다(collMod).

    `validationLevel="moderate"`를 쓴다 — 이미 이 필드 집합을 만족하는 문서(대부분의 문서,
    `ActivityRepository.upsert_one()`을 거친 것)에 대한 이후 쓰기만 검증하고, 아직 이 검증기가
    생기기 전에 저장된 레거시 문서(있다면)는 다시 upsert되기 전까지 그대로 둔다 — 이 저장소
    전반의 "레코드 없음/구버전 문서 = 즉시 깨뜨리지 않는다" 원칙과 동일하다
    (`docs/mongodb-schema.md`의 필수 필드 절, `CommonActivity.publish_status` 기본값 설계와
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
