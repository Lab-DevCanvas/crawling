"""
`/activities` CRUD API 최소 테스트 — mongomock으로 실제 Mongo 없이 라우터~레포지토리 전 계층을 검증한다.

역할/범위: HTTP 계약(상태 코드, 응답 바디 형태)과 dedup 동작(같은 source+source_native_id로 두 번
upsert하면 문서가 하나만 남는지)을 확인한다. 세부 비즈니스 규칙(페이지네이션 상한 등)의 단위 테스트는
필요해지면 tests/unit/test_activity_service.py로 분리한다.
"""

SAMPLE_ACTIVITY = {
    "title": "테스트 공모전",
    "source": "linkareer",
    "source_native_id": "12345",
    "category": "contest",
    "detail_url": "https://example.com/12345",
    "summary": "테스트용 요약",
    "period_status": "ongoing",
    "period_start": None,
    "period_end": "2026-12-31",
    "raw_period_text": None,
}


def test_health(client):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


def test_upsert_then_get(client):
    put_res = client.put("/activities", json=SAMPLE_ACTIVITY)
    assert put_res.status_code == 200
    created = put_res.json()
    assert created["title"] == SAMPLE_ACTIVITY["title"]
    assert created["source_native_id"] == "12345"

    get_res = client.get(f"/activities/{created['id']}")
    assert get_res.status_code == 200
    assert get_res.json()["id"] == created["id"]


def test_upsert_is_idempotent_on_source_and_native_id(client):
    first = client.put("/activities", json=SAMPLE_ACTIVITY).json()

    updated_payload = {**SAMPLE_ACTIVITY, "title": "제목 변경됨"}
    second = client.put("/activities", json=updated_payload).json()

    assert first["id"] == second["id"]

    listing = client.get("/activities", params={"source": "linkareer"}).json()
    assert listing["total"] == 1
    assert listing["items"][0]["title"] == "제목 변경됨"


def test_get_missing_activity_returns_404(client):
    res = client.get("/activities/000000000000000000000000")
    assert res.status_code == 404


def test_delete_activity(client):
    created = client.put("/activities", json=SAMPLE_ACTIVITY).json()

    delete_res = client.delete(f"/activities/{created['id']}")
    assert delete_res.status_code == 204

    get_res = client.get(f"/activities/{created['id']}")
    assert get_res.status_code == 404


def test_upsert_defaults_also_available_on_to_empty_list(client):
    """cross_source_refs(also_available_on) 필드는 아직 매칭 로직이 없으므로 클라이언트가 안 보내면
    빈 리스트로 기본값이 채워져야 한다(src/common/dto/common_activity.py 참고)."""
    created = client.put("/activities", json=SAMPLE_ACTIVITY).json()
    assert created["also_available_on"] == []


def test_upsert_accepts_also_available_on(client):
    payload = {
        **SAMPLE_ACTIVITY,
        "also_available_on": [
            {"source": "campuspick", "source_native_id": "999", "detail_url": "https://campuspick.example/999"}
        ],
    }
    created = client.put("/activities", json=payload).json()
    assert created["also_available_on"] == [
        {"source": "campuspick", "source_native_id": "999", "detail_url": "https://campuspick.example/999"}
    ]


def test_list_filters_by_period_status(client):
    client.put("/activities", json=SAMPLE_ACTIVITY)
    expired = {**SAMPLE_ACTIVITY, "source_native_id": "99999", "period_status": "expired"}
    client.put("/activities", json=expired)

    res = client.get("/activities", params={"period_status": "ongoing"})
    body = res.json()
    assert body["total"] == 1
    assert body["items"][0]["source_native_id"] == "12345"


def test_list_and_get_do_not_500_on_legacy_documents_missing_opportunity_id(client, fake_db):
    """`opportunity_id`는 2026-09-04에 추가된 필드라, 그 이전에 저장돼 아직 재수집을 안 거친
    기존 문서에는 없을 수 있다. 그런 문서가 있어도 GET /activities·GET /activities/{id}가
    500을 내지 않고 f"{source}:{source_native_id}"로 즉석 계산해 채워 응답해야 한다(서브에이전트
    검수에서 실제로 재현된 회귀 — logs/opportunity-collector.md 참고)."""
    legacy_doc = {k: v for k, v in SAMPLE_ACTIVITY.items()}
    legacy_doc.update(first_collected_at="2026-08-01T00:00:00Z", last_seen_at="2026-08-01T00:00:00Z")
    inserted_id = fake_db["common_activities"].insert_one(legacy_doc).inserted_id

    list_res = client.get("/activities")
    assert list_res.status_code == 200
    assert list_res.json()["items"][0]["opportunity_id"] == "linkareer:12345"

    get_res = client.get(f"/activities/{inserted_id}")
    assert get_res.status_code == 200
    assert get_res.json()["opportunity_id"] == "linkareer:12345"
