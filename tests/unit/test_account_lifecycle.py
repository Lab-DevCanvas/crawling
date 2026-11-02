"""표시 이름의 지속성과 탈퇴 후 개인 데이터·세션 차단을 검증한다."""

import asyncio
import re

from src.core.services.account.nickname import new_nickname
from src.infra.repositories.workspace_repository import WorkspaceRepository
from tests.unit.conftest import bearer, log_in, only_header


def test_generated_nickname_format():
    assert re.fullmatch(r"[가-힣]+[0-9]{8}", new_nickname())


def test_nickname_persists_and_is_editable(auth_client):
    log_in(auth_client)
    before = auth_client.get("/accounts/me").json()["nickname"]
    assert re.fullmatch(r"[가-힣]+[0-9]{8}", before)
    assert auth_client.get("/accounts/me").json()["nickname"] == before
    assert (
        auth_client.patch("/accounts/me", json={"nickname": "  새로운도전자  "}).status_code == 200
    )
    log_in(auth_client)
    assert auth_client.get("/accounts/me").json()["nickname"] == "새로운도전자"
    for value in ("", "a", "x" * 41, "<script>"):
        assert auth_client.patch("/accounts/me", json={"nickname": value}).status_code == 422


def test_existing_account_gets_a_name_once(auth_client, accounts):
    log_in(auth_client)
    account = next(iter(accounts.accounts.values()))
    account.nickname = None
    first = auth_client.get("/accounts/me").json()["nickname"]
    assert first and first == auth_client.get("/accounts/me").json()["nickname"]


def test_withdrawal_deletes_own_data_and_all_sessions(auth_client, accounts, fake_db):
    first = log_in(auth_client)
    old_id = auth_client.get("/accounts/me").json()["account_id"]
    auth_client.put("/accounts/me/profile", json={"preferences": {"interest_categories": ["개발"]}})
    auth_client.put("/accounts/me/workspace", json={"revision": 0, "data": {"savedIds": ["abc"]}})
    second_session = log_in(auth_client)
    other = log_in(auth_client, "other@example.com")
    only_header(auth_client)
    assert auth_client.delete("/accounts/me", headers=bearer(first)).status_code == 204
    assert old_id not in accounts.accounts
    assert old_id not in accounts.profiles
    assert fake_db.user_workspaces.find_one({"_id": old_id}) == {"_id": old_id, "deleted": True}
    assert auth_client.get("/accounts/me", headers=bearer(second_session)).status_code == 401
    assert auth_client.get("/accounts/me", headers=bearer(other)).status_code == 200
    only_header(auth_client)
    log_in(auth_client)
    assert auth_client.get("/accounts/me").json()["account_id"] != old_id


def test_withdrawal_blocks_late_workspace_writes(fake_db):
    asyncio.run(_late_writes(fake_db))


async def _late_writes(fake_db):
    repo = WorkspaceRepository(fake_db)
    await repo.close("gone")
    assert not await repo.replace("gone", 0, {"savedIds": ["abc"]})
    assert not await repo.replace("gone", 1, {"savedIds": ["abc"]})
    assert await repo.read("gone") == {"revision": 0, "data": {}}
