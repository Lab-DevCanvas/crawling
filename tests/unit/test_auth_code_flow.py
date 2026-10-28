"""
브라우저를 상대하는 로그인(코드 흐름)과 **토큰을 쿠키로 싣는 것**을 고정한다.

왜 이 길이 있는가: ID 토큰을 받는 길은 "누군가 이미 ID 토큰을 들고 있다"를 전제한다. 프런트에
로그인 화면이 없는 동안에는 그 누군가가 없으므로, 아무도 로그인할 수 없다. 이 길은 **이 서버가**
사용자를 제공자로 보내고 돌아온 코드를 교환한다.

쿠키로 옮긴 이유: `httpOnly` 쿠키는 자바스크립트가 읽지 못한다 — 화면에 끼어든 코드가 토큰을
가져갈 수 없다. 헤더 방식은 토큰을 자바스크립트가 들고 있어야 하므로 그 길이 열려 있었다.
"""

from __future__ import annotations

import httpx
import pytest

from src.api.auth.transport import ACCESS_COOKIE, REFRESH_COOKIE
from tests.unit.conftest import CREDENTIAL_PREFIX, log_in

#: 교환이 성공했을 때 제공자가 돌려주는 모양. `id_token`이 그 뒤 검증의 입력이다.
_EXCHANGED = {"id_token": f"{CREDENTIAL_PREFIX}browser@example.com", "token_type": "Bearer"}


def _exchange_transport(payload: dict | None, status: int = 200) -> httpx.MockTransport:
    """제공자의 토큰 교환 응답을 흉내낸다."""

    def handle(request: httpx.Request) -> httpx.Response:
        if payload is None:
            return httpx.Response(status, text="refused")
        return httpx.Response(status, json=payload)

    return httpx.MockTransport(handle)


def _configure(monkeypatch) -> None:
    """브라우저 로그인에 필요한 설정을 채운다.

    캐시를 비우는 이유: `get_settings()`는 한 번 읽은 설정을 재사용한다. 픽스처가 클라이언트를
    만들 때 이미 한 번 읽혔으므로, 비우지 않으면 **여기서 넣은 값이 보이지 않는다.**
    """
    from src.shared.config import get_settings

    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "test-secret")
    monkeypatch.setenv("GOOGLE_OAUTH_REDIRECT_URI", "https://api.example/auth/google/callback")
    monkeypatch.setenv("OAUTH_SUCCESS_REDIRECT", "https://front.example/signed-in")
    get_settings.cache_clear()


@pytest.fixture
def exchanging(monkeypatch):
    """제공자의 토큰 교환 응답을 흉내낸다.

    **포트 구현을 바꿔 끼운다.** 모듈 속성을 가로채지 않는 이유: 그 교환은 포트 뒤에 있고
    (`AuthorizationCodeExchangePort`), 라우터는 그 계약만 안다. 모듈 속성을 가로채면 구현이
    옮겨 간 날 **대역이 걸리지 않고 조용히 실제 구현이 돈다** — 실제로 그렇게 깨졌다.

    전송만 바꾸고 나머지는 실제 구현을 쓴다. 교환 전체를 가짜로 만들면 범위·인자·실패 판정 같은
    **실제 구현의 동작이 확인 밖으로 나간다.**
    """

    def install(payload: dict | None, status: int = 200) -> None:
        from src.api import deps
        from src.api.main import app
        from src.infra.auth.oauth_code import (
            CodeExchangeConfig,
            GoogleAuthorizationCodeExchange,
        )
        from src.shared.config import get_settings

        def exchange():
            s = get_settings()
            return GoogleAuthorizationCodeExchange(
                CodeExchangeConfig(
                    client_id=s.google_oauth_client_id,
                    client_secret=s.google_oauth_client_secret,
                    redirect_uri=s.google_oauth_redirect_uri,
                    authorize_url=s.google_oauth_authorize_url,
                    token_url=s.google_oauth_token_url,
                ),
                transport=_exchange_transport(payload, status),
            )

        app.dependency_overrides[deps.get_code_exchange] = exchange

    yield install

    from src.api import deps
    from src.api.main import app

    app.dependency_overrides.pop(deps.get_code_exchange, None)


def _walk_callback(client, **params) -> object:
    """시작 경로를 거친 뒤 콜백을 밟는다 — **브라우저가 하는 그대로.**

    시작을 건너뛸 수 없는 이유: 서버는 시작할 때 심은 표식과 돌아온 표식을 견준다. 그 대조가
    **다른 사람의 로그인 흐름을 내 브라우저에 밀어 넣는 것**을 막으므로, 확인도 그 흐름을
    지나야 한다. 건너뛰고 통과하게 만들면 그 보호가 꺼진 것을 확인이 눈감아 준다.
    """
    start = client.get("/auth/google/start", follow_redirects=False)
    state = start.headers["location"].split("state=")[1].split("&")[0]
    return client.get(
        "/auth/google/callback",
        params={"state": state, **params},
        follow_redirects=False,
    )


# ---------------------------------------------------------------------------
# 쿠키로 싣는다 — 기존 길에서도
# ---------------------------------------------------------------------------
def test_logging_in_sets_http_only_cookies(auth_client):
    """쿠키를 심지 않으면 브라우저가 매 요청에 토큰을 손으로 붙여야 한다."""
    response = auth_client.post(
        "/auth/google/login",
        json={"credential": f"{CREDENTIAL_PREFIX}a@example.com", "client_label": None},
    )

    assert response.status_code == 200
    for name in (ACCESS_COOKIE, REFRESH_COOKIE):
        assert name in response.cookies, f"{name} 쿠키가 없다"
    # `httpOnly`가 빠지면 자바스크립트가 토큰을 읽을 수 있다 — 쿠키로 옮긴 이유가 사라진다.
    assert "httponly" in response.headers.get("set-cookie", "").lower()


def test_the_body_still_carries_the_tokens(auth_client):
    """브라우저가 아닌 호출자는 쿠키 저장고를 갖지 않는다 — 몸통을 없애면 그쪽이 막힌다."""
    tokens = log_in(auth_client)

    assert tokens["access_token"]
    assert tokens["refresh_token"]


def test_a_protected_call_works_with_only_the_cookie(auth_client):
    """헤더를 붙이지 않아도 통과해야 한다 — 그게 쿠키로 옮긴 목적이다."""
    log_in(auth_client)

    response = auth_client.get("/accounts/me")

    assert response.status_code == 200, response.text


def test_the_cookie_wins_over_a_stale_header(auth_client):
    """헤더를 먼저 보면 **낡은 토큰을 든 화면이 새 쿠키를 무시하고 계속 돈다.**

    그 화면은 로그아웃돼도 한동안 동작하고, 아무것도 실패하지 않으므로 아무도 모른다.
    """
    log_in(auth_client)

    response = auth_client.get("/accounts/me", headers={"Authorization": "Bearer stale-garbage"})

    assert response.status_code == 200, "낡은 헤더가 쿠키를 이겼다"


def test_logging_out_clears_the_cookies(auth_client):
    """치우지 않으면 **로그아웃한 사용자가 계속 인증된 채로 남는다.**"""
    log_in(auth_client)

    auth_client.post("/auth/logout")

    assert auth_client.get("/accounts/me").status_code == 401


def test_refreshing_works_from_the_cookie_without_a_body(auth_client):
    """브라우저는 Refresh 토큰을 쿠키로 보낸다 — 몸통을 요구하면 그쪽 갱신이 막힌다."""
    log_in(auth_client)

    response = auth_client.post("/auth/refresh", json={})

    assert response.status_code == 200, response.text
    assert ACCESS_COOKIE in response.cookies, "갱신이 새 쿠키를 심지 않았다"


def test_refreshing_without_any_token_is_refused(auth_client):
    """증명이 없으면 거절한다 — 갱신은 "지금 누구인가"를 묻는 일이다."""
    assert auth_client.post("/auth/refresh", json={}).status_code == 401


# ---------------------------------------------------------------------------
# 브라우저를 제공자로 보내는 경로
# ---------------------------------------------------------------------------
def test_start_refuses_when_the_browser_flow_is_not_configured(auth_client):
    """조용히 넘기면 사용자가 제공자 화면에서 "잘못된 요청"을 본다 — 그 화면은 우리 설정이
    비었다는 사실을 말해 주지 않는다."""
    response = auth_client.get("/auth/google/start", follow_redirects=False)

    assert response.status_code == 503


def test_start_sends_the_user_to_the_provider(auth_client, monkeypatch):
    _configure(monkeypatch)

    response = auth_client.get("/auth/google/start", follow_redirects=False)

    assert response.status_code == 302
    location = response.headers["location"]
    assert location.startswith("https://accounts.google.com/")
    # `openid`가 빠지면 교환은 성공하지만 ID 토큰이 오지 않는다 — 신원을 확인할 수단이 사라진다.
    assert "openid" in location
    assert "response_type=code" in location
    assert "redirect_uri=" in location


# ---------------------------------------------------------------------------
# 제공자가 돌려보낸 요청을 받는 경로
# ---------------------------------------------------------------------------
def test_the_callback_finishes_the_login_and_sets_cookies(auth_client, monkeypatch, exchanging):
    """교환한 ID 토큰은 **ID 토큰을 받는 길과 같은 경로**를 지나야 한다."""
    _configure(monkeypatch)
    exchanging(_EXCHANGED)

    response = _walk_callback(auth_client, code="provider-code")

    assert response.status_code == 302, response.text
    assert response.headers["location"] == "https://front.example/signed-in"
    assert ACCESS_COOKIE in response.cookies


def test_the_callback_does_not_put_tokens_in_the_url(auth_client, monkeypatch, exchanging):
    """주소에 담으면 주소창·이력·리퍼러에 토큰이 남는다."""
    _configure(monkeypatch)
    exchanging(_EXCHANGED)

    response = _walk_callback(auth_client, code="provider-code")

    assert "token" not in response.headers["location"]


def test_the_callback_ignores_a_requested_destination(auth_client, monkeypatch, exchanging):
    """요청이 주는 주소로 보내면 공격자가 사용자를 자기 화면으로 보낸다(열린 리다이렉트).

    사용자가 보기에는 우리 주소에서 시작해 진짜 로그인을 거쳤으므로 **의심할 이유가 없다.**
    """
    _configure(monkeypatch)
    exchanging(_EXCHANGED)

    response = _walk_callback(auth_client, code="provider-code", next="https://evil.example/login")

    assert response.headers["location"] == "https://front.example/signed-in"


def test_an_exchange_without_an_id_token_is_refused(auth_client, monkeypatch, exchanging):
    """비어 있는 것을 넘기면, 범위가 바뀐 날 **아무도 아닌 사람이 들어온다.**"""
    _configure(monkeypatch)
    exchanging({"access_token": "only-this", "token_type": "Bearer"})

    response = _walk_callback(auth_client, code="provider-code")

    assert response.status_code == 401


def test_a_failed_exchange_is_refused(auth_client, monkeypatch, exchanging):
    _configure(monkeypatch)
    exchanging(None, status=400)

    response = _walk_callback(auth_client, code="provider-code")

    assert response.status_code == 401


def test_the_callback_refuses_without_a_destination(auth_client, monkeypatch, exchanging):
    """복귀 주소가 없으면 로그인은 성공해도 **사용자가 아무 데도 가지 못한다.**"""
    from src.shared.config import get_settings

    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "test-secret")
    monkeypatch.setenv("GOOGLE_OAUTH_REDIRECT_URI", "https://api.example/cb")
    get_settings.cache_clear()
    exchanging(_EXCHANGED)

    response = _walk_callback(auth_client, code="provider-code")

    assert response.status_code == 503


# ---------------------------------------------------------------------------
# 결함 주입으로 드러난 구멍 둘
# ---------------------------------------------------------------------------
def test_a_cross_site_cookie_is_always_secure(auth_client, monkeypatch):
    """`SameSite=None`은 `Secure`를 **함께** 요구한다.

    빠지면 브라우저가 그 쿠키를 **아예 저장하지 않는다** — 서버는 성공을 돌려주고, 사용자는
    로그인한 것처럼 보이는 화면을 받은 뒤 다음 요청에서 로그아웃된다. 그 실패는 서버 로그에
    아무것도 남기지 않는다. 결함 주입에서 이 조합이 통과했다.
    """
    from src.shared.config import get_settings

    monkeypatch.setenv("OAUTH_COOKIE_CROSS_SITE", "true")
    get_settings.cache_clear()

    response = auth_client.post(
        "/auth/google/login",
        json={"credential": f"{CREDENTIAL_PREFIX}x@example.com", "client_label": None},
    )

    headers = response.headers.get_list("set-cookie")
    assert headers, "쿠키를 심지 않았다"
    for header in headers:
        lowered = header.lower()
        if "samesite=none" in lowered:
            assert "secure" in lowered, f"다른 출처에 보내면서 Secure가 없다: {header}"


def test_a_same_site_cookie_is_not_marked_secure_locally(auth_client, monkeypatch):
    """평문으로 도는 로컬에서 `Secure`를 붙이면 브라우저가 저장하지 않아 로그인이 안 된다."""
    from src.shared.config import get_settings

    monkeypatch.setenv("OAUTH_COOKIE_CROSS_SITE", "false")
    get_settings.cache_clear()

    response = auth_client.post(
        "/auth/google/login",
        json={"credential": f"{CREDENTIAL_PREFIX}y@example.com", "client_label": None},
    )

    for header in response.headers.get_list("set-cookie"):
        assert "secure" not in header.lower(), f"평문 환경에서 Secure를 붙였다: {header}"


def test_logging_out_actually_sends_cookie_removal(auth_client):
    """세션만 끊고 쿠키를 남기면, 브라우저는 그 토큰을 **만료될 때까지 계속 보낸다.**

    앞선 확인은 그 뒤 호출이 401인 것만 봤는데, 세션이 끊겨 401이 되므로 **쿠키를 치우지 않아도
    통과했다**(결함 주입에서 드러났다). 그래서 치우라는 지시가 실제로 나가는지 본다.
    """
    log_in(auth_client)

    response = auth_client.post("/auth/logout")

    headers = " ".join(response.headers.get_list("set-cookie")).lower()
    assert ACCESS_COOKIE in headers, "Access 쿠키를 치우라는 지시가 없다"
    assert REFRESH_COOKIE in headers, "Refresh 쿠키를 치우라는 지시가 없다"
    # 지우는 지시는 수명을 0으로(또는 과거로) 보낸다.
    assert "max-age=0" in headers or "expires=" in headers


# ---------------------------------------------------------------------------
# 다른 출처에 쿠키를 보내려면 HTTPS가 필요하다 — 그 사실을 실제로 확인한다
# ---------------------------------------------------------------------------
def test_a_secure_cookie_does_not_travel_over_plain_http(auth_client, monkeypatch):
    """`Secure` 쿠키는 평문으로 **전송되지 않는다.**

    그래서 다른 출처에 쿠키를 보내는 설정(`SameSite=None`+`Secure`)을 켠 채 평문으로 서비스하면,
    로그인은 성공하고 쿠키도 심어지는데 **그 뒤 모든 요청이 401이 된다.** 서버 로그에는 아무것도
    남지 않는다 — 요청이 토큰 없이 도착했을 뿐이다.

    이 확인이 그 제약을 못박는다. 실제 앱을 띄워 확인했을 때 이것이 드러났고, 그때 그 증상을
    결함으로 오해할 뻔했다.
    """
    from src.shared.config import get_settings

    monkeypatch.setenv("OAUTH_COOKIE_CROSS_SITE", "true")
    get_settings.cache_clear()

    # `auth_client`는 평문(`http://testserver`)으로 말을 건다.
    auth_client.post(
        "/auth/google/login",
        json={"credential": f"{CREDENTIAL_PREFIX}z@example.com", "client_label": None},
    )

    assert auth_client.get("/accounts/me").status_code == 401, (
        "평문인데 Secure 쿠키가 실렸다 — 그러면 이 제약이 사라진 것이고, "
        "운영에서 쿠키가 보호되지 않는다는 뜻이다"
    )


def test_the_same_login_works_over_https(monkeypatch, fake_db, accounts):
    """같은 설정에서 HTTPS면 쿠키가 실린다 — 앞 확인이 "쿠키가 아예 안 된다"가 아님을 못박는다."""
    from fastapi.testclient import TestClient

    from src.api import deps
    from src.api.main import app
    from src.core.services.account.login import LoginService
    from src.infra import db as db_module
    from src.infra.auth.jwt_codec import JwtCodec
    from src.infra.auth.session_store_mongo import MongoSessionStore
    from src.shared.config import get_settings
    from tests.unit.conftest import GOOGLE_CLIENT_ID, JWT_SECRET, FakeProvider

    monkeypatch.setenv("JWT_SECRET", JWT_SECRET)
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", GOOGLE_CLIENT_ID)
    monkeypatch.setenv("OAUTH_COOKIE_CROSS_SITE", "true")
    get_settings.cache_clear()

    original_get_db = db_module.get_db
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
            operator_emails=[],
        )

    app.dependency_overrides[original_get_db] = lambda: fake_db
    app.dependency_overrides[deps.get_login_service] = login_service
    app.dependency_overrides[deps.get_account_repository] = lambda: accounts
    try:
        with TestClient(app, base_url="https://testserver") as secure:
            secure.post(
                "/auth/google/login",
                json={"credential": f"{CREDENTIAL_PREFIX}s@example.com", "client_label": None},
            )

            assert secure.get("/accounts/me").status_code == 200
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 시작과 콜백을 잇는 표식 — 다른 사람의 로그인을 밀어 넣는 것을 막는다
# ---------------------------------------------------------------------------
def test_start_plants_a_state_cookie(auth_client, monkeypatch):
    """심지 않으면 콜백이 **견줄 것이 없다** — 그러면 대조가 있으나 마나다."""
    from src.api.auth.cookies import STATE_COOKIE

    _configure(monkeypatch)

    response = auth_client.get("/auth/google/start", follow_redirects=False)

    assert STATE_COOKIE in response.cookies
    headers = " ".join(response.headers.get_list("set-cookie")).lower()
    # 값이 비밀은 아니지만, 화면의 코드가 읽어 맞출 수 있으면 대조가 뜻을 잃는다.
    assert "httponly" in headers


def test_the_state_in_the_url_matches_the_cookie(auth_client, monkeypatch):
    """제공자에게 보낸 값과 심은 값이 다르면, 정상 로그인이 **항상 거절된다.**"""
    from src.api.auth.cookies import STATE_COOKIE

    _configure(monkeypatch)

    response = auth_client.get("/auth/google/start", follow_redirects=False)
    sent = response.headers["location"].split("state=")[1].split("&")[0]

    assert sent == response.cookies[STATE_COOKIE]


def test_a_callback_without_a_state_cookie_is_refused(auth_client, monkeypatch, exchanging):
    """공격자가 미리 받아 둔 코드를 피해자에게 밟게 하는 길을 닫는다.

    그 대조가 없으면 서버는 교환에 성공해 **공격자 계정의 세션을 피해자 브라우저에 심는다** —
    그 뒤 피해자가 넣는 정보는 공격자가 읽는 계정에 쌓인다.
    """
    _configure(monkeypatch)
    exchanging(_EXCHANGED)

    # 시작을 거치지 않았으므로 표식 쿠키가 없다.
    response = auth_client.get(
        "/auth/google/callback",
        params={"code": "planted", "state": "guessed"},
        follow_redirects=False,
    )

    assert response.status_code == 401


def test_a_mismatched_state_is_refused(auth_client, monkeypatch, exchanging):
    """쿠키는 있지만 값이 다른 경우 — 공격자가 자기 흐름의 코드를 보낸 모양이다."""
    _configure(monkeypatch)
    exchanging(_EXCHANGED)
    auth_client.get("/auth/google/start", follow_redirects=False)

    response = auth_client.get(
        "/auth/google/callback",
        params={"code": "planted", "state": "not-the-planted-one"},
        follow_redirects=False,
    )

    assert response.status_code == 401


def test_the_state_is_cleared_after_use(auth_client, monkeypatch, exchanging):
    """남겨 두면 같은 값으로 **다시 밟을 수 있다.**"""
    from src.api.auth.cookies import STATE_COOKIE

    _configure(monkeypatch)
    exchanging(_EXCHANGED)

    response = _walk_callback(auth_client, code="provider-code")

    headers = " ".join(response.headers.get_list("set-cookie")).lower()
    assert STATE_COOKIE in headers
    assert "max-age=0" in headers or "expires=" in headers


# ---------------------------------------------------------------------------
# 감사가 "조용히 꺼져 있다"고 지적한 확인들 — 함의가 아니라 등식으로
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(("cross_site", "expected"), [("true", "none"), ("false", "lax")])
def test_the_same_site_value_is_exactly_what_the_switch_says(
    auth_client, monkeypatch, cross_site, expected
):
    """`if "samesite=none" in ...:` 안에 단언을 두면 **그 값이 안 나와도 통과한다.**

    감사에서 `same_site`를 항상 `lax`로 바꿔도 모든 확인이 통과했다 — 교차출처 쿠키 설계를
    통째로 무력화하는 변경이 아무것도 깨지 않았다. 그래서 함의가 아니라 등식으로 본다.
    """
    from src.shared.config import get_settings

    monkeypatch.setenv("OAUTH_COOKIE_CROSS_SITE", cross_site)
    get_settings.cache_clear()

    response = auth_client.post(
        "/auth/google/login",
        json={"credential": f"{CREDENTIAL_PREFIX}ss@example.com", "client_label": None},
    )

    headers = [h.lower() for h in response.headers.get_list("set-cookie")]
    assert headers, "쿠키를 심지 않았다"
    for header in headers:
        assert f"samesite={expected}" in header, f"기대한 값이 아니다: {header}"


def _attributes(header: str) -> dict[str, str]:
    """`set-cookie` 한 줄에서 **값이 아닌 속성**만 뽑는다."""
    parts = [piece.strip().lower() for piece in header.split(";")[1:]]
    found: dict[str, str] = {}
    for piece in parts:
        name, _, value = piece.partition("=")
        # 수명은 심을 때와 지울 때 다른 것이 정상이다 — 비교에서 뺀다.
        if name in {"max-age", "expires"}:
            continue
        found[name] = value
    return found


def test_clearing_uses_the_same_attributes_as_setting(auth_client):
    """속성이 하나라도 다르면 브라우저가 **다른 쿠키로 보아 지우지 않는다.**

    그러면 로그아웃한 뒤에도 브라우저가 토큰을 계속 보낸다. 세션이 끊겨 401이 되므로 **아무도
    알아채지 못한다** — 감사에서 `clear_tokens`의 속성을 전부 어긋나게 바꿔도 모든 확인이
    통과했다.
    """
    set_headers = {
        header.split("=")[0].lower(): _attributes(header)
        for header in auth_client.post(
            "/auth/google/login",
            json={"credential": f"{CREDENTIAL_PREFIX}p@example.com", "client_label": None},
        ).headers.get_list("set-cookie")
    }

    clear_headers = {
        header.split("=")[0].lower(): _attributes(header)
        for header in auth_client.post("/auth/logout").headers.get_list("set-cookie")
    }

    assert set_headers and clear_headers
    for name, attributes in clear_headers.items():
        assert name in set_headers, f"심은 적 없는 쿠키를 지운다: {name}"
        assert attributes == set_headers[name], (
            f"`{name}`의 속성이 심을 때와 다르다 — 브라우저가 지우지 못한다: "
            f"{attributes} != {set_headers[name]}"
        )


def test_the_browser_flow_is_only_open_for_the_provider_we_implement(auth_client, monkeypatch):
    """막지 않으면 다른 제공자 경로가 사용자를 **구글 로그인 화면으로** 보낸다.

    그 실패는 한참 뒤(검증 단계)에 401로만 드러나고, 사용자는 왜 다른 제공자 화면이 떴는지
    알 수 없다. 교환 구현이 생기면 그때 이 제한을 푼다.
    """
    _configure(monkeypatch)

    assert auth_client.get("/auth/apple/start", follow_redirects=False).status_code == 503
    assert (
        auth_client.get(
            "/auth/apple/callback",
            params={"code": "c", "state": "s"},
            follow_redirects=False,
        ).status_code
        == 503
    )


def test_the_provider_we_implement_still_works(auth_client, monkeypatch):
    """막기만 하고 열지 않으면 아무도 로그인할 수 없다."""
    _configure(monkeypatch)

    assert auth_client.get("/auth/google/start", follow_redirects=False).status_code == 302
