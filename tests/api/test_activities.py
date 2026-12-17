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
    "period_end": "2099-12-31",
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
    빈 리스트로 기본값이 채워져야 한다(src/core/types/persistence/common_activity.py 참고)."""
    created = client.put("/activities", json=SAMPLE_ACTIVITY).json()
    assert created["also_available_on"] == []


def test_upsert_accepts_also_available_on(client):
    payload = {
        **SAMPLE_ACTIVITY,
        "also_available_on": [
            {
                "source": "campuspick",
                "source_native_id": "999",
                "detail_url": "https://campuspick.example/999",
            }
        ],
    }
    created = client.put("/activities", json=payload).json()
    assert created["also_available_on"] == [
        {
            "source": "campuspick",
            "source_native_id": "999",
            "detail_url": "https://campuspick.example/999",
        }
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
    """`opportunity_id`는 나중에 생긴 필드라, 저장된 뒤 아직 재수집을 안 거친 문서에는 없을
    수 있다. 그런 문서가 있어도 GET /activities·GET /activities/{id}가
    500을 내지 않고 f"{source}:{source_native_id}"로 즉석 계산해 채워 응답해야 한다."""
    legacy_doc = {k: v for k, v in SAMPLE_ACTIVITY.items()}
    legacy_doc.update(
        first_collected_at="2026-08-01T00:00:00Z", last_seen_at="2026-08-01T00:00:00Z"
    )
    inserted_id = fake_db["common_activities"].insert_one(legacy_doc).inserted_id

    list_res = client.get("/activities")
    assert list_res.status_code == 200
    assert list_res.json()["items"][0]["opportunity_id"] == "linkareer:12345"

    get_res = client.get(f"/activities/{inserted_id}")
    assert get_res.status_code == 200
    assert get_res.json()["opportunity_id"] == "linkareer:12345"


def test_merged_activity_is_hidden_by_default_and_shown_with_include_merged(client, fake_db):
    """기본 GET /activities는 다른 문서에 흡수된(merged_into가 채워진) 복제본을 숨기고,
    include_merged=true일 때만 보여준다."""
    client.put("/activities", json=SAMPLE_ACTIVITY)
    duplicate = {**SAMPLE_ACTIVITY, "source": "campuspick", "source_native_id": "999"}
    client.put("/activities", json=duplicate)
    fake_db["common_activities"].update_one(
        {"source": "campuspick", "source_native_id": "999"},
        {"$set": {"merged_into": "linkareer:12345"}},
    )

    default_res = client.get("/activities")
    assert default_res.json()["total"] == 1
    assert default_res.json()["items"][0]["source"] == "linkareer"

    include_merged_res = client.get("/activities", params={"include_merged": "true"})
    assert include_merged_res.json()["total"] == 2


def test_unmerge_endpoint_restores_visibility_and_clears_merge_fields(client, fake_db):
    client.put("/activities", json=SAMPLE_ACTIVITY)
    duplicate = {**SAMPLE_ACTIVITY, "source": "campuspick", "source_native_id": "999"}
    client.put("/activities", json=duplicate)
    fake_db["common_activities"].update_one(
        {"source": "linkareer", "source_native_id": "12345"},
        {
            "$push": {
                "also_available_on": {
                    "source": "campuspick",
                    "source_native_id": "999",
                    "detail_url": None,
                }
            }
        },
    )
    duplicate_doc = fake_db["common_activities"].find_one_and_update(
        {"source": "campuspick", "source_native_id": "999"},
        {"$set": {"merged_into": "linkareer:12345", "merge_confidence": 0.9}},
    )

    res = client.post(f"/activities/{duplicate_doc['_id']}/unmerge")

    assert res.status_code == 200
    body = res.json()
    assert body["merged_into"] is None
    assert body["merge_confidence"] is None

    default_res = client.get("/activities")
    assert default_res.json()["total"] == 2  # 원복됐으니 다시 보여야 함


def test_unmerge_endpoint_returns_409_when_activity_is_not_merged(client):
    created = client.put("/activities", json=SAMPLE_ACTIVITY).json()

    res = client.post(f"/activities/{created['id']}/unmerge")

    assert res.status_code == 409


def test_unmerge_endpoint_returns_404_when_activity_id_not_found(client):
    res = client.post("/activities/000000000000000000000000/unmerge")

    assert res.status_code == 404


# ── 품질 게이트(publish_status) ─────────────────────────────────────────


def test_upsert_defaults_publish_status_to_published(client):
    created = client.put("/activities", json=SAMPLE_ACTIVITY).json()

    assert created["publish_status"] == "PUBLISHED"
    assert created["quality_issues"] == []


def test_review_required_activity_is_hidden_by_default_and_shown_with_include_unpublished(
    client, fake_db
):
    """기본 GET /activities는 REVIEW_REQUIRED로 표시된 문서를 숨기고,
    include_unpublished=true일 때만 보여준다(동작 변경: 정제 배치 실행 후 노출 건수가 줄어들 수
    있음, docs에 명시)."""
    client.put("/activities", json=SAMPLE_ACTIVITY)
    fake_db["common_activities"].update_one(
        {"source": "linkareer", "source_native_id": "12345"},
        {"$set": {"publish_status": "REVIEW_REQUIRED", "quality_issues": ["low_confidence"]}},
    )

    default_res = client.get("/activities")
    assert default_res.json()["total"] == 0

    include_unpublished_res = client.get("/activities", params={"include_unpublished": "true"})
    assert include_unpublished_res.json()["total"] == 1
    assert include_unpublished_res.json()["items"][0]["publish_status"] == "REVIEW_REQUIRED"
    assert include_unpublished_res.json()["items"][0]["quality_issues"] == ["low_confidence"]


def test_legacy_document_missing_publish_status_field_is_visible_by_default(client, fake_db):
    """publish_status 필드 자체가 없는 레거시 문서(이 필드가 추가되기 전에 저장됐거나 정제
    정제 배치를 아직 한 번도 안 거친 문서)는 기본 GET /activities에서도 숨겨지면 안 된다 — "정보가
    없다"를 "품질이 나쁘다"로 취급하지 않는다는 원칙."""
    legacy_doc = {k: v for k, v in SAMPLE_ACTIVITY.items()}
    legacy_doc.update(
        first_collected_at="2026-08-01T00:00:00Z", last_seen_at="2026-08-01T00:00:00Z"
    )
    fake_db["common_activities"].insert_one(legacy_doc)  # publish_status 필드 자체가 없음

    res = client.get("/activities")

    assert res.json()["total"] == 1
    assert res.json()["items"][0]["publish_status"] == "PUBLISHED"


# ── 관리자 품질 검토 경로(review-queue / publish-status) ─────────────────


def test_review_queue_returns_only_review_required_activities(client, fake_db):
    client.put("/activities", json=SAMPLE_ACTIVITY)
    fake_db["common_activities"].update_one(
        {"source": "linkareer", "source_native_id": "12345"},
        {"$set": {"publish_status": "REVIEW_REQUIRED", "quality_issues": ["low_confidence"]}},
    )
    other = dict(SAMPLE_ACTIVITY)
    other["source_native_id"] = "99999"
    client.put("/activities", json=other)  # PUBLISHED로 남음

    res = client.get("/activities/review-queue")

    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 1
    assert body["items"][0]["publish_status"] == "REVIEW_REQUIRED"
    assert body["items"][0]["quality_issues"] == ["low_confidence"]


def test_review_queue_excludes_hidden_and_published_activities(client, fake_db):
    client.put("/activities", json=SAMPLE_ACTIVITY)  # PUBLISHED(기본값)로 남음

    res = client.get("/activities/review-queue")

    assert res.json()["total"] == 0


def test_update_publish_status_promotes_review_required_to_published(client, fake_db):
    created = client.put("/activities", json=SAMPLE_ACTIVITY).json()
    fake_db["common_activities"].update_one(
        {"source": "linkareer", "source_native_id": "12345"},
        {"$set": {"publish_status": "REVIEW_REQUIRED", "quality_issues": ["low_confidence"]}},
    )

    res = client.patch(
        f"/activities/{created['id']}/publish-status", json={"publish_status": "PUBLISHED"}
    )

    assert res.status_code == 200
    body = res.json()
    assert body["publish_status"] == "PUBLISHED"
    assert body["quality_issues"] == ["low_confidence"]  # 감사 기록은 그대로 남는다


def test_update_publish_status_can_set_hidden(client):
    """HIDDEN은 품질 게이트가 자동으로 매기지 않으므로, 이 경로가 유일하게 HIDDEN을 지정할 수
    있는 통로다."""
    created = client.put("/activities", json=SAMPLE_ACTIVITY).json()

    res = client.patch(
        f"/activities/{created['id']}/publish-status", json={"publish_status": "HIDDEN"}
    )

    assert res.status_code == 200
    assert res.json()["publish_status"] == "HIDDEN"

    default_res = client.get("/activities")
    assert default_res.json()["total"] == 0


def test_update_publish_status_returns_400_for_invalid_value(client):
    created = client.put("/activities", json=SAMPLE_ACTIVITY).json()

    res = client.patch(
        f"/activities/{created['id']}/publish-status", json={"publish_status": "NOT_A_REAL_STATUS"}
    )

    assert res.status_code == 400


def test_update_publish_status_returns_404_when_activity_id_not_found(client):
    res = client.patch(
        "/activities/000000000000000000000000/publish-status", json={"publish_status": "PUBLISHED"}
    )

    assert res.status_code == 404


def _put_three_periods(client):
    for native_id, status, end in (
        ("ended", "ongoing", "2020-01-01"),
        ("open", "ongoing", "2099-12-31"),
        ("marked", "expired", None),
    ):
        client.put(
            "/activities",
            json={
                **SAMPLE_ACTIVITY,
                "source_native_id": native_id,
                "period_status": status,
                "period_end": end,
            },
        )


def test_an_activity_past_its_deadline_is_not_ongoing(client):
    """마감된 공고는 다시 수집되지 않아 저장된 상태가 "진행 중"으로 남는다."""
    _put_three_periods(client)

    listed = client.get("/activities", params={"period_status": "ongoing"}).json()
    assert [item["source_native_id"] for item in listed["items"]] == ["open"]

    expired = client.get("/activities", params={"period_status": "expired"}).json()
    assert {item["source_native_id"] for item in expired["items"]} == {"ended", "marked"}
    assert {item["period_status"] for item in expired["items"]} == {"expired"}


def test_search_results_show_the_same_judgement(client):
    _put_three_periods(client)

    found = client.get("/activities/search").json()
    shown = {item["source_native_id"]: item["period_status"] for item in found["items"]}
    assert shown == {"ended": "expired", "open": "ongoing", "marked": "expired"}
