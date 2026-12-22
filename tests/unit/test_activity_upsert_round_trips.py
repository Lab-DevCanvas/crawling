"""
검색 변경 기록을 켠 상태의 `ActivityRepository.upsert_many()` 회귀 시험.

고친 원인: 새 공고는 `upsert_one()`으로 건마다 들어가는데, 그 안의 `_emit_search_event()`가 건마다
원문 컬렉션을 다시 읽어 `content_hash`를 얻었다. 배치 시작에 소스마다 한 번 읽은 해시를 내려보내도록
고친 뒤에는 원문 단건 조회가 한 번도 일어나지 않아야 한다. 고치기 전에는 공고 수만큼 일어난다.
"""

from types import SimpleNamespace

import mongomock

from src.infra.repositories import activity_repository as activity_module
from src.infra.repositories.activity_repository import ActivityRepository
from src.infra.repositories.raw_repository import RawRepository


class _FakeSession:
    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def with_transaction(self, operation):
        return operation(None)


class _FakeClient:
    def start_session(self):
        return _FakeSession()


class _FakeDb:
    """트랜잭션만 흉내 낸다 — 나머지는 mongomock이 맡는다."""

    def __init__(self, real):
        self._real = real
        self.client = _FakeClient()

    def __getitem__(self, name):
        return self._real[name]


def _new_activity(number: int) -> dict:
    return {
        "source": "youthcenter",
        "source_native_id": f"yc-{number}",
        "title": f"공고 {number}",
        "main_category": "etc",
    }


def test_new_items_do_not_reread_raw_once_per_item(monkeypatch):
    monkeypatch.setattr(
        activity_module,
        "get_settings",
        lambda: SimpleNamespace(ai_index_events_enabled=True),
    )
    db = _FakeDb(mongomock.MongoClient()["test"])
    lookups: list[str] = []
    original = RawRepository.find_by_native_id

    def counting(self, native_id, *, session=None):
        lookups.append(native_id)
        return original(self, native_id, session=session)

    monkeypatch.setattr(RawRepository, "find_by_native_id", counting)

    ActivityRepository(db).upsert_many([_new_activity(n) for n in range(5)])

    assert db["common_activities"].count_documents({}) == 5
    assert lookups == []
