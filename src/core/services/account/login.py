"""
로그인과 세션 발급의 **정책**.

역할/범위: 외부 제공자가 확인해 준 신원을 받아 계정을 찾거나 만들고, 세션을 열고 토큰 두 개를
만든다. 어느 제공자인지, 어떤 서명 방식인지, 어느 저장소인지는 모른다 — 전부 Port 뒤에 있다.

## 회원가입을 따로 두지 않는다

첫 로그인에서 계정이 없으면 그 자리에서 만든다. 가입 화면을 따로 두면 제공자가 이미 확인해 준
정보를 사용자에게 다시 묻게 된다.

## 세션 하나가 기기 하나다

로그인마다 세션을 새로 만들고, 갱신은 그 세션의 수명만 늘린다. 갱신마다 새 세션을 만들면
"이 기기의 로그인"이 갱신마다 다른 것이 되어 사용자가 보는 기기 목록이 계속 바뀐다.

## 첫 운영자

설정에 둔 이메일 목록에 있는 주소가 **처음 로그인할 때** 운영자 역할을 받아 저장된다. 그 뒤로는
저장소의 역할이 진실이다 — 목록을 매 요청 참조하면 역할이 설정에 사는 것과 같아져, 역할을
저장소에 두기로 한 결정이 무의미해진다.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from src.core.ports.account_repository import AccountRepositoryPort
from src.core.ports.identity_provider import IdentityProviderPort
from src.core.ports.session_store import SessionStorePort
from src.core.ports.token_codec import TokenClaims, TokenCodecPort, TokenKind
from src.core.services.account.nickname import new_nickname
from src.core.types.account.enums import IdentityProvider, Role
from src.core.types.account.models import Account, ProviderIdentity, Session
from src.shared.errors.account import (
    AuthSetupMissingError,
    SessionNotActive,
    TokenInvalid,
    UnknownProvider,
)


@dataclass(frozen=True)
class SessionLifetimes:
    """토큰과 세션의 수명 — 정책이므로 도메인이 갖는다.

    Access가 짧은 이유: 토큰이 브라우저에 있고 평문 경로로 흐르는 동안 탈취될 수 있다. 짧게 두면
    탈취가 쓸모 있는 시간이 줄고, 서버측 세션 폐기와 합쳐 피해 창을 제한한다.

    세션 수명이 Refresh와 같은 이유: 둘이 다르면 "토큰은 유효한데 세션이 없다" 또는 그 반대가
    생기고, 그때 무엇이 맞는지 판단할 근거가 없다.
    """

    access: timedelta = timedelta(minutes=15)
    refresh: timedelta = timedelta(days=14)


@dataclass
class IssuedTokens:
    """로그인·갱신이 돌려주는 것."""

    access_token: str
    refresh_token: str
    access_expires_at: datetime
    refresh_expires_at: datetime


class LoginService:
    """로그인·갱신·로그아웃의 정책.

    `now`와 `new_id`를 주입받는 이유: 시간과 식별자 생성은 테스트에서 고정해야 하는 외부 효과다.
    안에서 직접 부르면 "같은 입력에 같은 결과"가 성립하지 않아 발급 내용을 테스트로 고정할 수 없다.
    """

    def __init__(
        self,
        *,
        providers: Sequence[IdentityProviderPort],
        accounts: AccountRepositoryPort,
        sessions: SessionStorePort,
        tokens: TokenCodecPort,
        now: Callable[[], datetime],
        new_id: Callable[[], str],
        operator_emails: Iterable[str] = (),
        lifetimes: SessionLifetimes = SessionLifetimes(),
    ) -> None:
        # 제공자가 없어도 조립을 막지 않는다. 막으면 **로그아웃과 갱신까지 함께 막힌다** —
        # 그 둘은 제공자를 쓰지 않는데도 같은 서비스에 있고, 제공자 식별자를 비운 환경에서
        # 기존 세션을 끊을 수단이 사라진다(유출 토큰을 막는 유일한 수단이다).
        #
        # 대신 로그인 시점에 가른다: 하나도 없으면 설정 누락(503), 있는데 그 제공자가 아니면
        # 받을 수 없는 값(422)이다. 둘을 같은 응답으로 묶으면 고치는 사람이 어디를 봐야 하는지
        # 알 수 없다.
        self._providers = {provider.provider: provider for provider in providers}
        self._accounts = accounts
        self._sessions = sessions
        self._tokens = tokens
        self._now = now
        self._new_id = new_id
        # 비교는 소문자로 한다 — 제공자가 주는 대문자 표기 때문에 운영자 지정이 빗나가지 않게.
        #
        # 목록이 아니라 `Iterable`로 받는 이유: 설정은 쉼표로 구분한 한 줄이라 조립 지점이
        # 쪼갠 결과를 그대로 넘긴다. 빈 항목 제거와 소문자화를 여기서 한 번만 하면, 쪼개는 쪽이
        # 바뀌어도(설정 형식을 고치더라도) 운영자 판정 규칙은 한 자리에 남는다.
        self._operator_emails = frozenset(
            email.strip().lower() for email in operator_emails if email.strip()
        )
        self._lifetimes = lifetimes

    async def log_in(
        self, provider: IdentityProvider, credential: str, *, client_label: str | None = None
    ) -> IssuedTokens:
        """제공자 증명을 검증해 계정을 열고 토큰을 발급한다."""
        if not self._providers:
            raise AuthSetupMissingError("제공자 식별자 설정이 없어 로그인을 처리할 수 없습니다.")
        adapter = self._providers.get(provider)
        if adapter is None:
            raise UnknownProvider(f"{provider} 제공자 구현이 조립되지 않았다")

        identity = await adapter.verify(credential)
        account = await self._accounts.find_by_identity(identity)
        if account is None:
            account = await self._create_account(identity)
        elif identity.email is not None and identity.email != account.identity.email:
            # 계정은 변하지 않는 외부 식별자로 찾으므로 이메일이 바뀌어도 로그인은 성공한다 —
            # 맞춰 주지 않으면 저장된 주소가 조용히 낡는다. 제공자가 주지 않았을 때(None)는
            # 덮지 않는다: 이전에 확인된 주소를 공백으로 바꾸면 가진 정보가 줄어든다.
            await self._accounts.update_email(account.account_id, identity.email)

        await self._accounts.record_login(account.account_id, at=self._now())
        return await self._open_session(account.account_id, client_label=client_label)

    async def refresh(self, refresh_token: str) -> IssuedTokens:
        """Refresh 토큰으로 새 토큰 두 개를 발급한다.

        **쓰인 Refresh 토큰은 아직 폐기되지 않는다.** 세션 수명만 늘리므로, 같은 토큰을 그 수명
        안에 다시 내면 또 통과한다 — 유출된 토큰이 로그아웃 전까지 반복해 쓰일 수 있고, 그
        반복이 세션 수명을 계속 늘린다. 즉시 무효화는 로그아웃(세션 폐기)으로만 된다.

        그대로 두고 적는 이유: 폐기하려면 세션에 "지금 유효한 Refresh"를 기록하고 토큰에 그
        표식을 실어야 한다(Port·코덱·저장소가 함께 바뀐다). 범위를 나눠 다음 작업으로 두고,
        무엇이 열려 있는지를 설계 문서의 "지금 없는 것"에 적었다 — 적어 두지 않으면 폐기된다고
        믿는 코드가 그 위에 쌓인다.
        """
        claims = self._tokens.verify(refresh_token)
        if claims.kind is not TokenKind.REFRESH:
            # Access 토큰으로 갱신받을 수 있으면 짧은 수명이 무의미해진다 — 탈취한 15분짜리로
            # 14일짜리 한 쌍을 받아 가게 된다.
            raise TokenInvalid("갱신에는 Refresh 토큰만 쓸 수 있다")
        if not await self._sessions.is_active(claims.account_id, claims.session_id):
            # 세션이 끊긴 뒤의 갱신 — 서명은 맞지만 거부한다. 이것이 즉시 무효화의 실제 지점이다.
            raise SessionNotActive("세션이 유효하지 않다 — 다시 로그인해야 한다")

        now = self._now()
        refresh_expires_at = now + self._lifetimes.refresh
        await self._sessions.touch(
            claims.account_id, claims.session_id, expires_at=refresh_expires_at
        )
        return self._sign(claims.account_id, claims.session_id, now)

    async def log_out(self, account_id: str, session_id: str) -> None:
        """이 기기의 로그인만 끊는다."""
        await self._sessions.revoke(account_id, session_id)

    async def log_out_everywhere(self, account_id: str) -> int:
        """모든 기기의 로그인을 끊고 끊은 수를 돌려준다."""
        return await self._sessions.revoke_all(account_id)

    async def _create_account(self, identity: ProviderIdentity) -> Account:
        account = Account(
            account_id=self._new_id(),
            identity=identity,
            role=self._initial_role(identity),
            nickname=new_nickname(),
            created_at=self._now(),
        )
        await self._accounts.create(account)
        return account

    def _initial_role(self, identity: ProviderIdentity) -> Role:
        # 빈 값을 따로 막지 않는 이유: 생성자가 목록에서 빈 항목을 이미 걸러내므로, 이메일이
        # 없는 계정의 빈 문자열은 어느 항목과도 맞지 않는다. 같은 일을 두 곳에서 막으면 한 곳을
        # 지워도 테스트가 통과해 어느 쪽이 실제로 막고 있는지 알 수 없다.
        email = (identity.email or "").strip().lower()
        if email in self._operator_emails:
            return Role.OPERATOR
        return Role.USER

    async def _open_session(self, account_id: str, *, client_label: str | None) -> IssuedTokens:
        now = self._now()
        session = Session(
            session_id=self._new_id(),
            account_id=account_id,
            issued_at=now,
            expires_at=now + self._lifetimes.refresh,
            client_label=client_label,
        )
        await self._sessions.create(session)
        return self._sign(account_id, session.session_id, now)

    def _sign(self, account_id: str, session_id: str, now: datetime) -> IssuedTokens:
        access_expires_at = now + self._lifetimes.access
        refresh_expires_at = now + self._lifetimes.refresh
        return IssuedTokens(
            access_token=self._tokens.sign(
                TokenClaims(account_id=account_id, session_id=session_id, kind=TokenKind.ACCESS),
                expires_at=access_expires_at,
            ),
            refresh_token=self._tokens.sign(
                TokenClaims(account_id=account_id, session_id=session_id, kind=TokenKind.REFRESH),
                expires_at=refresh_expires_at,
            ),
            access_expires_at=access_expires_at,
            refresh_expires_at=refresh_expires_at,
        )
