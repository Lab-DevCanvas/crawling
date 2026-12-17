"""
pytest 공통 fixture.

역할/범위: 테스트 전체가 공유하는 fixture(가짜 MongoDB, FastAPI TestClient)만 여기 둔다. 개별 테스트
파일에만 필요한 fixture는 각 테스트 파일에 둔다(불필요한 공용화 금지 — docs/testing.md 원칙).

실제 MongoDB를 띄우지 않고 mongomock으로 대체한다 — 팀원이 로컬에 Mongo를 설치하지 않고도
`pytest`만으로 API 레이어를 검증할 수 있게 하기 위함(데모/온보딩 속도 우선). 실제 Mongo 고유 동작(복제,
트랜잭션 등)까지 검증해야 하는 테스트가 생기면 그때 별도 마커(예: @pytest.mark.real_db)로 분리한다.
"""

import socket

import mongomock
import pytest
from fastapi.testclient import TestClient

from src.api.main import app
from src.infra import db as db_module
from src.shared.config import get_settings

#: 이 기계 안에서 끝나는 주소. 막지 않는다.
#:
#: `asyncio`는 Windows에서 **loopback 소켓쌍으로 이벤트 루프를 깨운다** — 이것까지 막으면 비동기
#: 테스트가 통째로 깨진다(실제로 수백 건이 깨졌다). 막아야 하는 것은 저장소 바깥으로 나가는
#: 호출이다.
_LOCAL_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "0.0.0.0", ""})  # noqa: S104


def _stays_in_the_machine(address: object) -> bool:
    """그 주소가 이 기계 안에서 끝나는가."""
    if not isinstance(address, tuple) or not address:
        # 유닉스 소켓 등 — 바깥으로 나가지 않는다.
        return True
    host = address[0]
    return not isinstance(host, str) or host in _LOCAL_HOSTS


def _blocking(original):
    """바깥으로 나가는 호출만 거절하고, 나머지는 원래대로 흘려보낸다."""

    def guarded(*arguments, **keywords):
        # `socket.connect(addr)`는 첫 인자가 소켓, `create_connection(addr)`는 주소다.
        address = next((value for value in arguments if not isinstance(value, socket.socket)), None)
        if _stays_in_the_machine(address):
            return original(*arguments, **keywords)
        raise RuntimeError(
            f"테스트가 실제 네트워크로 나가려 했다({address!r}) — 바깥 호출은 대역으로 바꾼다"
            "(docs/testing.md). 정말 나가야 하면 `@pytest.mark.allow_network`를 붙인다."
        )

    return guarded


def _accept_sort(original):
    """드라이버가 묶음 쓰기에 새로 넘기는 `sort`를 받아 준다. 대역은 이 인자를 모르고, 정렬을 지정한
    쓰기를 흉내 내지도 못하므로 값이 있으면 거절한다."""

    def add_update(*arguments, sort=None, **keywords):
        assert sort is None, "mongomock은 묶음 쓰기의 정렬을 지원하지 않는다"
        return original(*arguments, **keywords)

    return add_update


mongomock.collection.BulkOperationBuilder.add_update = _accept_sort(
    mongomock.collection.BulkOperationBuilder.add_update
)


@pytest.fixture(autouse=True)
def no_outbound_network(monkeypatch, request):
    """테스트가 **저장소 바깥으로 말을 걸지 못하게** 막는다.

    `docs/testing.md`는 `tests/unit/`에 "네트워크·실제 DB 모두 없음"을 적어 두었다. 그런데 그것을
    **강제하는 것이 없었다** — 그래서 이 저장소의 배포 리허설이 실제 클라우드 API를 두 번
    호출했다. 규칙이 글로만 있으면 지켜지는지는 사람이 매번 확인해야 한다.

    막는 것은 **이 프로세스가 바깥으로 거는 연결**이다. 이 기계 안에서 끝나는 것은 통과시킨다
    (이유는 `_LOCAL_HOSTS`에 있다). 자식 프로세스는 자기 소켓을 쓰므로 여기서 막히지 않는다 —
    그쪽은 `PATH`를 좁혀 진짜 명령 자체가 보이지 않게 막는다(`tests/deploy/`).

    열어야 할 때는 `@pytest.mark.allow_network`를 붙인다. 유예가 아니라 **그 테스트가 바깥에
    말을 건다는 선언**이고, 붙은 자리는 검색으로 전부 드러난다.
    """
    if request.node.get_closest_marker("allow_network"):
        yield
        return

    monkeypatch.setattr(socket.socket, "connect", _blocking(socket.socket.connect))
    monkeypatch.setattr(socket.socket, "connect_ex", _blocking(socket.socket.connect_ex))
    monkeypatch.setattr(socket, "create_connection", _blocking(socket.create_connection))
    yield


@pytest.fixture(autouse=True)
def database_fails_fast(monkeypatch):
    """대역으로 바꾸지 못한 저장소 호출이 **기다리지 않고 바로 실패하게** 한다.

    `no_outbound_network`가 소켓을 막아도 pymongo는 바로 포기하지 않는다 — 서버 선택 제한
    (요청 경로 5초, 배치 경로 30초)이 다 지나야 실패한다. 그 사이 시험은 **통과하면서** 그
    시간을 전부 쓴다. 담기 실패를 삼키는 자리(감사 기록, 지표 회차)가 그런 자리라, 아무도
    모르는 채 전체 묶음의 절반 가까이가 기다림이었다.

    제한을 테스트에서만 20밀리초로 줄인다. **결과는 같다** — 닿지 못하면 `PyMongoError`다.
    바뀌는 것은 그 결론에 이르는 시간뿐이다. 진짜로 저장소가 필요한 시험은 가짜 DB를 꽂으므로
    이 값에 닿지 않는다.

    `lru_cache`를 비우는 이유: 앞선 시험이 만든 클라이언트가 남아 있으면 그것이 들고 있는 옛
    제한이 계속 쓰인다.
    """
    monkeypatch.setenv("MONGODB_SERVER_SELECTION_TIMEOUT_MS", "20")
    monkeypatch.setenv("MONGODB_BATCH_SERVER_SELECTION_TIMEOUT_MS", "20")
    for factory in (db_module.get_client, db_module.get_batch_client, db_module.get_trace_client):
        factory.cache_clear()
    yield
    for factory in (db_module.get_client, db_module.get_batch_client, db_module.get_trace_client):
        factory.cache_clear()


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


@pytest.fixture(autouse=True)
def _no_politeness_waiting(monkeypatch):
    """요청 간격을 0으로 둔다 — 시험은 상대 서버에 요청하지 않는다.

    이 간격(기본 0.2초)은 **상대 서버의 레이트리밋을 지키기 위한 값**이다. 시험은 저장된
    응답을 읽으므로 지켜야 할 상대가 없는데, 그 기다림은 그대로 일어난다 — 한 파일에서만
    99번 자고 20초를 썼다(전체 시험 시간의 상당 부분이었다).

    값을 지우는 것이 아니라 **환경변수로 덮는다**: 정책이 어디서 오는지는 그대로 두고
    (`Settings` 한 곳), 시험 환경에서만 0이 된다. 간격이 정책대로 전달되는지는
    `test_collector_http.py`가 설정값과 견주어 따로 본다 — 그래서 이 덮어쓰기가 그 검사를
    무력화하지 않는다.
    """
    monkeypatch.setenv("COLLECTOR_REQUEST_INTERVAL_SECONDS", "0")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def pytest_addoption(parser):
    """`--require-bash` — 배포 리허설을 **건너뛰지 못하게** 한다.

    왜 깃발인가: 그 리허설은 쓸 수 있는 bash가 없으면 건너뛴다(사람의 Windows 기계에는 없을 수
    있다). 그런데 자동 검증 환경에서 조용히 건너뛰어지면 **초록불만 남고 배포 스크립트는 아무
    검증도 받지 않는다.** 그래서 CI는 이 깃발을 주고, 없으면 실패로 드러낸다.

    환경변수로 판정하지 않는 이유: 이 저장소는 환경변수를 `Settings` 한 곳에서만 읽는다. 그것은
    유예할 규칙이 아니라 규칙의 정의이므로, 대신 **부르는 쪽이 명시**하게 한다.
    """
    parser.addoption(
        "--require-bash",
        action="store_true",
        default=False,
        help="배포 리허설이 bash를 못 찾으면 건너뛰지 않고 실패한다 (CI에서 쓴다)",
    )
