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


def posix_shell_runs() -> bool:
    """`bash`로 POSIX 셸 스크립트를 실제로 돌릴 수 있는 환경인가.

    검사 대상이 아니라 **환경**을 본다. Windows에서는 `bash`가 WSL의 것으로 잡혀 Windows 경로의
    스크립트를 열지 못하는 일이 있고(`execvpe(/bin/bash) failed`), 그러면 스크립트가 멀쩡해도 그
    테스트만 빨간불이 된다 — 그 빨간불이 상주하면 사람이 전체 결과를 읽지 않게 된다.

    단언을 느슨하게 하지 않고 **돌릴 수 없는 환경에서만** 건너뛴다. 배포가 도는 CI는 POSIX라
    거기서는 항상 실행된다. 여기 둔 이유는 두 테스트 파일이 같은 판정을 쓰기 때문이다 — 양쪽에
    베껴 두면 한쪽만 고쳐져 두 파일이 서로 다른 조건으로 건너뛰게 된다.
    """
    import subprocess

    try:
        probe = subprocess.run(["bash", "-c", "printf ok"], capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return False
    return probe.returncode == 0 and probe.stdout.strip() == b"ok"
