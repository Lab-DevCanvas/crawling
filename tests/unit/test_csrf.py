"""
쿠키로 인증되는 쓰기 요청이 **다른 사이트에서 시작되지 않았는지** 고정한다.

토큰을 헤더로만 받던 때에는 이 공격이 구조적으로 불가능했다 — 다른 사이트의 화면은 우리 헤더를
붙일 수 없기 때문이다. 쿠키로 옮기면서 그 전제가 사라졌다: 브라우저는 쿠키를 **자동으로** 싣는다.

감사에서 실제로 성립했다. `Origin: https://evil.example`에 쿠키만 실어 `POST /auth/logout-all`을
보냈더니 **200과 함께 세션이 끊겼다.** 응답은 못 읽어도 일어난 일은 되돌릴 수 없다.
"""

from __future__ import annotations

import pytest

from tests.unit.conftest import log_in

EVIL = "https://evil.example"
FRONT = "https://front.example"


def test_a_cross_site_write_is_refused(auth_client):
    """공격자 화면의 `<form method=post>` 하나가 사용자의 쿠키를 달고 도착하는 길을 닫는다."""
    log_in(auth_client)

    response = auth_client.post("/auth/logout-all", headers={"Sec-Fetch-Site": "cross-site"})

    assert response.status_code == 403


def test_a_cross_site_write_by_origin_alone_is_refused(auth_client, monkeypatch):
    """`Sec-Fetch-Site`를 보내지 않는 브라우저도 있다 — 그때는 출처로 본다."""
    from src.shared.config import get_settings

    monkeypatch.setenv("CORS_ALLOW_ORIGINS", '["https://front.example"]')
    get_settings.cache_clear()
    log_in(auth_client)

    response = auth_client.post("/auth/logout-all", headers={"Origin": EVIL})

    assert response.status_code == 403


def test_a_cross_site_write_from_an_allowed_origin_passes(auth_client, monkeypatch):
    """프런트는 **다른 주소에 있다** — 그 쓰기를 막으면 로그인 자체가 403으로 깨진다.

    브라우저가 보내는 모든 쓰기 요청에 `cross-site`가 붙으므로, 출처를 보지 않고 거절하면
    허용 목록을 좁히는 순간 우리 프런트가 함께 막힌다. 그리고 깨지는 방식이 403이라 원인이
    CORS처럼 보인다.
    """
    from src.shared.config import get_settings

    monkeypatch.setenv("CORS_ALLOW_ORIGINS", f'["{FRONT}"]')
    get_settings.cache_clear()
    log_in(auth_client)

    response = auth_client.post(
        "/auth/logout",
        headers={"Sec-Fetch-Site": "cross-site", "Origin": FRONT},
    )

    assert response.status_code == 200, response.text


def test_a_wildcard_does_not_let_another_site_write(auth_client, monkeypatch):
    """`*`는 명시가 아니다 — 그 상태에서는 우리 프런트와 공격자를 가릴 근거가 없다.

    막아서 잃는 것도 없다: 목록이 `*`인 동안에는 자격증명을 허용하지 않으므로 쿠키가 다른
    출처로 흐르지 않는다.
    """
    from src.shared.config import get_settings

    monkeypatch.setenv("CORS_ALLOW_ORIGINS", '["*"]')
    get_settings.cache_clear()
    log_in(auth_client)

    response = auth_client.post(
        "/auth/logout-all",
        headers={"Sec-Fetch-Site": "cross-site", "Origin": EVIL},
    )

    assert response.status_code == 403


def test_a_cross_site_write_without_an_origin_is_refused(auth_client, monkeypatch):
    """출처를 붙이지 않고 다른 사이트라고만 말하는 요청은 통과시킬 근거가 없다."""
    from src.shared.config import get_settings

    monkeypatch.setenv("CORS_ALLOW_ORIGINS", f'["{FRONT}"]')
    get_settings.cache_clear()
    log_in(auth_client)

    response = auth_client.post("/auth/logout-all", headers={"Sec-Fetch-Site": "cross-site"})

    assert response.status_code == 403


def test_a_same_site_write_passes(auth_client):
    """막기만 하고 통과시키지 않으면 **사용자가 아무것도 할 수 없다.**"""
    log_in(auth_client)

    response = auth_client.post("/auth/logout", headers={"Sec-Fetch-Site": "same-origin"})

    assert response.status_code == 200, response.text


def test_a_caller_without_browser_headers_passes(auth_client):
    """브라우저가 아닌 호출자는 그 값을 붙이지 않는다 — 막으면 그쪽이 전부 막힌다.

    그 경로는 쿠키가 아니라 헤더로 인증하므로 이 공격의 대상이 아니다 — 공격자가 피해자의
    헤더를 만들 수 없다.
    """
    log_in(auth_client)

    assert auth_client.post("/auth/logout").status_code == 200


@pytest.mark.parametrize("method", ["GET"])
def test_reads_are_not_blocked(auth_client, method):
    """조회를 막으면 다른 사이트에 걸린 링크가 전부 깨진다 — 그리고 조회는 상태를 바꾸지 않는다."""
    log_in(auth_client)

    response = auth_client.request(method, "/accounts/me", headers={"Sec-Fetch-Site": "cross-site"})

    assert response.status_code == 200
