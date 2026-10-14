"""
조립 지점(`src/api/deps.py`)이 실제로 무엇을 끼우는지 고정한다.

**왜 따로 필요한가**: 다른 계정 테스트는 `get_login_service`와 `get_account_repository`를 통째로
가짜로 바꾼다(`tests/unit/conftest.py`). 그래야 외부 제공자 없이 전 흐름을 돌릴 수 있지만, 그
대가로 **조립 코드가 한 번도 실행되지 않는다.** 그 결과 아래 네 가지는 한 줄만 고쳐도 전체
스위트가 통과했다:

- 서명 비밀값이 비었을 때의 거부 — 지우면 설치된 라이브러리 버전에 따라 **빈 키로 서명이
  성립하거나**(누구나 아무 계정의 토큰을 만들 수 있다) **원인을 말하지 않는 500이 난다.**
  둘 다 받아들일 수 없다.
- 운영자 이메일 전달 — 끊으면 운영자를 만드는 **유일한 수단**이 조용히 멈춘다.
- 제공자 검증기 재사용 — 끊으면 요청마다 새로 만들어져 공개 키 캐시가 늘 비고, "모르는 키에
  바로 다시 받지 않는다"는 보호가 한 번도 작동하지 않는다.
- 쓰기 경로의 커밋 시점 — 기본 scope의 정리는 **응답을 보낸 뒤에** 돌아서, 커밋이 실패해도
  클라이언트는 이미 성공 응답과 토큰을 받은 상태가 된다.

그래서 이 파일은 가짜를 쓰지 않고 **provider 함수를 직접 부른다.**
"""

from __future__ import annotations

import pytest
from fastapi import Depends

from src.api import deps
from src.core.services.account.login import LoginService
from src.core.types.account.enums import IdentityProvider
from src.infra.auth.jwt_codec import JwtCodec
from src.shared.config import get_settings
from src.shared.errors.account import AuthSetupMissingError


@pytest.fixture(autouse=True)
def _clear_provider_cache():
    """설정별로 캐시되는 검증기를 테스트마다 비운다 — 안 비우면 앞 테스트의 설정이 남는다."""
    deps._identity_providers.cache_clear()
    yield
    deps._identity_providers.cache_clear()


def _settings(monkeypatch, **values: str):
    for key, value in values.items():
        monkeypatch.setenv(key.upper(), value)
    get_settings.cache_clear()
    return get_settings()


# ---------------------------------------------------------------------------
# 서명 비밀값
# ---------------------------------------------------------------------------
def test_a_blank_signing_secret_is_refused(monkeypatch):
    """빈 비밀값을 받으면 안 된다.

    **라이브러리의 동작에 기대지 않는다.** 빈 HMAC 키를 PyJWT 2.10은 그대로 받아들이고 2.15는
    거부한다 — 이 저장소는 `pyjwt>=2.9`로 범위를 열어 두므로 어느 쪽이 설치될지 정해져 있지 않다.
    둘 다 받아들일 수 없는 결과다: 받아들이는 버전에서는 **누구나 아무 계정의 토큰을 만들 수
    있고**, 거부하는 버전에서는 원인을 말하지 않는 500이 난다. 그래서 우리가 먼저 막고 무엇을
    채워야 하는지 적은 503을 돌려준다.

    (처음에는 "라이브러리가 막아 주지 않는다"를 테스트로 단언했는데, 그것이 버전에 따라 달라
    CI에서 깨졌다. 제3자의 동작을 단언하지 않는다.)
    """
    _settings(monkeypatch, jwt_secret="")

    with pytest.raises(AuthSetupMissingError, match="JWT_SECRET"):
        deps.get_token_codec()


@pytest.mark.parametrize("blank", ["", "   ", "\t"])
def test_whitespace_is_not_a_secret(monkeypatch, blank):
    """공백만 있는 값을 비밀값으로 받으면 위와 같은 상태가 된다."""
    _settings(monkeypatch, jwt_secret=blank)

    with pytest.raises(AuthSetupMissingError):
        deps.get_token_codec()


def test_blank_secret_is_rejected_before_codec_construction(monkeypatch):
    """공급자 버전의 빈 키 처리에 의존하지 않고 조립 경계에서 차단한다."""
    _settings(monkeypatch, jwt_secret="")

    def unexpected_codec(*args, **kwargs):
        pytest.fail("빈 키로 코덱을 생성하면 안 된다")

    monkeypatch.setattr("src.infra.auth.jwt_codec.JwtCodec", unexpected_codec)
    with pytest.raises(AuthSetupMissingError):
        deps.get_token_codec()


def test_a_configured_secret_builds_a_working_codec(monkeypatch):
    _settings(monkeypatch, jwt_secret="assembled-secret")

    assert isinstance(deps.get_token_codec(), JwtCodec)


# ---------------------------------------------------------------------------
# 제공자 조립
# ---------------------------------------------------------------------------
def test_the_configured_provider_is_assembled(monkeypatch):
    settings = _settings(monkeypatch, google_oauth_client_id="client-id", apple_oauth_client_id="")

    providers = deps._identity_providers(
        settings.google_oauth_client_id,
        settings.google_oauth_jwks_url,
        settings.apple_oauth_client_id,
        settings.apple_oauth_jwks_url,
    )

    assert [p.provider for p in providers] == [IdentityProvider.GOOGLE]


def test_provider_verifiers_are_reused_for_the_same_settings(monkeypatch):
    """요청마다 새로 만들면 공개 키 캐시가 늘 비어 **로그인마다 외부 호출이 나가고**, 모르는 키에
    대한 재요청 보호가 한 번도 작동하지 않는다(그 보호는 인스턴스에 산다)."""
    settings = _settings(monkeypatch, google_oauth_client_id="client-id")
    args = (
        settings.google_oauth_client_id,
        settings.google_oauth_jwks_url,
        settings.apple_oauth_client_id,
        settings.apple_oauth_jwks_url,
    )

    first = deps._identity_providers(*args)
    second = deps._identity_providers(*args)

    assert first[0] is second[0]


def test_different_settings_get_different_verifiers(monkeypatch):
    """설정을 갈았는데 옛 검증기가 재사용되면 대상(`aud`) 확인이 옛 값으로 남는다."""
    settings = _settings(monkeypatch, google_oauth_client_id="client-a")
    first = deps._identity_providers(
        "client-a",
        settings.google_oauth_jwks_url,
        "",
        settings.apple_oauth_jwks_url,
    )
    second = deps._identity_providers(
        "client-b",
        settings.google_oauth_jwks_url,
        "",
        settings.apple_oauth_jwks_url,
    )

    assert first[0] is not second[0]


# ---------------------------------------------------------------------------
# 운영자 이메일 전달
# ---------------------------------------------------------------------------
def _login_service(monkeypatch, fake_db, *, operator_emails: str) -> LoginService:
    _settings(
        monkeypatch,
        jwt_secret="assembled-secret",
        google_oauth_client_id="client-id",
        operator_emails=operator_emails,
    )
    repository = _FakeAccounts()
    service = deps.get_login_service(
        accounts=repository,
        sessions=deps.get_session_store(fake_db),
        tokens=deps.get_token_codec(),
    )
    assert isinstance(service, LoginService)
    return service


class _FakeAccounts:
    """조립이 무엇을 넘기는지만 보므로 저장소는 비어 있어도 된다."""

    async def find_by_identity(self, identity): ...
    async def find_by_id(self, account_id): ...
    async def create(self, account): ...
    async def update_email(self, account_id, email): ...
    async def record_login(self, account_id, *, at): ...
    async def get_profile(self, account_id): ...
    async def save_profile(self, profile): ...
    async def delete_profile(self, account_id): ...
    async def save_snapshot(self, snapshot): ...
    async def get_snapshot(self, snapshot_id): ...


def test_operator_emails_reach_the_policy(monkeypatch, fake_db):
    """끊어지면 운영자를 만드는 유일한 수단이 조용히 멈춘다 — 설정에 적어도 아무도 운영자가
    되지 않는다."""
    service = _login_service(monkeypatch, fake_db, operator_emails="A@Example.com, b@example.com")

    assert service._operator_emails == frozenset({"a@example.com", "b@example.com"})


def test_an_empty_operator_setting_yields_no_operators(monkeypatch, fake_db):
    """빈 설정이 빈 항목 하나로 새어 들어가면 이메일 없는 계정이 운영자가 될 수 있다."""
    service = _login_service(monkeypatch, fake_db, operator_emails="")

    assert service._operator_emails == frozenset()


# ---------------------------------------------------------------------------
# 쓰기 경로의 커밋 시점
# ---------------------------------------------------------------------------
def _repository_scopes() -> dict[str, str | None]:
    """계정 저장소를 받는 provider마다 어떤 scope로 받는지."""
    import inspect

    scopes: dict[str, str | None] = {}
    for name in (
        "get_login_service",
        "get_profile_service",
        "get_account_service",
    ):
        signature = inspect.signature(getattr(deps, name))
        default = signature.parameters["accounts"].default
        scopes[name] = getattr(default, "scope", None)
    from src.api.auth import dependencies as auth_deps

    default = inspect.signature(auth_deps.require_operator).parameters["accounts"].default
    scopes["require_operator"] = getattr(default, "scope", None)
    return scopes


def test_every_consumer_of_the_account_store_uses_function_scope():
    """기본 scope의 `yield` 의존성은 정리가 **응답을 보낸 뒤에** 돈다. 커밋을 소유하는 자리가 그
    정리이므로, 기본 scope로 받으면 커밋이 실패해도 클라이언트는 이미 성공 응답과 토큰을 받은
    상태가 된다 — 로그인은 성공했는데 계정 행이 없는 상태가 만들어진다.

    실제로 그렇게 동작하는 것을 확인했고, 그래서 **받는 자리 전부**를 본다. 하나만 빠뜨리면 그
    경로에서만 같은 일이 조용히 일어난다.
    """
    assert _repository_scopes() == {
        "get_login_service": "function",
        "get_profile_service": "function",
        "get_account_service": "function",
        "require_operator": "function",
    }


def test_the_teardown_of_a_request_scoped_dependency_runs_after_the_response():
    """위 테스트의 근거를 이 저장소 안에 고정한다.

    프레임워크의 동작이므로 우리 코드로 막을 수 없다 — 바뀌면 위 규칙의 이유가 달라지므로 그때
    다시 판단해야 한다. 여기서 확인하지 않으면 "왜 function scope인가"가 근거 없는 관례로 남는다.
    """
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()

    def request_scoped():
        yield "x"
        raise RuntimeError("정리가 실패했다")

    @app.get("/request-scope")
    def _request_scope(value: str = Depends(request_scoped)):
        return {"ok": True}

    @app.get("/function-scope")
    def _function_scope(value: str = Depends(request_scoped, scope="function")):
        return {"ok": True}

    client = TestClient(app, raise_server_exceptions=False)

    # 응답이 먼저 나갔으므로 정리의 실패가 클라이언트에 닿지 않는다.
    assert client.get("/request-scope").status_code == 200
    # function scope는 응답 전에 돌아 실패가 드러난다.
    assert client.get("/function-scope").status_code == 500
