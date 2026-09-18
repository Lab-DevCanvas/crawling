"""
RawRepository(src/infra/repositories/raw_repository.py) 최소 테스트 — mongomock으로 실제 Mongo
없이 검증한다. 역할/범위: (1) source_native_id 기준 dedup(중복 upsert 시 문서 하나만 남는지),
(2) RAW_ID_FIELDS에 등록된 필드로 native_id를 뽑는지, (3) 등록 안 된 소스는 해시 폴백을 쓰는지.
"""

import mongomock
import pytest

from src.core.types.persistence.raw import BokjiroRaw
from src.infra.repositories.raw_repository import RawRepository


@pytest.fixture
def db():
    return mongomock.MongoClient()["test_raw_repository"]


def test_upsert_one_uses_configured_id_field(db):
    repo = RawRepository(db, "linkareer")  # RAW_ID_FIELDS["linkareer"] == "activity_id"
    native_id = repo.upsert_one({"activity_id": 12345, "title": "t"})
    assert native_id == "12345"

    stored = repo.find_by_native_id("12345")
    assert stored["title"] == "t"


def test_upsert_one_is_idempotent(db):
    repo = RawRepository(db, "allcon")  # RAW_ID_FIELDS["allcon"] == "contest_id"
    repo.upsert_one({"contest_id": 1, "title": "first"})
    repo.upsert_one({"contest_id": 1, "title": "second"})

    items, total = repo.find_many()
    assert total == 1
    assert items[0]["title"] == "second"


def test_upsert_falls_back_to_hash_when_source_has_no_id_field(db):
    repo = RawRepository(db, "data_go_kr")  # RAW_ID_FIELDS["data_go_kr"] is None
    native_id = repo.upsert_one({"title": "공모전", "detail_url": "https://x.example/1"})
    assert len(native_id) == 16  # sha1 해시 앞 16자

    # 같은 title+detail_url이면 같은 폴백 id → upsert가 새 문서를 만들지 않음
    again = repo.upsert_one({"title": "공모전", "detail_url": "https://x.example/1"})
    assert again == native_id
    _, total = repo.find_many()
    assert total == 1


def test_upsert_many_returns_count(db):
    repo = RawRepository(db, "linkareer_activity")
    count = repo.upsert_many(
        [
            {"activity_id": 1, "title": "a"},
            {"activity_id": 2, "title": "b"},
        ]
    )
    assert count == 2


def test_find_many_typed_returns_registered_dataclass(db):
    """RAW_DTO_MAP에 등록된 소스는 find_many_typed()가 dict가 아니라 실제 dataclass 인스턴스를
    반환해야 한다 — 이게 "코드/타입만 보고 raw 구조를 알 수 있다"는 요구사항의 핵심 검증 지점."""
    repo = RawRepository(db, "bokjiro")
    repo.upsert_one({"service_id": "WLF001", "title": "아이돌봄서비스", "department": "성평등가족부"})

    items, total = repo.find_many_typed()
    assert total == 1
    assert len(items) == 1
    assert isinstance(items[0], BokjiroRaw)
    assert items[0].title == "아이돌봄서비스"
    assert items[0].department == "성평등가족부"
    assert items[0].summary is None  # 저장 시 없었던 필드는 dataclass에서 None으로 채워짐


def test_find_many_typed_ignores_extra_undeclared_fields(db):
    """사이트가 dataclass에 없는 새 필드를 내려줘도(문서에는 그대로 저장됨) 타입 복원은 깨지지 않는다
    — dataclass가 아는 필드만 골라 쓰고 나머지는 무시한다."""
    repo = RawRepository(db, "bokjiro")
    repo.upsert_one({"service_id": "WLF002", "title": "t", "brand_new_field_from_site": "x"})

    items, _ = repo.find_many_typed()
    assert items[0].title == "t"
    assert not hasattr(items[0], "brand_new_field_from_site")

    raw_doc = repo.find_by_native_id("WLF002")
    assert raw_doc["brand_new_field_from_site"] == "x"  # dict 조회에는 여전히 원본 그대로 남아있음


def test_find_many_typed_returns_empty_for_unregistered_source(db):
    """RAW_DTO_MAP에 아직 등록 안 된 신규 source는 예외 대신 빈 리스트를 반환한다(find_many()로
    대체 조회 가능함을 알리는 안전한 실패)."""
    repo = RawRepository(db, "brand_new_unregistered_source")
    repo.upsert_one({"title": "x", "detail_url": "https://y"})

    items, total = repo.find_many_typed()
    assert items == []
    assert total == 1  # dict 기준 총 개수는 정상 집계됨


def test_delete_by_native_id_removes_matching_document(db):
    repo = RawRepository(db, "allcon")
    repo.upsert_one({"contest_id": 1, "title": "지울 것"})
    repo.upsert_one({"contest_id": 2, "title": "남을 것"})

    deleted = repo.delete_by_native_id("1")
    assert deleted is True

    _, total = repo.find_many()
    assert total == 1
    assert repo.find_by_native_id("1") is None
    assert repo.find_by_native_id("2") is not None


def test_delete_by_native_id_returns_false_when_missing(db):
    repo = RawRepository(db, "allcon")
    assert repo.delete_by_native_id("no-such-id") is False


def test_unknown_source_still_works_via_hash_fallback(db):
    """RAW_ID_FIELDS에 아예 등록되지 않은 신규 source도 해시 폴백으로 동작해야 한다
    (신규 collector 추가 시 RAW_ID_FIELDS 등록을 깜빡해도 완전히 죽지는 않는다는 안전망)."""
    repo = RawRepository(db, "totally_new_source")
    native_id = repo.upsert_one({"title": "x", "detail_url": "https://y.example"})
    assert native_id


def test_upsert_one_stores_content_hash(db):
    """content_hash가 저장되고, 내용이 같으면 같은 해시, 다르면 다른 해시가 나온다
    (Opportunity Collector 요구사항정의서 0단계 기반계약 정렬, logs/opportunity-collector.md 참고).
    아직 이 해시로 "내용 동일 시 새 버전 생략" 같은 버전 관리를 하지는 않는다 — 계산·저장만 한다."""
    repo = RawRepository(db, "allcon")
    repo.upsert_one({"contest_id": 1, "title": "동일 내용"})
    same_content_doc = repo.find_by_native_id("1")
    assert same_content_doc["content_hash"].startswith("sha256:")

    repo.upsert_one({"contest_id": 1, "title": "동일 내용"})
    unchanged_doc = repo.find_by_native_id("1")
    assert unchanged_doc["content_hash"] == same_content_doc["content_hash"]

    repo.upsert_one({"contest_id": 1, "title": "내용이 바뀜"})
    changed_doc = repo.find_by_native_id("1")
    assert changed_doc["content_hash"] != same_content_doc["content_hash"]


def test_upsert_one_versions_on_content_change_but_not_on_reupload_of_same_content(db):
    """내용이 실제로 바뀔 때만 version이 올라가고 버전 이력이 쌓인다 — 같은 내용으로 재수집만
    해서는(하루 2회 크론이 대부분 이 경우다) 버전이 늘거나 이력이 쌓이지 않는다
    (Opportunity Collector 요구사항정의서 0단계 기반계약 정렬, logs/opportunity-collector.md 참고)."""
    repo = RawRepository(db, "allcon")

    repo.upsert_one({"contest_id": 1, "title": "v1"})
    assert repo.find_by_native_id("1")["version"] == 1
    assert repo.find_versions_by_native_id("1") == []

    # 같은 내용 재수집 — 버전 안 오름, 이력 안 쌓임
    repo.upsert_one({"contest_id": 1, "title": "v1"})
    assert repo.find_by_native_id("1")["version"] == 1
    assert repo.find_versions_by_native_id("1") == []

    # 내용이 실제로 바뀜 — 버전 2로, 직전 상태(v1)가 이력으로 보존됨
    repo.upsert_one({"contest_id": 1, "title": "v2 — 내용 변경"})
    current = repo.find_by_native_id("1")
    assert current["version"] == 2
    assert current["raw_id"] == "allcon:1:v2"

    versions = repo.find_versions_by_native_id("1")
    assert len(versions) == 1
    assert versions[0]["version"] == 1
    assert versions[0]["title"] == "v1"
    assert versions[0]["raw_id"] == "allcon:1:v1"
    assert versions[0]["superseded_at"] is not None

    # 한 번 더 바뀜 — 이력이 누적됨(v1, v2가 모두 남고 현재는 v3)
    repo.upsert_one({"contest_id": 1, "title": "v3 — 또 변경"})
    assert repo.find_by_native_id("1")["version"] == 3
    assert [v["version"] for v in repo.find_versions_by_native_id("1")] == [1, 2]


def test_claim_version_transition_fails_and_upsert_one_retries_on_stale_read(db):
    """두 프로세스가 같은 항목을 동시에 재수집하는 상황을 시뮬레이션한다: 첫 upsert로 v1을 만든
    뒤, "직전에 읽은 상태"(stale)를 손에 쥔 채로 실제 DB는 다른 프로세스가 이미 v2로 바꿔놓은
    상태를 만든다. 그 stale 상태로 버전 전환을 시도하면 실패해야 하고(중복 버전 방지), 공개
    API인 upsert_one()은 실패를 삼키지 않고 최신 상태를 다시 읽어 재시도해 결국 성공해야 한다
    (서브에이전트 검수에서 지적된 경쟁 상태 수정, logs/opportunity-collector.md 참고)."""
    repo = RawRepository(db, "allcon")
    repo.upsert_one({"contest_id": 1, "title": "v1"})
    stale_existing = repo.find_by_native_id("1")  # 아직 v1일 때의 스냅샷("직전에 읽었다"고 가정)

    # 다른 프로세스가 그 사이 먼저 v2로 갱신했다고 가정
    repo.upsert_one({"contest_id": 1, "title": "v2 by other process"})
    assert repo.find_by_native_id("1")["version"] == 2

    # stale_existing 기준으로 낙관적 잠금 시도 — content_hash가 이미 안 맞으므로 실패해야 함
    claimed = repo._claim_version_transition(
        {"contest_id": 1, "title": "conflicting write"}, stale_existing, "1", "sha256:whatever"
    )
    assert claimed is False
    # 실패한 시도가 이력을 오염시키지 않았는지 확인(잘못된 버전이 archive되지 않음)
    assert len(repo.find_versions_by_native_id("1")) == 1  # v1만 archive됨(v2로 갈 때)

    # 공개 API(upsert_one)는 이 상황에서도 결국 성공한다(내부적으로 최신 상태를 다시 읽어 재시도)
    native_id = repo.upsert_one({"contest_id": 1, "title": "v3 정상 재시도로 성공"})
    assert native_id == "1"
    assert repo.find_by_native_id("1")["version"] == 3


def test_restore_version_returns_false_for_missing_version(db):
    repo = RawRepository(db, "allcon")
    repo.upsert_one({"contest_id": 1, "title": "v1"})

    assert repo.restore_version("1", 99) is False
    assert repo.restore_version("no-such-id", 1) is False
    # 아무것도 안 바뀌었어야 함
    assert repo.find_by_native_id("1")["version"] == 1


def test_restore_version_rolls_back_content_and_archives_current_as_new_history(db):
    """REQ-F-028 롤백 — 과거 버전으로 되돌리면: (1) 현재 문서의 내용이 과거 버전 내용이 되고,
    (2) 새 버전 번호는 단조 증가(복원 전 최신+1)하며, (3) 복원 직전 최신 상태는 이력으로 보존되고,
    (4) content_hash/raw_id가 되돌아간 내용 기준으로 다시 계산된다."""
    repo = RawRepository(db, "allcon")
    repo.upsert_one({"contest_id": 1, "title": "v1"})
    repo.upsert_one({"contest_id": 1, "title": "v2"})
    repo.upsert_one({"contest_id": 1, "title": "v3"})
    assert repo.find_by_native_id("1")["version"] == 3

    restored = repo.restore_version("1", 1)  # v1 내용으로 되돌림
    assert restored is True

    current = repo.find_by_native_id("1")
    assert current["title"] == "v1"  # 과거 v1의 내용
    assert current["version"] == 4  # 새 버전 번호(3+1) — 데이터를 지우지 않고 새 버전으로 기록
    assert current["raw_id"] == "allcon:1:v4"

    versions = repo.find_versions_by_native_id("1")
    assert [v["version"] for v in versions] == [1, 2, 3]
    # 복원 직전 최신이었던 v3가 이력으로 그대로 보존됨
    v3_archived = next(v for v in versions if v["version"] == 3)
    assert v3_archived["title"] == "v3"


def test_restore_version_is_itself_reversible(db):
    """복원의 복원도 항상 가능해야 한다(가역성 원칙) — 되돌린 뒤 다시 롤백 이전 상태로 복원 가능."""
    repo = RawRepository(db, "allcon")
    repo.upsert_one({"contest_id": 1, "title": "v1"})
    repo.upsert_one({"contest_id": 1, "title": "v2"})

    repo.restore_version("1", 1)  # v1로 되돌림 → 현재는 v3(내용은 v1과 동일)
    assert repo.find_by_native_id("1")["version"] == 3
    assert repo.find_by_native_id("1")["title"] == "v1"

    # v2로 다시 되돌림(복원의 복원)
    restored_again = repo.restore_version("1", 2)
    assert restored_again is True
    current = repo.find_by_native_id("1")
    assert current["title"] == "v2"
    assert current["version"] == 4

    # 전체 이력에 v1, v2, v3(복원 직전 상태)가 모두 남아있음
    versions = repo.find_versions_by_native_id("1")
    assert [v["version"] for v in versions] == [1, 2, 3]


def test_list_versions_is_alias_for_find_versions_by_native_id(db):
    repo = RawRepository(db, "allcon")
    repo.upsert_one({"contest_id": 1, "title": "v1"})
    repo.upsert_one({"contest_id": 1, "title": "v2"})

    assert repo.list_versions("1") == repo.find_versions_by_native_id("1")


def test_delete_by_native_id_also_removes_version_history(db):
    repo = RawRepository(db, "allcon")
    repo.upsert_one({"contest_id": 1, "title": "v1"})
    repo.upsert_one({"contest_id": 1, "title": "v2"})
    assert len(repo.find_versions_by_native_id("1")) == 1

    repo.delete_by_native_id("1")
    assert repo.find_versions_by_native_id("1") == []
