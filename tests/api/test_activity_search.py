"""
기회 검색·상세 API(`GET /activities/search`, `GET /activities/{id}`) 계약 테스트.

역할/범위: `GET /activities/search`(신규 커서 검색 API)와 `GET /activities/{activity_id}`(기존
상세 API가 정규화값+출처+갱신시각+근거를 함께 내려주는지)를 검증한다.
완료조건 두 가지를 그대로 테스트로 옮긴다:
  1) API 명세 기반 계약 테스트 — 응답 모양(스키마)이 기대한 필드를 갖는지.
  2) 페이지 이동 중 동일 ID 중복·누락이 없다 — 순회 도중 삽입/삭제가 있어도 커서 순회 결과의
     id 집합이 어긋나지 않는지(`ActivityRepository.find_many_cursor()` docstring의 설계 근거를
     실제로 증명하는 테스트).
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


def _activity(**overrides) -> dict:
    return {**SAMPLE_ACTIVITY, **overrides}


# ── 계약(스펙) 테스트 ──────────────────────────────────────────────────────


def test_search_response_shape_matches_contract(client):
    client.put("/activities", json=SAMPLE_ACTIVITY)

    res = client.get("/activities/search")

    assert res.status_code == 200
    body = res.json()
    assert set(body.keys()) == {"items", "next_cursor"}
    assert body["next_cursor"] is None  # 문서 1건뿐이라 다음 페이지 없음
    assert len(body["items"]) == 1
    item = body["items"][0]
    # SearchResult가 OpportunityDetail과 동일한 정규화 필드 집합(ActivityRead)을 쓴다 — 최소한 아래
    # 핵심 필드는 항상 있어야 한다(검색 결과에서 바로 카드 UI를 그릴 수 있어야 하므로).
    for field in (
        "id",
        "opportunity_id",
        "title",
        "source",
        "category",
        "period_status",
        "last_seen_at",
    ):
        assert field in item


def test_search_excludes_review_required_hidden_and_deleted_by_default(client, fake_db):
    """처리 규칙 3 — 검토중/삭제/비공개 공고는 일반 응답에서 제외한다."""
    client.put("/activities", json=_activity(source_native_id="1"))  # PUBLISHED(기본값)로 남음

    review_required = client.put("/activities", json=_activity(source_native_id="2")).json()
    fake_db["common_activities"].update_one(
        {"source": "linkareer", "source_native_id": "2"},
        {"$set": {"publish_status": "REVIEW_REQUIRED"}},
    )

    hidden = client.put("/activities", json=_activity(source_native_id="3")).json()
    fake_db["common_activities"].update_one(
        {"source": "linkareer", "source_native_id": "3"},
        {"$set": {"publish_status": "HIDDEN"}},
    )

    deleted = client.put("/activities", json=_activity(source_native_id="4")).json()
    client.delete(f"/activities/{deleted['id']}")

    res = client.get("/activities/search")
    ids = {item["source_native_id"] for item in res.json()["items"]}

    assert ids == {"1"}
    assert review_required["source_native_id"] not in ids
    assert hidden["source_native_id"] not in ids


def test_search_by_keyword_filters_title(client):
    client.put(
        "/activities", json=_activity(source_native_id="1", title="2026 인공지능 아이디어 공모전")
    )
    client.put("/activities", json=_activity(source_native_id="2", title="지역 청년 요리 대회"))

    res = client.get("/activities/search", params={"query": "인공지능"})

    body = res.json()
    assert len(body["items"]) == 1
    assert body["items"][0]["source_native_id"] == "1"


def test_search_by_category_and_region(client, fake_db):
    client.put("/activities", json=_activity(source_native_id="1", category="contest"))
    fake_db["common_activities"].update_one(
        {"source_native_id": "1"}, {"$set": {"regions": ["SEOUL"]}}
    )
    client.put("/activities", json=_activity(source_native_id="2", category="job"))
    fake_db["common_activities"].update_one(
        {"source_native_id": "2"}, {"$set": {"regions": ["BUSAN"]}}
    )

    res = client.get("/activities/search", params={"category": "contest", "region": "SEOUL"})

    body = res.json()
    assert len(body["items"]) == 1
    assert body["items"][0]["source_native_id"] == "1"


def test_search_by_deadline_range(client):
    client.put("/activities", json=_activity(source_native_id="1", period_end="2026-10-01"))
    client.put("/activities", json=_activity(source_native_id="2", period_end="2026-12-31"))

    res = client.get("/activities/search", params={"deadline_before": "2026-11-01"})

    body = res.json()
    assert len(body["items"]) == 1
    assert body["items"][0]["source_native_id"] == "1"

    res2 = client.get("/activities/search", params={"deadline_after": "2026-11-01"})
    body2 = res2.json()
    assert len(body2["items"]) == 1
    assert body2["items"][0]["source_native_id"] == "2"


def test_search_by_eligibility_field_filters_structured_condition_type(client, fake_db):
    """eligibility 필터는 사용자 프로필 대조 판정이 아니라 "이 필드 유형의 구조화 조건이 있는지"만
    본다 — 실제 나이/지역 값을 평가하지 않는다."""
    with_age_rule = client.put("/activities", json=_activity(source_native_id="1")).json()
    fake_db["common_activities"].update_one(
        {"source_native_id": "1"},
        {
            "$set": {
                "eligibility_rule": {
                    "groups": [
                        {
                            "conditions": [
                                {
                                    "field": "age",
                                    "operator": "BETWEEN",
                                    "value": [19, 39],
                                    "negate": False,
                                    "evidence": "만 19~39세",
                                }
                            ]
                        }
                    ],
                    "manual_checks": [],
                }
            }
        },
    )
    client.put("/activities", json=_activity(source_native_id="2"))  # eligibility_rule 없음

    res = client.get("/activities/search", params={"eligibility": "age"})

    body = res.json()
    assert len(body["items"]) == 1
    assert body["items"][0]["id"] == with_age_rule["id"]


def test_search_invalid_cursor_returns_400_with_standard_error_shape(client):
    res = client.get("/activities/search", params={"cursor": "not-a-valid-object-id"})

    assert res.status_code == 400
    assert "detail" in res.json()  # ProblemDetail 표준 형태


# ── 상세 API — 정규화값·출처·갱신시각·근거 ─────────────────────────────────


def test_detail_endpoint_returns_source_last_seen_and_evidence(client, fake_db):
    created = client.put("/activities", json=SAMPLE_ACTIVITY).json()
    fake_db["common_activities"].update_one(
        {"source_native_id": "12345"},
        {
            "$set": {
                "organization": {"name": "OO재단", "evidence": "주관: OO재단"},
                "application": {
                    "start_date": "2026-09-01",
                    "deadline": "2026-12-31",
                    "url": "https://apply.example",
                    "evidence": "지원 기간: 2026-09-01~12-31",
                },
            }
        },
    )

    res = client.get(f"/activities/{created['id']}")

    assert res.status_code == 200
    body = res.json()
    # 출처
    assert body["source"] == "linkareer"
    assert body["detail_url"] == SAMPLE_ACTIVITY["detail_url"]
    # 갱신 시각
    assert "last_seen_at" in body and body["last_seen_at"] is not None
    # 근거(evidence) — 구조화 추출 필드에 이미 포함돼 있다
    assert body["organization"]["evidence"] == "주관: OO재단"
    assert body["application"]["evidence"] == "지원 기간: 2026-09-01~12-31"


def test_detail_endpoint_returns_404_for_missing_id_with_standard_error_shape(client):
    res = client.get("/activities/000000000000000000000000")

    assert res.status_code == 404
    assert "detail" in res.json()


# ── 페이지네이션 순회 정합성(완료조건 2) ────────────────────────────────────


def test_cursor_pagination_has_no_duplicate_or_missing_ids_across_pages(client):
    for i in range(10):
        client.put("/activities", json=_activity(source_native_id=str(i)))

    seen_ids: list[str] = []
    cursor = None
    while True:
        params = {"limit": 3}
        if cursor:
            params["cursor"] = cursor
        res = client.get("/activities/search", params=params)
        body = res.json()
        seen_ids.extend(item["id"] for item in body["items"])
        cursor = body["next_cursor"]
        if cursor is None:
            break

    assert len(seen_ids) == len(set(seen_ids)), "중복된 id가 있음"
    assert len(seen_ids) == 10, "누락된 id가 있음"


def test_cursor_pagination_survives_inserts_between_page_fetches(client):
    """순회 도중 새 문서가 삽입돼도, 이미 반환한 id 집합에 중복·누락이 생기면 안 된다 —
    offset 페이지네이션이 흔히 깨지는 지점(새 문서가 앞쪽에 끼어들면 뒤 페이지 항목이 한 칸씩
    밀려 중복/누락이 생김)을 커서(_id) 기반 설계가 피하는지 증명하는 테스트."""
    for i in range(5):
        client.put("/activities", json=_activity(source_native_id=f"initial-{i}"))

    seen_ids: list[str] = []

    page1 = client.get("/activities/search", params={"limit": 2}).json()
    seen_ids.extend(item["id"] for item in page1["items"])

    # 순회 도중 새 문서 삽입(예: 다른 사용자가 방금 새 공고를 올린 상황) — 페이지1을 이미 받은 뒤.
    client.put("/activities", json=_activity(source_native_id="inserted-during-traversal"))

    page2 = client.get(
        "/activities/search", params={"limit": 2, "cursor": page1["next_cursor"]}
    ).json()
    seen_ids.extend(item["id"] for item in page2["items"])

    page3 = client.get(
        "/activities/search", params={"limit": 2, "cursor": page2["next_cursor"]}
    ).json()
    seen_ids.extend(item["id"] for item in page3["items"])

    # 남은 페이지까지 마저 순회
    cursor = page3["next_cursor"]
    while cursor:
        page = client.get("/activities/search", params={"limit": 2, "cursor": cursor}).json()
        seen_ids.extend(item["id"] for item in page["items"])
        cursor = page["next_cursor"]

    assert len(seen_ids) == len(set(seen_ids)), "순회 도중 삽입으로 중복 id가 생김"
    # 순회 시작 전에 존재하던 5건은 반드시 정확히 한 번씩 나타나야 한다(중간에 삽입된 문서가
    # 이미 지나간 페이지에 끼어들어 밀어내는 일이 없어야 함).
    all_docs = client.get("/activities").json()["items"]
    initial_ids = {d["id"] for d in all_docs if d["source_native_id"].startswith("initial-")}
    assert initial_ids.issubset(set(seen_ids))


def test_cursor_pagination_survives_deletes_between_page_fetches(client):
    """이미 반환한 문서가 순회 도중 삭제돼도, 아직 순회 전인 다른 문서들의 등장 여부에는 영향이
    없어야 한다(중복·누락 없음)."""
    created = []
    for i in range(6):
        created.append(client.put("/activities", json=_activity(source_native_id=str(i))).json())

    seen_ids: list[str] = []

    page1 = client.get("/activities/search", params={"limit": 2}).json()
    seen_ids.extend(item["id"] for item in page1["items"])

    # 이미 반환된 문서 중 하나를 삭제(운영자가 방금 지운 상황)
    client.delete(f"/activities/{page1['items'][0]['id']}")

    cursor = page1["next_cursor"]
    while cursor:
        page = client.get("/activities/search", params={"limit": 2, "cursor": cursor}).json()
        seen_ids.extend(item["id"] for item in page["items"])
        cursor = page["next_cursor"]

    assert len(seen_ids) == len(set(seen_ids)), "삭제 이후 중복 id가 생김"
    # 삭제된 문서는 삭제되기 "전"에 이미 page1에서 반환됐으므로 seen_ids에는 여전히 정확히 한 번
    # 나타나야 한다 — 즉 6건 전체가 정확히 한 번씩(중복도 누락도 없이) 나타나는지 확인한다.
    assert set(seen_ids) == {d["id"] for d in created}
