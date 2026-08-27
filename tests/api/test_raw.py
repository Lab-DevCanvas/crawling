"""
`/raw/{source}` 조회 API 최소 테스트 — mongomock으로 라우터~레포지토리 전 계층을 검증한다.

역할/범위: source Enum 검증(잘못된 소스명 422), 목록/단건 조회, typed DTO 변환이 실제로 동작하는지
확인한다. RawRepository 자체의 upsert/dedup 로직은 tests/unit/test_raw_repository.py가 이미 검증하므로
여기서는 HTTP 계약에 집중한다.
"""

SAMPLE_SARAMIN_ITEM = {
    "source": "saramin",
    "source_job_id": "999",
    "company": "테스트기업",
    "title": "백엔드 개발자",
    "start_date": "2026-08-01",
    "deadline": "2026-09-30",
    "detail_url": "https://saramin.co.kr/999",
    "location": "서울",
    "experience": "신입",
    "employment_type": None,
    "job_category": [],
}


def _seed_raw_saramin(fake_db):
    from src.common.repositories.raw_repository import RawRepository

    RawRepository(fake_db, "saramin").upsert_one(SAMPLE_SARAMIN_ITEM)


def test_list_raw_items_returns_typed_fields(client, fake_db):
    _seed_raw_saramin(fake_db)

    res = client.get("/raw/saramin")
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 1
    assert body["items"][0]["source_job_id"] == "999"
    assert body["items"][0]["company"] == "테스트기업"


def test_get_raw_item_by_native_id(client, fake_db):
    _seed_raw_saramin(fake_db)

    res = client.get("/raw/saramin/999")
    assert res.status_code == 200
    assert res.json()["title"] == "백엔드 개발자"


def test_get_raw_item_missing_returns_404(client, fake_db):
    _seed_raw_saramin(fake_db)

    res = client.get("/raw/saramin/no-such-id")
    assert res.status_code == 404


def test_delete_raw_item_removes_it(client, fake_db):
    _seed_raw_saramin(fake_db)

    res = client.delete("/raw/saramin/999")
    assert res.status_code == 204

    followup = client.get("/raw/saramin/999")
    assert followup.status_code == 404


def test_delete_missing_raw_item_returns_404(client, fake_db):
    _seed_raw_saramin(fake_db)

    res = client.delete("/raw/saramin/no-such-id")
    assert res.status_code == 404
    # 다른 항목은 그대로 남아있어야 한다(삭제가 컬렉션 전체에 영향을 주지 않음).
    assert client.get("/raw/saramin/999").status_code == 200


def test_unknown_source_returns_422_and_creates_no_collection(client, fake_db):
    """단순 상태코드뿐 아니라, 잘못된 source로 RawRepository가 실제로 만들어져 raw_<오타> 컬렉션이
    생성되는 회귀(get_raw_repository가 source를 str로 받으면 재발함 — src/api/deps.py 참고)까지
    같이 검증한다."""
    res = client.get("/raw/no-such-source")
    assert res.status_code == 422
    assert "raw_no-such-source" not in fake_db.list_collection_names()
