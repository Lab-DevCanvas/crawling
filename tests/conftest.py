"""
pytest 공통 fixture.

역할/범위: 테스트 전체가 공유하는 fixture(가짜 MongoDB, FastAPI TestClient)만 여기 둔다. 개별 테스트
파일에만 필요한 fixture는 각 테스트 파일에 둔다(불필요한 공용화 금지 — docs/testing.md 원칙).

실제 MongoDB를 띄우지 않고 mongomock으로 대체한다 — 팀원이 로컬에 Mongo를 설치하지 않고도
`pytest`만으로 API 레이어를 검증할 수 있게 하기 위함(데모/온보딩 속도 우선). 실제 Mongo 고유 동작(복제,
트랜잭션 등)까지 검증해야 하는 테스트가 생기면 그때 별도 마커(예: @pytest.mark.real_db)로 분리한다.
"""

import mongomock
import pytest
from fastapi.testclient import TestClient

from src.api.main import app
from src.infra import db as db_module
from src.shared.config import get_settings


@pytest.fixture(autouse=True)
def reset_settings_cache():
    """테스트마다 `get_settings()` 캐시를 비운다.

    `get_settings()`는 lru_cache로 Settings 싱글턴을 재사용하므로, 캐시가 남아 있으면 테스트에서
    `monkeypatch.setenv`로 바꾼 환경변수가 반영되지 않고 앞선 테스트의 값이 새어 나간다.
    """
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def fake_db():
    client = mongomock.MongoClient()
    database = client["taco_infocroll_test"]
    database["common_activities"].create_index(
        [("source", 1), ("source_native_id", 1)], unique=True, name="uniq_source_source_native_id"
    )
    return database


@pytest.fixture
def client(fake_db, monkeypatch):
    """fake_db를 주입한 TestClient.

    세 군데를 함께 패치해야 한다:
    1. `app.dependency_overrides` — 라우터가 `Depends(get_db)`로 받는 요청별 DB 핸들.
    2. `db_module.get_db` 자체 — `on_startup`의 `ensure_indexes()`가 Depends를 거치지 않고 직접
       `get_db()`를 호출하기 때문에, 이것도 fake_db를 보도록 바꿔야 실제 Mongo 접속을 시도하지 않는다.
    3. `src.api.main.get_db` — 기동 시 세션 인덱스가 쓰는 직접 임포트도 같은 fake_db를 본다.
    """
    original_get_db = db_module.get_db
    monkeypatch.setattr(db_module, "get_db", lambda: fake_db)
    monkeypatch.setattr("src.api.main.get_db", lambda: fake_db)
    app.dependency_overrides[original_get_db] = lambda: fake_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
