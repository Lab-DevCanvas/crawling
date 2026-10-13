"""로그인·세션 정책 테스트 — 외부 제공자·저장소·서명 없이 정책만 본다.

정책이 틀리면 조용히 틀린다. 세션이 끊긴 뒤에도 갱신이 통과하면 로그아웃이 동작하지 않는데,
화면상으로는 로그아웃이 된 것처럼 보인다. 그래서 그 경계를 테스트로 고정한다.
"""

from __future__ import annotations

import asyncio
from dataclasses import fields as dataclass_fields
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from src.core.ports.token_codec import TokenClaims, TokenKind
from src.core.services.account.login import (
    LoginService,
    SessionLifetimes,
    SessionNotActive,
    UnknownProvider,
)
from src.core.types.account.enums import IdentityProvider, Role
from src.core.types.account.models import Account, ProviderIdentity, Session
from src.shared.errors.account import AuthSetupMissingError

_NOW = datetime(2026, 10, 10, 12, 0, tzinfo=UTC)


class _Provider:
    """정해진 신원을 돌려주는 가짜 제공자."""

    def __init__(self, provider: IdentityProvider, identity: ProviderIdentity) -> None:
        self._provider = provider
        self._identity = identity
        self.verified: list[str] = []

    @property
    def provider(self) -> IdentityProvider:
        return self._provider

    async def verify(self, credential: str) -> ProviderIdentity:
        self.verified.append(credential)
        return self._identity


class _Accounts:
    """계정 저장소 가짜 — 딕셔너리 하나로 충분하다."""

    def __init__(self, existing: Account | None = None) -> None:
        self.by_subject: dict[tuple[str, str], Account] = {}
        self.by_id: dict[str, Account] = {}
        self.logins: list[str] = []
        self.email_updates: list[tuple[str, str | None]] = []
        if existing is not None:
            self._put(existing)

    def _put(self, account: Account) -> None:
        key = (account.identity.provider.value, account.identity.subject)
        self.by_subject[key] = account
        self.by_id[account.account_id] = account

    async def find_by_identity(self, identity: ProviderIdentity) -> Account | None:
        return self.by_subject.get((identity.provider.value, identity.subject))

    async def find_by_id(self, account_id: str) -> Account | None:
        return self.by_id.get(account_id)

    async def create(self, account: Account) -> None:
        self._put(account)

    async def update_email(self, account_id: str, email: str | None) -> None:
        self.email_updates.append((account_id, email))
        account = self.by_id.get(account_id)
        if account is not None:
            account.identity.email = email

    async def record_login(self, account_id: str, *, at: object) -> None:
        self.logins.append(account_id)

    async def get_profile(self, account_id: str) -> Any:
        return None

    async def save_profile(self, profile: Any) -> None: ...

    async def delete_profile(self, account_id: str) -> bool:
        return False

    async def save_snapshot(self, snapshot: Any) -> None: ...

    async def get_snapshot(self, snapshot_id: str) -> Any:
        return None


class _Sessions:
    """세션 저장소 가짜 — 만료는 보지 않고 있다/없다만 본다(정책 테스트의 관심사다)."""

    def __init__(self) -> None:
        self.live: dict[tuple[str, str], Session] = {}
        self.touched: list[tuple[str, str, Any]] = []
        self.created: list[Session] = []

    async def create(self, session: Session) -> None:
        self.live[(session.account_id, session.session_id)] = session
        self.created.append(session)

    async def is_active(self, account_id: str, session_id: str) -> bool:
        return (account_id, session_id) in self.live

    async def revoke(self, account_id: str, session_id: str) -> None:
        self.live.pop((account_id, session_id), None)

    async def revoke_all(self, account_id: str) -> int:
        keys = [key for key in self.live if key[0] == account_id]
        for key in keys:
            del self.live[key]
        return len(keys)

    async def touch(self, account_id: str, session_id: str, *, expires_at: Any) -> None:
        self.touched.append((account_id, session_id, expires_at))


class _Codec:
    """서명하지 않고 내용을 그대로 담아 두는 가짜 — 정책 테스트는 서명 방식에 관심이 없다."""

    def __init__(self) -> None:
        self.signed: list[tuple[TokenClaims, Any]] = []

    def sign(self, claims: TokenClaims, *, expires_at: Any) -> str:
        self.signed.append((claims, expires_at))
        return f"{claims.account_id}|{claims.session_id}|{expires_at.isoformat()}"

    def verify(self, token: str) -> TokenClaims:
        account_id, session_id, _ = token.split("|", 2)
        return TokenClaims(account_id=account_id, session_id=session_id, kind=TokenKind.REFRESH)


def _ids() -> Any:
    counter = iter(f"id-{index}" for index in range(1, 100))
    return lambda: next(counter)


def _default_identity() -> ProviderIdentity:
    return ProviderIdentity(
        provider=IdentityProvider.GOOGLE, subject="google-sub-1", email="user@example.com"
    )


def _service(
    *,
    accounts: _Accounts | None = None,
    sessions: _Sessions | None = None,
    codec: _Codec | None = None,
    identity: ProviderIdentity | None = None,
    operator_emails: frozenset[str] = frozenset(),
    providers: Any = None,
) -> tuple[LoginService, _Accounts, _Sessions, _Codec]:
    accounts = accounts or _Accounts()
    sessions = sessions or _Sessions()
    codec = codec or _Codec()
    identity = identity or _default_identity()
    service = LoginService(
        providers=(
            providers if providers is not None else [_Provider(IdentityProvider.GOOGLE, identity)]
        ),
        accounts=accounts,
        sessions=sessions,
        tokens=codec,
        now=lambda: _NOW,
        new_id=_ids(),
        operator_emails=operator_emails,
    )
    return service, accounts, sessions, codec


# ---------------------------------------------------------------------------
# 첫 로그인이 회원가입이다
# ---------------------------------------------------------------------------
def test_a_first_login_creates_the_account():
    service, accounts, _, _ = _service()

    asyncio.run(service.log_in(IdentityProvider.GOOGLE, "credential"))

    assert len(accounts.by_id) == 1
    created = next(iter(accounts.by_id.values()))
    assert created.identity.subject == "google-sub-1"
    assert created.role is Role.USER


def test_a_second_login_reuses_the_same_account():
    """같은 사람이 다시 로그인했을 때 계정이 하나 더 생기면 프로필과 이력이 끊긴다."""
    service, accounts, _, _ = _service()

    asyncio.run(service.log_in(IdentityProvider.GOOGLE, "credential"))
    asyncio.run(service.log_in(IdentityProvider.GOOGLE, "credential"))

    assert len(accounts.by_id) == 1


def test_the_account_is_found_by_provider_subject_not_by_email():
    """제공자가 이메일을 바꿔 주거나 가려 줘도 같은 계정이어야 한다."""
    existing = Account(
        account_id="existing",
        identity=ProviderIdentity(
            provider=IdentityProvider.GOOGLE, subject="google-sub-1", email="old@example.com"
        ),
        role=Role.USER,
        created_at=_NOW,
    )
    changed_email = ProviderIdentity(
        provider=IdentityProvider.GOOGLE, subject="google-sub-1", email="new@example.com"
    )
    service, accounts, _, _ = _service(accounts=_Accounts(existing), identity=changed_email)

    asyncio.run(service.log_in(IdentityProvider.GOOGLE, "credential"))

    assert list(accounts.by_id) == ["existing"]


# ---------------------------------------------------------------------------
# 첫 운영자
# ---------------------------------------------------------------------------
def test_a_listed_email_becomes_an_operator_on_first_login():
    service, accounts, _, _ = _service(operator_emails=frozenset({"user@example.com"}))

    asyncio.run(service.log_in(IdentityProvider.GOOGLE, "credential"))

    assert next(iter(accounts.by_id.values())).role is Role.OPERATOR


@pytest.mark.parametrize("listed", ["USER@Example.com", "  user@example.com  "])
def test_the_operator_list_comparison_ignores_case_and_spacing(listed: str):
    """제공자가 대문자 표기를 주거나 설정에 공백이 섞여도 운영자 지정이 빗나가지 않아야 한다."""
    service, accounts, _, _ = _service(operator_emails=frozenset({listed}))

    asyncio.run(service.log_in(IdentityProvider.GOOGLE, "credential"))

    assert next(iter(accounts.by_id.values())).role is Role.OPERATOR


def test_an_existing_account_keeps_its_stored_role_even_if_listed():
    """목록을 매 로그인 참조하면 역할이 설정에 사는 것과 같아진다 — 저장소가 진실이어야 한다."""
    existing = Account(
        account_id="existing",
        identity=ProviderIdentity(
            provider=IdentityProvider.GOOGLE, subject="google-sub-1", email="user@example.com"
        ),
        role=Role.USER,
        created_at=_NOW,
    )
    service, accounts, _, _ = _service(
        accounts=_Accounts(existing), operator_emails=frozenset({"user@example.com"})
    )

    asyncio.run(service.log_in(IdentityProvider.GOOGLE, "credential"))

    assert accounts.by_id["existing"].role is Role.USER


def test_an_account_without_an_email_is_not_promoted():
    """제공자가 이메일을 주지 않는 경우가 있다. 빈 값이 목록의 빈 항목과 맞아떨어져서는 안 된다."""
    no_email = ProviderIdentity(provider=IdentityProvider.APPLE, subject="apple-sub-1", email=None)
    service, accounts, _, _ = _service(
        identity=no_email,
        providers=[_Provider(IdentityProvider.APPLE, no_email)],
        operator_emails=frozenset({"", "  "}),
    )

    asyncio.run(service.log_in(IdentityProvider.APPLE, "credential"))

    assert next(iter(accounts.by_id.values())).role is Role.USER


# ---------------------------------------------------------------------------
# 세션과 갱신 — 즉시 무효화의 실제 지점
# ---------------------------------------------------------------------------
def test_logging_in_opens_one_session():
    service, _, sessions, _ = _service()

    asyncio.run(service.log_in(IdentityProvider.GOOGLE, "credential", client_label="브라우저"))

    assert len(sessions.created) == 1
    assert sessions.created[0].client_label == "브라우저"


def test_refresh_after_logout_is_refused():
    """이것이 통하지 않으면 로그아웃이 동작하지 않는다 — 화면상으로는 된 것처럼 보인다."""
    service, _, sessions, _ = _service()
    tokens = asyncio.run(service.log_in(IdentityProvider.GOOGLE, "credential"))
    session = sessions.created[0]

    asyncio.run(service.log_out(session.account_id, session.session_id))

    with pytest.raises(SessionNotActive):
        asyncio.run(service.refresh(tokens.refresh_token))


def test_refresh_extends_the_same_session_instead_of_opening_a_new_one():
    """갱신마다 새 세션을 만들면 사용자가 보는 기기 목록이 갱신마다 바뀐다."""
    service, _, sessions, _ = _service()
    tokens = asyncio.run(service.log_in(IdentityProvider.GOOGLE, "credential"))

    asyncio.run(service.refresh(tokens.refresh_token))

    assert len(sessions.created) == 1
    assert len(sessions.touched) == 1


def test_refresh_issues_both_tokens_again():
    service, _, _, _ = _service()
    tokens = asyncio.run(service.log_in(IdentityProvider.GOOGLE, "credential"))

    renewed = asyncio.run(service.refresh(tokens.refresh_token))

    assert renewed.access_token and renewed.refresh_token
    assert renewed.access_expires_at < renewed.refresh_expires_at


def test_logging_out_everywhere_revokes_every_session_and_reports_the_count():
    service, _, sessions, _ = _service()
    asyncio.run(service.log_in(IdentityProvider.GOOGLE, "credential"))
    asyncio.run(service.log_in(IdentityProvider.GOOGLE, "credential"))
    account_id = sessions.created[0].account_id

    revoked = asyncio.run(service.log_out_everywhere(account_id))

    assert revoked == 2
    assert sessions.live == {}


def test_logging_out_an_unknown_session_is_not_an_error():
    """결과가 같으므로 실패로 다루지 않는다 — 다루면 호출부가 무의미한 분기를 갖는다."""
    service, _, _, _ = _service()

    asyncio.run(service.log_out("없는계정", "없는세션"))


# ---------------------------------------------------------------------------
# 토큰 수명과 담는 내용
# ---------------------------------------------------------------------------
def test_the_access_token_lives_shorter_than_the_refresh_token():
    service, _, _, codec = _service()

    asyncio.run(service.log_in(IdentityProvider.GOOGLE, "credential"))

    assert codec.signed[0][1] < codec.signed[1][1]


def test_the_session_lifetime_matches_the_refresh_lifetime():
    """둘이 다르면 토큰은 유효한데 세션이 없다 또는 그 반대가 생기고, 판단 근거가 없다."""
    service, _, sessions, codec = _service()

    asyncio.run(service.log_in(IdentityProvider.GOOGLE, "credential"))

    assert sessions.created[0].expires_at == codec.signed[1][1]


def test_tokens_carry_the_session_identifier():
    """세션 식별자가 없으면 매 요청 세션 확인이 불가능해지고 즉시 무효화도 사라진다."""
    service, _, sessions, codec = _service()

    asyncio.run(service.log_in(IdentityProvider.GOOGLE, "credential"))

    assert codec.signed[0][0].session_id == sessions.created[0].session_id


def test_token_claims_do_not_carry_the_role():
    """역할을 담으면 권한을 뺏어도 토큰이 만료될 때까지 그 권한이 남는다."""
    assert {field.name for field in dataclass_fields(TokenClaims)} == {
        "account_id",
        "session_id",
        "kind",
    }


def test_lifetimes_can_be_overridden_at_assembly():
    """수명은 정책이므로 조립 지점에서 정할 수 있어야 한다."""
    codec = _Codec()
    identity = _default_identity()
    service = LoginService(
        providers=[_Provider(IdentityProvider.GOOGLE, identity)],
        accounts=_Accounts(),
        sessions=_Sessions(),
        tokens=codec,
        now=lambda: _NOW,
        new_id=_ids(),
        lifetimes=SessionLifetimes(access=timedelta(seconds=30), refresh=timedelta(hours=1)),
    )

    asyncio.run(service.log_in(IdentityProvider.GOOGLE, "credential"))

    assert codec.signed[0][1] == _NOW + timedelta(seconds=30)
    assert codec.signed[1][1] == _NOW + timedelta(hours=1)


# ---------------------------------------------------------------------------
# 조립 실수
# ---------------------------------------------------------------------------
def test_an_unassembled_provider_is_refused():
    service, _, _, _ = _service()

    with pytest.raises(UnknownProvider):
        asyncio.run(service.log_in(IdentityProvider.APPLE, "credential"))


def test_assembling_without_any_provider_is_allowed():
    """제공자가 없어도 조립을 막지 않는다.

    막으면 **로그아웃과 갱신까지 함께 막힌다** — 그 둘은 제공자를 쓰지 않는데도 같은 서비스에
    있고, 제공자 식별자를 비운 환경에서 기존 세션을 끊을 수단이 사라진다(유출 토큰을 막는 유일한
    수단이다). 설정 누락은 로그인 시점에 503으로 가른다(아래 테스트).
    """
    LoginService(
        providers=[],
        accounts=_Accounts(),
        sessions=_Sessions(),
        tokens=_Codec(),
        now=lambda: _NOW,
        new_id=_ids(),
    )


# ---------------------------------------------------------------------------
# 이메일 동기화
# ---------------------------------------------------------------------------
def test_a_changed_provider_email_is_written_back():
    """계정은 변하지 않는 외부 식별자로 찾으므로 이메일이 바뀌어도 로그인은 성공한다 — 맞춰
    주지 않으면 저장된 주소가 조용히 낡는다. 그 값은 유일한 연락 수단이고 첫 운영자 지정의
    기준이기도 하다."""
    identity = ProviderIdentity(
        provider=IdentityProvider.GOOGLE, subject="subject-1", email="old@example.com"
    )
    existing = Account(
        account_id="acc-1",
        identity=identity,
        role=Role.USER,
        created_at=_NOW,
    )
    accounts = _Accounts(existing)
    service, _, _sessions, _codec = _service(
        accounts=accounts,
        identity=ProviderIdentity(
            provider=IdentityProvider.GOOGLE, subject="subject-1", email="new@example.com"
        ),
    )

    asyncio.run(service.log_in(IdentityProvider.GOOGLE, "credential"))

    assert accounts.email_updates == [("acc-1", "new@example.com")]


def test_an_unchanged_email_is_not_written():
    """바뀌지 않았는데 쓰면 로그인마다 쓰기가 한 번 늘고, 그 쓰기는 아무것도 바꾸지 않는다."""
    identity = ProviderIdentity(
        provider=IdentityProvider.GOOGLE, subject="subject-1", email="same@example.com"
    )
    accounts = _Accounts(
        Account(account_id="acc-1", identity=identity, role=Role.USER, created_at=_NOW)
    )
    service, _, _sessions, _codec = _service(
        accounts=accounts,
        identity=ProviderIdentity(
            provider=IdentityProvider.GOOGLE, subject="subject-1", email="same@example.com"
        ),
    )

    asyncio.run(service.log_in(IdentityProvider.GOOGLE, "credential"))

    assert accounts.email_updates == []


def test_a_missing_provider_email_does_not_erase_the_stored_one():
    """제공자가 주지 않았을 때 덮으면 이전에 확인된 주소가 공백으로 바뀌어 가진 정보가 줄어든다."""
    accounts = _Accounts(
        Account(
            account_id="acc-1",
            identity=ProviderIdentity(
                provider=IdentityProvider.GOOGLE, subject="subject-1", email="kept@example.com"
            ),
            role=Role.USER,
            created_at=_NOW,
        )
    )
    service, _, _sessions, _codec = _service(
        accounts=accounts,
        identity=ProviderIdentity(
            provider=IdentityProvider.GOOGLE, subject="subject-1", email=None
        ),
    )

    asyncio.run(service.log_in(IdentityProvider.GOOGLE, "credential"))

    assert accounts.email_updates == []
    assert accounts.by_id["acc-1"].identity.email == "kept@example.com"


# ---------------------------------------------------------------------------
# 제공자가 하나도 없을 때
# ---------------------------------------------------------------------------
def test_logging_out_works_without_any_provider():
    """로그아웃은 제공자를 쓰지 않는다. 조립을 막으면 제공자 식별자를 비운 환경에서 기존 세션을
    끊을 수단이 사라진다 — 유출 토큰을 막는 유일한 수단이다."""
    sessions = _Sessions()
    sessions.live[("acc-1", "sess-1")] = Session(
        session_id="sess-1",
        account_id="acc-1",
        issued_at=_NOW,
        expires_at=_NOW + timedelta(days=14),
    )
    service = LoginService(
        providers=[],
        accounts=_Accounts(),
        sessions=sessions,
        tokens=_Codec(),
        now=lambda: _NOW,
        new_id=_ids(),
    )

    asyncio.run(service.log_out("acc-1", "sess-1"))

    assert sessions.live == {}


def test_logging_in_without_any_provider_is_a_setup_failure():
    """설정 누락(503)과 받을 수 없는 제공자(422)를 가른다 — 같은 응답으로 묶으면 고치는 사람이
    어디를 봐야 하는지 알 수 없다."""
    service = LoginService(
        providers=[],
        accounts=_Accounts(),
        sessions=_Sessions(),
        tokens=_Codec(),
        now=lambda: _NOW,
        new_id=_ids(),
    )

    with pytest.raises(AuthSetupMissingError):
        asyncio.run(service.log_in(IdentityProvider.GOOGLE, "credential"))
