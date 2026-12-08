"""뒤늦게 원문 주소를 채우는 회차.

왜 이 시험이 필요한가: 이 회차는 **이미 저장된 1,100건을 하나씩 다시 열어 본다.** 한 번 잘못
돌리면 1,100번의 요청이 잘못 나가고, 그 사실은 상대 서버 쪽에서만 보인다. 그래서 "무엇을 대상으로
고르는가"와 "실패를 어떻게 세는가"를 가짜 저장소와 가짜 요청으로 먼저 고정한다.
"""

from __future__ import annotations

import mongomock
import pytest

from src.collectors.outcome import DetailTracker
from src.core.services.collection.origin_links import backfill_origin_links
from src.infra.repositories.raw_repository import RawRepository
from src.shared.errors.collection import FailureKind, ItemDetailError, QuotaExhaustedError


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda seconds: None)


@pytest.fixture
def repository() -> RawRepository:
    db = mongomock.MongoClient().db
    repo = RawRepository(db, "saramin", ensure_indexes=False)
    db["raw_saramin"].insert_many(
        [
            {"source_native_id": "1", "title": "주소 없는 문서"},
            {"source_native_id": "2", "title": "주소가 null인 문서", "homepage_url": None},
            {
                "source_native_id": "3",
                "title": "이미 채운 문서",
                "homepage_url": "https://a.example",
            },
        ]
    )
    return repo


def test_only_the_documents_without_an_address_are_targets(repository):
    """이미 채운 문서를 다시 대상으로 삼으면, 나눠 돌릴 때마다 같은 요청이 또 나간다."""
    assert repository.native_ids_missing("homepage_url") == ["1", "2"]


def test_writing_one_field_does_not_touch_the_rest(repository):
    assert repository.set_field("1", "homepage_url", "https://b.example") is True

    document = repository.find_by_native_id("1")
    assert document["homepage_url"] == "https://b.example"
    assert document["title"] == "주소 없는 문서"


def test_writing_the_same_value_again_is_not_counted(repository):
    """같은 값을 다시 쓴 것을 '채웠다'로 세면 보충 건수가 부풀려진다."""
    assert repository.set_field("3", "homepage_url", "https://a.example") is False


def test_a_round_fills_what_it_finds_and_counts_what_is_absent(repository):
    """주소가 원래 없는 공고를 실패로 세면, 회차는 영원히 '실패 있음'으로 끝난다."""
    addresses = {"1": "https://one.example", "2": None}

    outcome = backfill_origin_links(
        ["1", "2"],
        fetch_origin_url=lambda native_id: addresses[native_id],
        write=lambda native_id, url: repository.set_field(native_id, "homepage_url", url),
        tracker=DetailTracker("saramin"),
    )

    assert (outcome.filled, outcome.absent, outcome.failed) == (1, 1, [])
    assert repository.find_by_native_id("1")["homepage_url"] == "https://one.example"


def test_an_item_it_could_not_fetch_stays_a_target(repository):
    """못 받은 건은 필드가 비어 있어 **다음 회차의 대상으로 남는다** — 그것이 재시도다."""

    def fetch(native_id: str) -> str | None:
        if native_id == "2":
            raise ItemDetailError(FailureKind.TRANSIENT, "받지 못했다")
        return "https://one.example"

    outcome = backfill_origin_links(
        ["1", "2"],
        fetch_origin_url=fetch,
        write=lambda native_id, url: repository.set_field(native_id, "homepage_url", url),
        tracker=DetailTracker("saramin"),
    )

    assert outcome.filled == 1
    assert outcome.failed == ["2"]
    assert repository.native_ids_missing("homepage_url") == ["2"]


def test_the_quota_stops_the_round_instead_of_pushing_on(repository):
    """한도를 넘긴 뒤에도 계속 보내면, 그 소스의 그날 수집까지 막힐 수 있다."""

    def fetch(native_id: str) -> str | None:
        raise QuotaExhaustedError("오늘 한도를 다 썼다")

    outcome = backfill_origin_links(
        ["1", "2"],
        fetch_origin_url=fetch,
        write=lambda native_id, url: repository.set_field(native_id, "homepage_url", url),
        tracker=DetailTracker("saramin"),
    )

    assert (outcome.filled, outcome.absent, outcome.failed) == (0, 0, [])
    assert outcome.deferred == 2


def test_a_limit_leaves_the_rest_for_the_next_round(repository):
    """1,100건을 한 번에 돌리지 않아도 되게 — 나눠 돌린 결과가 한 번에 돌린 것과 같아야 한다."""
    outcome = backfill_origin_links(
        ["1", "2"],
        fetch_origin_url=lambda native_id: f"https://{native_id}.example",
        write=lambda native_id, url: repository.set_field(native_id, "homepage_url", url),
        tracker=DetailTracker("saramin"),
        limit=1,
    )

    assert outcome.attempted == 1
    assert repository.native_ids_missing("homepage_url") == ["2"]
