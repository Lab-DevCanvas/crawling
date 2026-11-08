"""
평가 작업대 앱의 계약.

이 파일이 고정하는 것은 넷이다 — 화면이 뜨는가, 자기 스펙 경로가 **닫혀** 있는가, 접두사가
컨테이너 목록에서 오는가, 그리고 **원장에 쓰지 않는가**.

마지막 것을 구문 검사로 두지 않는 이유: 쓰기 호출은 `src/infra`에만 있고 라우터·서비스는 그
계층을 import할 수 없어, 작업대 코드를 구문으로 훑으면 쓰기 호출이 **항상 0건**이다. 그런 검사는
통과하지만 아무것도 막지 못한다. 그래서 쓰기를 **기록하는 저장소**를 꽂고 모든 경로를 눌러 본다.
"""

from __future__ import annotations

import mongomock
import pytest
from fastapi.testclient import TestClient

from src.api import workbench as workbench_app
from src.infra import db as db_module
from src.shared.config.containers import CONTAINERS

#: 작업대가 **절대 쓰지 않아야** 하는 컬렉션. 원장이 평가 도구 때문에 바뀌는 일이 원리적으로
#: 불가능해야 한다(docs/evaluation-workbench-plan.md 3절).
LEDGER_PREFIXES = ("common_activities", "raw_", "crawl_jobs", "search_")

_WORKBENCH = next(c for c in CONTAINERS if c.app == "src.api.workbench:app")
PREFIX = (_WORKBENCH.public_path or "").rstrip("/")


class _RecordingCollection:
    """쓰기를 기록하고 읽기는 그대로 넘기는 컬렉션."""

    _WRITES = (
        "insert_one",
        "insert_many",
        "update_one",
        "update_many",
        "replace_one",
        "delete_one",
        "delete_many",
        "find_one_and_update",
        "find_one_and_replace",
        "find_one_and_delete",
        "bulk_write",
        "drop",
    )

    def __init__(self, inner, name: str, log: list[str]):
        self._inner, self._name, self._log = inner, name, log

    def __getattr__(self, attr: str):
        if attr in self._WRITES:
            self._log.append(f"{self._name}.{attr}")
        return getattr(self._inner, attr)


class _RecordingDatabase:
    """컬렉션마다 기록 껍데기를 씌운 데이터베이스."""

    def __init__(self, inner, log: list[str]):
        self._inner, self._log = inner, log

    def __getitem__(self, name: str):
        return _RecordingCollection(self._inner[name], name, self._log)

    def __getattr__(self, attr: str):
        return getattr(self._inner, attr)


@pytest.fixture
def writes() -> list[str]:
    return []


@pytest.fixture
def client(writes, monkeypatch) -> TestClient:
    """작업대 앱의 TestClient — 운영 앱이 아니라 **이 앱**에 묶는다.

    공용 `client` fixture는 운영 앱(`src.api.main`)에 묶여 있어 작업대 경로를 받지 못한다.
    """
    database = mongomock.MongoClient()["workbench_test"]
    recording = _RecordingDatabase(database, writes)
    # 교체의 **열쇠는 원래 함수 객체**다. 먼저 attribute를 바꾸고 나서 그것을 열쇠로 쓰면,
    # 라우터가 import 시점에 붙잡은 원래 함수와 달라져 교체가 걸리지 않는다 — 그러면 시험이
    # 운영 저장소로 나간다(그물망이 실제로 그것을 잡았다).
    original_get_db = db_module.get_db
    monkeypatch.setattr(db_module, "get_db", lambda: recording)
    workbench_app.app.dependency_overrides[original_get_db] = lambda: recording
    with TestClient(workbench_app.app) as made:
        yield made
    workbench_app.app.dependency_overrides.clear()


def test_the_page_opens(client):
    response = client.get(PREFIX)

    assert response.status_code == 200
    assert "평가 작업대" in response.text


def test_the_page_knows_its_prefix_from_the_declaration(client):
    """화면이 자기 경로를 추측하면 nginx 설정이 바뀔 때 조용히 깨진다."""
    assert f'const PREFIX = "{PREFIX}"' in client.get(PREFIX).text


def test_health_answers_for_the_container_check(client):
    """배포 검증과 상시 검증이 컨테이너마다 이 경로를 두드린다."""
    body = client.get(f"{PREFIX}/health").json()

    assert body == {"status": "ok", "app": "workbench"}


def test_its_own_spec_paths_are_closed(client):
    """인증 없이 열린 앱이 자기 경로 전부를 공개하면, 그 목록이 곧 쓰기 경로의 안내가 된다."""
    for path in ("/docs", "/redoc", "/openapi.json", f"{PREFIX}/docs"):
        assert client.get(path).status_code == 404, path


def test_the_operations_spec_does_not_carry_workbench_paths():
    """작업대는 제품 표면이 아니다 — 공개 스펙과 SDK에 실리면 안 된다."""
    from src.api.main import app as operations

    assert not [route for route in operations.routes if PREFIX in getattr(route, "path", "")]


def test_nothing_the_workbench_serves_writes_to_the_ledger(client, writes):
    """원장이 평가 도구 때문에 바뀌는 일이 **원리적으로** 불가능해야 한다."""
    for path in (PREFIX, f"{PREFIX}/health", f"{PREFIX}/dashboard/sources"):
        client.get(path)

    offenders = [call for call in writes if call.startswith(LEDGER_PREFIXES)]
    assert not offenders, f"원장에 쓰는 호출이 있다: {offenders}"


def test_the_source_view_reads_the_ledger(client):
    """수집 현황은 운영 API에서 운영자 전용이다 — 작업대는 그것을 인증 없이 보여 준다."""
    response = client.get(f"{PREFIX}/dashboard/sources")

    assert response.status_code == 200
    assert "sources" in response.json()
