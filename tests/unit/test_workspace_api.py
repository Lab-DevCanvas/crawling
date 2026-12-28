"""개인 작업공간의 계정 격리·동시 쓰기·입력 한도를 검증한다."""

from tests.unit.conftest import bearer, log_in, only_header


def test_workspace_requires_auth(auth_client):
    assert auth_client.get("/accounts/me/workspace").status_code == 401


def test_workspace_isolation_and_conflict(auth_client):
    first = log_in(auth_client, "first@example.com")
    second = log_in(auth_client, "second@example.com")
    only_header(auth_client)
    path = "/accounts/me/workspace"
    value = {"revision": 0, "data": {"savedIds": ["abc"], "applyPlanIds": ["def"]}}
    saved = auth_client.put(path, headers=bearer(first), json=value)
    assert saved.status_code == 200
    assert saved.json()["revision"] == 1
    assert auth_client.get(path, headers=bearer(second)).json()["data"]["savedIds"] == []
    assert auth_client.put(path, headers=bearer(first), json=value).status_code == 409
    value["revision"] = 1
    value["data"]["savedIds"] = []
    assert auth_client.put(path, headers=bearer(first), json=value).status_code == 200
    assert auth_client.get(path, headers=bearer(first)).json()["data"]["savedIds"] == []


def test_workspace_rejects_owner_and_unbounded_messages(auth_client):
    log_in(auth_client)
    path = "/accounts/me/workspace"
    assert (
        auth_client.put(path, json={"revision": 0, "data": {}, "account_id": "other"}).status_code
        == 422
    )
    assert (
        auth_client.put(
            path, json={"revision": 0, "data": {"savedIds": ["abc"] * 1001}}
        ).status_code
        == 422
    )


def test_workspace_pins_round_trip_and_limit(auth_client):
    log_in(auth_client)
    path = "/accounts/me/workspace"
    conversations = [
        {
            "id": f"c{i}",
            "title": "대화",
            "updatedAt": "",
            "isPinned": True,
            "messages": [
                {"id": "m", "role": "user", "text": "질문", "createdAt": "", "isPinned": True}
            ],
        }
        for i in range(5)
    ]
    value = {"revision": 0, "data": {"conversations": conversations}}
    assert auth_client.put(path, json=value).status_code == 200
    loaded = auth_client.get(path).json()
    assert (
        loaded["data"]["conversations"]
        == auth_client.put(path, json={**value, "revision": 1}).json()["data"]["conversations"]
    )
    assert loaded["data"]["conversations"][0]["messages"][0]["isPinned"] is True
    conversations.append({"id": "six", "title": "추가", "updatedAt": "", "isPinned": True})
    assert auth_client.put(path, json={**value, "revision": 2}).status_code == 422
    conversations[0]["isPinned"] = False
    assert auth_client.put(path, json={**value, "revision": 2}).status_code == 200


def test_workspace_legacy_pins_and_duplicate_messages(auth_client):
    log_in(auth_client)
    path = "/accounts/me/workspace"
    message = {"id": "m", "role": "assistant", "text": "답변", "createdAt": ""}
    conversation = {"id": "c", "title": "기존", "updatedAt": "", "messages": [message]}
    value = {"revision": 0, "data": {"conversations": [conversation]}}
    response = auth_client.put(path, json=value)
    assert response.status_code == 200
    saved = response.json()["data"]["conversations"][0]
    assert saved["isPinned"] is False
    assert saved["messages"][0]["isPinned"] is False
    conversation["messages"].append(message)
    assert auth_client.put(path, json={**value, "revision": 1}).status_code == 422


def test_fit_history(auth_client):
    path = "/accounts/me/fit-history"
    assert auth_client.get(path).status_code == 401
    a = bearer(log_in(auth_client, "one@example.com"))
    b = bearer(log_in(auth_client, "two@example.com"))
    only_header(auth_client)

    def send(action):
        return auth_client.post(path, headers=a, json={"id": "item", "action": action})

    assert send("unknown").status_code == 422
    assert send("dismiss").json()["rows"][0]["action"] == "dismiss"
    assert auth_client.get(path, headers=b).json()["rows"] == []
    assert send("view").json()["rows"][0]["action"] == "dismiss"
    workspace = "/accounts/me/workspace"
    assert (
        auth_client.put(
            workspace, headers=a, json={"revision": 0, "data": {"savedIds": ["item"]}}
        ).status_code
        == 200
    )
    assert send("reset").json()["rows"] == []
    assert send("apply").json()["savedAt"]["item"] > 0
    assert auth_client.get(workspace, headers=a).json()["revision"] == 1


def test_counts(auth_client, fake_db):
    path = "/accounts/me/fit-counts"
    data = {"viewed": 3, "clicked": 1, "saved": 0}
    assert auth_client.post(path, json=data).status_code == 401
    log_in(auth_client)
    assert auth_client.post(path, json=data).status_code == 204
    assert auth_client.post(path, json=data).status_code == 204
    row = fake_db.recommendation_daily_counts.find_one()
    assert row.pop("_id")
    assert row == {"viewed": 6, "clicked": 2, "saved": 0}
    for bad in ({"saved": -1}, {"clicked": 101}, {"id": "x"}):
        assert auth_client.post(path, json={**data, **bad}).status_code == 422
