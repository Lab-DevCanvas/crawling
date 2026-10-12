"""`MongoSessionStore`의 세션 수명 계약 테스트(mongomock, 고정 시계)."""

import asyncio
from datetime import UTC, datetime, timedelta

import mongomock
import pytest

from src.core.types.account.models import Session
from src.infra.auth.session_store_mongo import (
    COLLECTION_NAME,
    MongoSessionStore,
    ensure_session_indexes,
)

# mongomock은 TTL 인덱스를 실제 시각 기준으로 직접 지우므로, 고정 시각은 실제 시각보다 먼 미래여야
# "문서는 남아 있는데 시계만 만료를 지났다"는 상황을 재현할 수 있다.
T0 = datetime(2099, 1, 1, 12, 0, tzinfo=UTC)


class _Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> _Clock:
    return _Clock()


@pytest.fixture
def db() -> mongomock.Database:
    return mongomock.MongoClient()["test"]


@pytest.fixture
def store(db: mongomock.Database, clock: _Clock) -> MongoSessionStore:
    return MongoSessionStore(db, clock=clock)


def _session(session_id: str = "s1", account_id: str = "a1", ttl_minutes: int = 10) -> Session:
    return Session(
        session_id=session_id,
        account_id=account_id,
        issued_at=T0,
        expires_at=T0 + timedelta(minutes=ttl_minutes),
        client_label="test",
    )


def test_created_session_is_active(store: MongoSessionStore) -> None:
    asyncio.run(store.create(_session()))
    assert asyncio.run(store.is_active("a1", "s1")) is True


def test_unknown_session_is_inactive(store: MongoSessionStore) -> None:
    assert asyncio.run(store.is_active("a1", "missing")) is False


def test_session_of_other_account_is_inactive(store: MongoSessionStore) -> None:
    asyncio.run(store.create(_session("s1", "a1")))
    assert asyncio.run(store.is_active("a2", "s1")) is False


def test_expired_session_is_inactive_even_though_document_remains(
    store: MongoSessionStore, db: mongomock.Database, clock: _Clock
) -> None:
    asyncio.run(store.create(_session(ttl_minutes=10)))
    clock.now = T0 + timedelta(minutes=11)
    assert db[COLLECTION_NAME].count_documents({}) == 1
    assert asyncio.run(store.is_active("a1", "s1")) is False


def test_revoke_makes_session_inactive(store: MongoSessionStore) -> None:
    asyncio.run(store.create(_session()))
    asyncio.run(store.revoke("a1", "s1"))
    assert asyncio.run(store.is_active("a1", "s1")) is False


def test_revoke_with_other_account_keeps_session(store: MongoSessionStore) -> None:
    asyncio.run(store.create(_session("s1", "a1")))
    asyncio.run(store.revoke("a2", "s1"))
    assert asyncio.run(store.is_active("a1", "s1")) is True


def test_revoke_missing_session_does_not_raise(store: MongoSessionStore) -> None:
    asyncio.run(store.revoke("a1", "missing"))


def test_revoke_all_removes_only_that_account(store: MongoSessionStore) -> None:
    asyncio.run(store.create(_session("s1", "a1")))
    asyncio.run(store.create(_session("s2", "a1")))
    asyncio.run(store.create(_session("s3", "a2")))
    assert asyncio.run(store.revoke_all("a1")) == 2
    assert asyncio.run(store.is_active("a1", "s1")) is False
    assert asyncio.run(store.is_active("a1", "s2")) is False
    assert asyncio.run(store.is_active("a2", "s3")) is True
    assert asyncio.run(store.revoke_all("a1")) == 0


def test_touch_extends_expiry(store: MongoSessionStore, clock: _Clock) -> None:
    asyncio.run(store.create(_session(ttl_minutes=10)))
    asyncio.run(store.touch("a1", "s1", expires_at=T0 + timedelta(minutes=60)))
    clock.now = T0 + timedelta(minutes=30)
    assert asyncio.run(store.is_active("a1", "s1")) is True


def test_touch_with_other_account_does_not_extend(store: MongoSessionStore, clock: _Clock) -> None:
    asyncio.run(store.create(_session(ttl_minutes=10)))
    asyncio.run(store.touch("a2", "s1", expires_at=T0 + timedelta(minutes=60)))
    clock.now = T0 + timedelta(minutes=30)
    assert asyncio.run(store.is_active("a1", "s1")) is False


def test_ttl_index_exists_on_expiry_field(db: mongomock.Database) -> None:
    """인덱스는 **기동 때 한 번** 만든다.

    생성자에서 만들지 않는 이유: 이 어댑터는 요청마다 만들어지므로 인증이 걸린 모든 요청이
    인덱스 생성 왕복을 한 번씩 더 하고, 그 호출은 동기라 이벤트 루프를 막는다.
    """
    ensure_session_indexes(db)

    indexes = db[COLLECTION_NAME].index_information()
    ttl = [i for i in indexes.values() if i["key"] == [("expires_at", 1)]]
    assert len(ttl) == 1
    assert "expireAfterSeconds" in ttl[0]
