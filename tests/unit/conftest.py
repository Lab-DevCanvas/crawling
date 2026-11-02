"""
계정·인증 테스트가 함께 쓰는 fixture.

여기 두는 기준: **두 개 이상의 테스트 파일이 같은 조립을 필요로 할 때**만 둔다
(`docs/testing.md`의 불필요한 공용화 금지 원칙). 지금은 전 흐름 테스트와 인가 스위치 테스트가
같은 앱 조립을 쓴다 — 양쪽에 베껴 두면 한쪽만 고쳐져 두 테스트가 서로 다른 것을 검증하게 된다.

가짜로 두는 것은 **외부 제공자와 계정 저장소 둘뿐**이다. 토큰 서명과 세션 저장은 실제 구현을
쓴다 — 그 둘을 가짜로 바꾸면 "서명이 맞는지"와 "세션이 끊기면 거부되는지"가 테스트 대상에서
빠지는데, 그것이 이 계층에서 실제로 틀릴 수 있는 부분이다. 제공자만 가짜인 이유: 실제
Google/Apple을 부르면 테스트가 네트워크와 외부 계정에 묶인다(제공자 토큰 검증 자체는
`test_oidc_identity.py`가 실제 RSA 키로 따로 고정한다).
"""

from __future__ import annotations

from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from src.api import deps
from src.api.main import app
from src.core.services.account.login import LoginService
from src.core.types.account.enums import IdentityProvider
from src.core.types.account.models import (
    Account,
    ProfileSnapshot,
    ProviderIdentity,
    UserProfile,
)
from src.infra.auth.jwt_codec import JwtCodec
from src.infra.auth.session_store_mongo import MongoSessionStore
from tests.shell import usable_bash

#: 이 테스트에서만 쓰는 서명 비밀값.
JWT_SECRET = "test-secret-not-used-anywhere-else"

#: 설정에 넣어 두는 제공자 식별자. 값 자체는 쓰이지 않고 "설정됐는지"만 본다.
GOOGLE_CLIENT_ID = "test-client-id.apps.googleusercontent.com"

#: 가짜 제공자가 이 접두어로 시작하는 증명을 받으면 그 뒤를 이메일로 읽는다 — 테스트가 "누가
#: 로그인하는가"를 고를 수 있게 하기 위함이다. 실제 구현은 그 값을 제공자에게서 받는다.
CREDENTIAL_PREFIX = "fake-credential-for:"

#: 설정에 둔 첫 운영자 이메일.
OPERATOR_EMAIL = "operator@example.com"


class FakeProvider:
    """제공자 증명을 검증한 척하는 구현."""

    def __init__(self, provider: IdentityProvider = IdentityProvider.GOOGLE) -> None:
        self._provider = provider

    @property
    def provider(self) -> IdentityProvider:
        return self._provider

    async def verify(self, credential: str) -> ProviderIdentity:
        from src.infra.auth.oidc_identity import IdentityVerificationFailed

        if not credential.startswith(CREDENTIAL_PREFIX):
            raise IdentityVerificationFailed("제공자 증명을 신뢰할 수 없습니다.")
        email = credential[len(CREDENTIAL_PREFIX) :]
        # 외부 식별자는 이메일에서 파생시킨다 — 같은 이메일로 다시 로그인하면 같은 계정이어야
        # 하고, 그 성질이 실제 제공자(변하지 않는 subject)와 같아야 한다.
        return ProviderIdentity(
            provider=self._provider, subject=f"subject-of-{email}", email=email or None
        )


class FakeAccounts:
    """계정·프로필·스냅샷을 메모리에 담는 저장소."""

    def __init__(self) -> None:
        self.accounts: dict[str, Account] = {}
        self.profiles: dict[str, UserProfile] = {}
        self.snapshots: dict[str, ProfileSnapshot] = {}

    async def find_by_identity(self, identity: ProviderIdentity) -> Account | None:
        return next(
            (
                account
                for account in self.accounts.values()
                if account.identity.provider is identity.provider
                and account.identity.subject == identity.subject
            ),
            None,
        )

    async def find_by_id(self, account_id: str) -> Account | None:
        return self.accounts.get(account_id)

    async def create(self, account: Account) -> None:
        self.accounts[account.account_id] = account

    async def update_email(self, account_id: str, email: str | None) -> None:
        account = self.accounts.get(account_id)
        if account is not None:
            account.identity.email = email

    async def record_login(self, account_id: str, *, at: datetime) -> None:
        account = self.accounts.get(account_id)
        if account is not None:
            account.last_login_at = at

    async def set_nickname(
        self, account_id: str, nickname: str, *, only_if_empty: bool = False
    ) -> str:
        account = self.accounts[account_id]
        if not only_if_empty or account.nickname is None:
            account.nickname = nickname
        return account.nickname

    async def delete_account(self, account_id: str) -> None:
        self.accounts.pop(account_id, None)
        self.profiles.pop(account_id, None)
        self.snapshots = {
            key: value for key, value in self.snapshots.items() if value.account_id != account_id
        }

    async def get_profile(self, account_id: str) -> UserProfile | None:
        return self.profiles.get(account_id)

    async def save_profile(self, profile: UserProfile) -> None:
        self.profiles[profile.account_id] = profile

    async def delete_profile(self, account_id: str) -> bool:
        return self.profiles.pop(account_id, None) is not None

    async def save_snapshot(self, snapshot: ProfileSnapshot) -> None:
        self.snapshots[snapshot.snapshot_id] = snapshot

    async def get_snapshot(self, snapshot_id: str) -> ProfileSnapshot | None:
        return self.snapshots.get(snapshot_id)


@pytest.fixture
def accounts() -> FakeAccounts:
    return FakeAccounts()


@pytest.fixture
def auth_client(fake_db, accounts, monkeypatch):
    """제공자와 계정 저장소만 가짜로 바꾼 TestClient."""
    from src.infra import db as db_module

    # 패치하기 **전에** 원래 함수를 붙잡는다 — 의존성 재정의의 키는 그 함수 객체이고, 패치한
    # 뒤에 읽으면 람다를 키로 등록해 재정의가 걸리지 않는다(실제로 그렇게 전부 401이 났다).
    original_get_db = db_module.get_db

    monkeypatch.setenv("JWT_SECRET", JWT_SECRET)
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", GOOGLE_CLIENT_ID)
    monkeypatch.setattr(db_module, "get_db", lambda: fake_db)
    monkeypatch.setattr("src.api.main.get_db", lambda: fake_db)

    def login_service() -> LoginService:
        return LoginService(
            providers=[FakeProvider()],
            accounts=accounts,
            sessions=MongoSessionStore(fake_db, clock=deps._now),
            tokens=JwtCodec(JWT_SECRET),
            now=deps._now,
            new_id=deps._new_id,
            operator_emails=[OPERATOR_EMAIL],
        )

    app.dependency_overrides[original_get_db] = lambda: fake_db
    app.dependency_overrides[deps.get_login_service] = login_service
    app.dependency_overrides[deps.get_account_repository] = lambda: accounts
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def log_in(client: TestClient, email: str = "user@example.com") -> dict:
    """로그인해 토큰 쌍을 돌려준다."""
    response = client.post(
        "/auth/google/login",
        json={"credential": f"{CREDENTIAL_PREFIX}{email}", "client_label": "pytest"},
    )
    assert response.status_code == 200, response.text
    return response.json()


def bearer(tokens: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def only_header(client: TestClient) -> None:
    """이 클라이언트가 **헤더만으로** 인증하게 한다 — 쿠키를 지운다.

    왜 필요한가: 로그인은 토큰을 쿠키로도 심고, 서버는 쿠키를 **먼저** 본다. 그래서 "틀린 토큰을
    헤더로 보내면 거절되는가"를 확인하려 해도, 같은 클라이언트가 들고 있는 **유효한 쿠키가
    이겨서** 요청이 성공한다 — 그 확인은 아무것도 검증하지 않게 된다.

    쿠키를 먼저 보는 것 자체는 의도한 동작이다(낡은 헤더를 든 화면이 새 쿠키를 무시하고 계속
    도는 것을 막는다). 그래서 동작을 바꾸지 않고, **그 확인만** 헤더 경로를 보도록 한다.
    """
    client.cookies.clear()


def posix_shell_runs() -> bool:
    """`bash`로 POSIX 셸 스크립트를 실제로 돌릴 수 있는 환경인가.

    검사 대상이 아니라 **환경**을 본다. 돌릴 수 없는 환경에서만 건너뛴다 — 단언을 느슨하게
    하지 않는다. 배포가 도는 CI는 POSIX라 거기서는 항상 실행된다.

    판정과 후보 목록은 `tests/shell.py`가 소유한다. 거기 모아 둔 이유: 이름으로만 찾으면
    Windows에서 WSL의 bash가 잡혀 **쓸 수 있는 bash가 있는데도** 건너뛰게 된다. 실제로 그래서
    셸 스크립트를 확인하는 테스트 둘이 사람의 기계에서 한 번도 돌지 않았다.
    """
    return usable_bash() is not None


def posix_bash() -> str:
    """셸 스크립트를 돌릴 때 쓸 실행 파일. 없으면 거절한다.

    이름(`"bash"`)으로 부르지 않는 이유는 위와 같다 — 이름으로 부르면 검증을 통과하지 못한
    bash가 실행된다.
    """
    found = usable_bash()
    assert found, "쓸 수 있는 bash가 없다 — 이 테스트는 건너뛰어야 한다"
    return found
