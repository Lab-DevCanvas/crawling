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


def test_list_raw_item_versions_returns_only_past_versions(client, fake_db):
    from src.common.repositories.raw_repository import RawRepository

    repo = RawRepository(fake_db, "saramin")
    repo.upsert_one(SAMPLE_SARAMIN_ITEM)
    repo.upsert_one({**SAMPLE_SARAMIN_ITEM, "title": "백엔드 개발자 (수정)"})

    res = client.get("/raw/saramin/999/versions")
    assert res.status_code == 200
    body = res.json()
    assert body["native_id"] == "999"
    assert len(body["versions"]) == 1
    assert body["versions"][0]["title"] == "백엔드 개발자"
    assert body["versions"][0]["version"] == 1
    assert "_id" not in body["versions"][0]  # ObjectId는 응답에 노출되지 않아야 함


def test_list_raw_item_versions_missing_native_id_returns_404(client, fake_db):
    _seed_raw_saramin(fake_db)

    res = client.get("/raw/saramin/no-such-id/versions")
    assert res.status_code == 404


def test_restore_raw_item_version_rolls_back_content(client, fake_db):
    from src.common.repositories.raw_repository import RawRepository

    repo = RawRepository(fake_db, "saramin")
    repo.upsert_one(SAMPLE_SARAMIN_ITEM)
    repo.upsert_one({**SAMPLE_SARAMIN_ITEM, "title": "백엔드 개발자 (수정)"})

    res = client.post("/raw/saramin/999/restore/1")
    assert res.status_code == 204

    current = client.get("/raw/saramin/999")
    assert current.json()["title"] == "백엔드 개발자"

    # 복원 직전 상태(수정된 버전)는 이력으로 남아 롤백의 롤백도 가능함
    versions = client.get("/raw/saramin/999/versions").json()["versions"]
    assert any(v["title"] == "백엔드 개발자 (수정)" for v in versions)


def test_restore_raw_item_version_missing_returns_404(client, fake_db):
    _seed_raw_saramin(fake_db)

    res = client.post("/raw/saramin/999/restore/99")
    assert res.status_code == 404
    # native_id는 존재하지만 그 버전이 없는 경우 — "항목 자체가 없음"과 구분된 메시지/코드여야 한다
    # (리뷰 지적사항: 예전 라우터 시절의 "raw item or version not found" 문구가 AppError 중앙화
    # 과정에서 사라졌던 것을 복원).
    body = res.json()
    assert "version" in body["detail"]
    assert body["details"] == {"native_id": "999", "version": 99}


def test_restore_raw_item_missing_native_id_returns_404(client, fake_db):
    res = client.post("/raw/saramin/no-such-id/restore/1")
    assert res.status_code == 404
    # native_id 자체가 없는 경우 — 위 "버전만 없음" 케이스와 다른 메시지여야 한다.
    body = res.json()
    assert "raw item not found" in body["detail"]
    assert "version" not in body["detail"]


def test_unknown_source_returns_422_and_creates_no_collection(client, fake_db):
    """단순 상태코드뿐 아니라, 잘못된 source로 RawRepository가 실제로 만들어져 raw_<오타> 컬렉션이
    생성되는 회귀(get_raw_repository가 source를 str로 받으면 재발함 — src/api/deps.py 참고)까지
    같이 검증한다."""
    res = client.get("/raw/no-such-source")
    assert res.status_code == 422
    assert "raw_no-such-source" not in fake_db.list_collection_names()
