"""
가입→로그인→조회→프로필 저장→갱신→로그아웃 전 흐름을 HTTP 표면에서 고정한다.

무엇을 가짜로 두고 무엇을 실제 구현으로 두는지, 그 이유는 `tests/unit/conftest.py`가 갖는다.
"""

from __future__ import annotations

import pytest

from src.core.types.account.enums import Role
from src.infra.auth.jwt_codec import JwtCodec
from tests.unit.conftest import (
    CREDENTIAL_PREFIX,
    JWT_SECRET,
    OPERATOR_EMAIL,
    bearer,
    log_in,
    only_header,
)


# ---------------------------------------------------------------------------
# 로그인과 계정 생성
# ---------------------------------------------------------------------------
def test_first_login_creates_the_account(auth_client, accounts):
    """가입 엔드포인트가 따로 없다 — 첫 로그인이 계정을 만든다."""
    assert accounts.accounts == {}

    log_in(auth_client)

    assert len(accounts.accounts) == 1


def test_logging_in_twice_reuses_the_same_account(auth_client, accounts):
    """같은 사람이 다시 로그인할 때 계정이 새로 생기면 프로필이 끊긴다."""
    log_in(auth_client)
    log_in(auth_client)

    assert len(accounts.accounts) == 1


def test_login_issues_two_tokens_with_different_lifetimes(auth_client):
    tokens = log_in(auth_client)

    assert tokens["access_token"] != tokens["refresh_token"]
    assert tokens["access_expires_at"] < tokens["refresh_expires_at"]


def test_a_credential_the_provider_rejects_is_401(auth_client):
    """제공자가 거부한 증명으로 계정이 만들어져서는 안 된다."""
    response = auth_client.post("/auth/google/login", json={"credential": "forged"})

    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHENTICATED"


def test_an_unconfigured_provider_is_422(auth_client):
    """조립되지 않은 제공자는 "그 값은 받을 수 없다"다 — 인증 실패(401)가 아니다."""
    response = auth_client.post(
        "/auth/apple/login", json={"credential": f"{CREDENTIAL_PREFIX}a@b.com"}
    )

    assert response.status_code == 422


def test_an_unknown_provider_name_is_422(auth_client):
    response = auth_client.post("/auth/kakao/login", json={"credential": "x"})

    assert response.status_code == 422


def test_the_configured_email_becomes_an_operator(auth_client, accounts):
    """첫 운영자는 설정에 둔 이메일로 만든다."""
    log_in(auth_client, OPERATOR_EMAIL)

    assert next(iter(accounts.accounts.values())).role is Role.OPERATOR


def test_other_emails_become_users(auth_client, accounts):
    log_in(auth_client, "someone@example.com")

    assert next(iter(accounts.accounts.values())).role is Role.USER


# ---------------------------------------------------------------------------
# 토큰 전달
# ---------------------------------------------------------------------------
def test_a_request_without_a_token_is_401(auth_client):
    response = auth_client.get("/accounts/me")

    assert response.status_code == 401


@pytest.mark.parametrize(
    "header",
    ["", "Bearer", "Bearer ", "Basic abc", "token-without-scheme"],
    ids=["empty", "scheme-only", "scheme-and-space", "wrong-scheme", "no-scheme"],
)
def test_a_malformed_authorization_header_is_401(auth_client, header):
    """없는 것과 모양이 틀린 것을 가려 주지 않는다 — 가려 주면 무엇을 고치면 통과하는지
    알려주는 것과 같다."""
    response = auth_client.get("/accounts/me", headers={"Authorization": header})

    assert response.status_code == 401


def test_a_lowercase_scheme_is_accepted(auth_client):
    """규격이 대소문자를 구분하지 않으므로 구분하면 그 클라이언트만 전부 401이 된다."""
    tokens = log_in(auth_client)

    response = auth_client.get(
        "/accounts/me", headers={"Authorization": f"bearer {tokens['access_token']}"}
    )

    assert response.status_code == 200


def test_a_forged_token_is_401(auth_client):
    tokens = log_in(auth_client)
    forged = tokens["access_token"][:-3] + "AAA"
    # 쿠키를 비운다 — 두면 그 유효한 쿠키가 이겨서 위조 헤더가 쓰이지 않는다(그 이유는
    # `only_header`에 있다).
    only_header(auth_client)

    response = auth_client.get("/accounts/me", headers={"Authorization": f"Bearer {forged}"})

    assert response.status_code == 401


def test_a_refresh_token_signed_with_another_secret_is_401(auth_client):
    """다른 비밀값으로 만든 토큰이 통과하면 서명 검증이 무의미하다.

    **살아 있는 세션**을 가리키는 토큰으로 본다. 없는 세션을 가리키면 서명 검증을 통째로 꺼도
    "세션이 없다"로 401이 나와 이 테스트가 통과한다 — 그러면 서명을 보는지 알 수 없다.
    """
    from datetime import UTC, datetime, timedelta

    from src.core.ports.token_codec import TokenClaims, TokenKind

    real = log_in(auth_client)
    # 쿠키를 비운다 — 두면 **쿠키의 올바른 Refresh 토큰이 쓰여** 위조 토큰이 아예 읽히지 않고,
    # 그러면 이 확인이 서명을 보는지 알 수 없게 된다(그 이유는 `only_header`에 있다).
    only_header(auth_client)
    claims = JwtCodec(JWT_SECRET).verify(real["refresh_token"])

    forged = JwtCodec("another-secret").sign(
        TokenClaims(
            account_id=claims.account_id, session_id=claims.session_id, kind=TokenKind.REFRESH
        ),
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )

    # 같은 토큰을 우리 비밀값으로 서명하면 통과한다는 것을 먼저 보여, 거부 사유가 세션이 아니라
    # 서명임을 못박는다.
    assert (
        auth_client.post("/auth/refresh", json={"refresh_token": real["refresh_token"]}).status_code
        == 200
    )

    # 그 성공한 갱신이 쿠키를 **다시 심었다** — 위조 시도 전에 한 번 더 비운다.
    only_header(auth_client)

    assert auth_client.post("/auth/refresh", json={"refresh_token": forged}).status_code == 401


# ---------------------------------------------------------------------------
# 계정 조회
# ---------------------------------------------------------------------------
def test_me_returns_the_logged_in_account(auth_client):
    tokens = log_in(auth_client, "user@example.com")

    body = auth_client.get("/accounts/me", headers=bearer(tokens)).json()

    assert body["email"] == "user@example.com"
    assert body["provider"] == "GOOGLE"
    assert body["role"] == "USER"


def test_me_does_not_expose_the_provider_subject(auth_client):
    """제공자 계정을 특정할 수 있는 값을 내보낼 이유가 없다."""
    tokens = log_in(auth_client)

    body = auth_client.get("/accounts/me", headers=bearer(tokens)).json()

    assert "subject" not in body


def test_me_is_404_when_the_account_record_is_gone(auth_client, accounts):
    """세션은 살아 있으니 401이 아니다 — 401로 주면 클라이언트가 갱신을 되풀이한다."""
    tokens = log_in(auth_client)
    accounts.accounts.clear()

    response = auth_client.get("/accounts/me", headers=bearer(tokens))

    assert response.status_code == 404


# ---------------------------------------------------------------------------
# 프로필
# ---------------------------------------------------------------------------
def test_an_unsaved_profile_reads_as_empty(auth_client):
    """없음도 정상 상태다 — 최소 프로필로도 판정이 돌아야 한다."""
    tokens = log_in(auth_client)

    body = auth_client.get("/accounts/me/profile", headers=bearer(tokens)).json()

    assert body["completeness"]["filled"] == 0
    assert body["completeness"]["missing"]


def test_saving_and_reading_a_profile(auth_client):
    tokens = log_in(auth_client)
    payload = {
        "eligibility_facts": {
            "age_band": "AGE_25_29",
            "residence_regions": ["11"],
            "activity_regions": ["11", "41"],
            "education_stage": "ENROLLED_UNDERGRADUATE",
            "employment_status": "STUDENT",
            "income_band": "UNDISCLOSED",
        },
        "preferences": {"interest_categories": ["contest"], "activity_mode": "ONLINE"},
    }

    saved = auth_client.put("/accounts/me/profile", json=payload, headers=bearer(tokens))
    assert saved.status_code == 200, saved.text

    read = auth_client.get("/accounts/me/profile", headers=bearer(tokens)).json()
    assert read["eligibility_facts"]["age_band"] == "AGE_25_29"
    assert read["preferences"]["activity_mode"] == "ONLINE"
    assert read["completeness"]["ratio"] == 1.0


def test_saving_replaces_the_whole_profile(auth_client):
    """부분 수정이 아니다 — 보내지 않은 묶음은 비워진다."""
    tokens = log_in(auth_client)
    auth_client.put(
        "/accounts/me/profile",
        json={"eligibility_facts": {"age_band": "AGE_25_29", "residence_regions": ["11"]}},
        headers=bearer(tokens),
    )

    auth_client.put(
        "/accounts/me/profile",
        json={"eligibility_facts": {"age_band": "AGE_30_34"}},
        headers=bearer(tokens),
    )

    body = auth_client.get("/accounts/me/profile", headers=bearer(tokens)).json()
    assert body["eligibility_facts"]["residence_regions"] == []


def test_the_profile_identifier_survives_a_save(auth_client):
    """식별자가 저장마다 바뀌면 그것을 가리키는 쪽이 끊긴다."""
    tokens = log_in(auth_client)
    first = auth_client.put("/accounts/me/profile", json={}, headers=bearer(tokens)).json()[
        "profile_id"
    ]

    second = auth_client.put(
        "/accounts/me/profile",
        json={"eligibility_facts": {"age_band": "AGE_30_34"}},
        headers=bearer(tokens),
    ).json()["profile_id"]

    assert first == second


def test_deleting_a_profile_keeps_the_account(auth_client, accounts):
    tokens = log_in(auth_client)
    auth_client.put("/accounts/me/profile", json={}, headers=bearer(tokens))

    first = auth_client.delete("/accounts/me/profile", headers=bearer(tokens)).json()
    second = auth_client.delete("/accounts/me/profile", headers=bearer(tokens)).json()

    assert first["deleted"] is True
    assert second["deleted"] is False
    assert len(accounts.accounts) == 1


def test_a_profile_belongs_to_the_token_holder_only(auth_client, accounts):
    """경로에 계정 식별자가 없으므로 남의 프로필을 가리킬 방법이 없다."""
    first = log_in(auth_client, "first@example.com")
    auth_client.put(
        "/accounts/me/profile",
        json={"eligibility_facts": {"age_band": "AGE_25_29"}},
        headers=bearer(first),
    )

    second = log_in(auth_client, "second@example.com")
    body = auth_client.get("/accounts/me/profile", headers=bearer(second)).json()

    assert body["eligibility_facts"]["age_band"] is None
    assert len(accounts.profiles) == 1


@pytest.mark.parametrize(
    "payload",
    [
        {"resident_number": "000000-0000000"},
        {"eligibility_facts": {"resident_number": "000000-0000000"}},
        {"eligibility_facts": {"bank_account": "1234"}},
        {"preferences": {"document_url": "http://x"}},
        {"eligibility_facts": {"birth_date": "1998-01-01"}},
    ],
    ids=["top-level", "nested", "nested-bank", "in-preferences", "birth-date"],
)
def test_a_forbidden_profile_field_is_400(auth_client, payload):
    """받지 않기로 한 값은 **이름을 고쳐도** 받지 않으므로 "알 수 없는 필드"(422)와 다른 말로
    거절해야 한다."""
    tokens = log_in(auth_client)

    response = auth_client.put("/accounts/me/profile", json=payload, headers=bearer(tokens))

    assert response.status_code == 400, response.text
    assert response.json()["code"] == "VALIDATION_FAILED"


def test_an_unknown_but_allowed_name_is_422(auth_client):
    """금지 목록과 무관한 오타는 다른 실패다 — 둘을 같은 응답으로 묶으면 보낸 쪽이 구분하지
    못한다."""
    tokens = log_in(auth_client)

    response = auth_client.put(
        "/accounts/me/profile",
        json={"eligibility_facts": {"age_bnad": "AGE_25_29"}},
        headers=bearer(tokens),
    )

    assert response.status_code == 422


def test_a_value_outside_the_allowed_set_is_422(auth_client):
    tokens = log_in(auth_client)

    response = auth_client.put(
        "/accounts/me/profile",
        json={"eligibility_facts": {"age_band": "AGE_99"}},
        headers=bearer(tokens),
    )

    assert response.status_code == 422


def test_a_long_region_value_is_422(auth_client):
    """지역은 코드만 받는다 — 긴 문자열은 코드가 아니라 상세 주소를 넣으려는 것이다."""
    tokens = log_in(auth_client)

    response = auth_client.put(
        "/accounts/me/profile",
        json={"eligibility_facts": {"residence_regions": ["서울특별시 강남구 테헤란로 1길 2"]}},
        headers=bearer(tokens),
    )

    assert response.status_code == 422


# ---------------------------------------------------------------------------
# 갱신과 로그아웃
# ---------------------------------------------------------------------------
def test_refresh_issues_a_usable_token(auth_client):
    tokens = log_in(auth_client)

    refreshed = auth_client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert refreshed.status_code == 200, refreshed.text

    assert auth_client.get("/accounts/me", headers=bearer(refreshed.json())).status_code == 200


def test_refresh_keeps_the_same_session(auth_client, fake_db):
    """갱신마다 세션을 새로 만들면 사용자가 보는 기기 목록이 갱신마다 바뀐다."""
    tokens = log_in(auth_client)

    auth_client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})

    assert fake_db["auth_sessions"].count_documents({}) == 1


def test_logging_out_blocks_the_access_token_immediately(auth_client):
    """세션을 매 요청 확인하는 이유가 이것이다 — 토큰 만료를 기다리지 않는다."""
    tokens = log_in(auth_client)
    assert auth_client.get("/accounts/me", headers=bearer(tokens)).status_code == 200

    assert auth_client.post("/auth/logout", headers=bearer(tokens)).status_code == 200

    assert auth_client.get("/accounts/me", headers=bearer(tokens)).status_code == 401


def test_a_refresh_after_logout_is_401(auth_client):
    """서명은 그대로 맞다 — 거부하는 근거는 세션이다."""
    tokens = log_in(auth_client)
    auth_client.post("/auth/logout", headers=bearer(tokens))

    response = auth_client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})

    assert response.status_code == 401


def test_logging_out_leaves_other_devices_alone(auth_client):
    first = log_in(auth_client)
    second = log_in(auth_client)
    # 두 번 로그인한 클라이언트는 **두 번째 세션의 쿠키**를 들고 있다. 비우지 않으면 첫
    # 세션으로 로그아웃하라는 요청이 쿠키(두 번째 세션)로 해석되어 그쪽이 끊긴다.
    only_header(auth_client)

    auth_client.post("/auth/logout", headers=bearer(first))

    assert auth_client.get("/accounts/me", headers=bearer(second)).status_code == 200


def test_logging_out_everywhere_blocks_every_device(auth_client):
    first = log_in(auth_client)
    second = log_in(auth_client)

    body = auth_client.post("/auth/logout-all", headers=bearer(first)).json()

    assert body["revoked_sessions"] == 2
    assert auth_client.get("/accounts/me", headers=bearer(second)).status_code == 401


def test_logging_out_without_a_token_is_401(auth_client):
    assert auth_client.post("/auth/logout").status_code == 401


# ---------------------------------------------------------------------------
# 토큰 종류
# ---------------------------------------------------------------------------
def test_an_access_token_cannot_be_used_to_refresh(auth_client):
    """통하면 Access를 짧게 둔 이유가 사라진다 — 탈취한 15분짜리로 14일짜리 한 쌍을 받아 간다."""
    tokens = log_in(auth_client)
    # 비우지 않으면 쿠키의 **올바른** Refresh 토큰이 쓰여 갱신이 성공한다 — 확인하려는 것은
    # "Access 토큰으로 갱신하면 거절되는가"다.
    only_header(auth_client)

    response = auth_client.post("/auth/refresh", json={"refresh_token": tokens["access_token"]})

    assert response.status_code == 401


def test_a_refresh_token_cannot_be_used_as_a_bearer(auth_client):
    """통하면 그 긴 수명 동안 모든 보호 경로가 열린다."""
    tokens = log_in(auth_client)
    only_header(auth_client)

    response = auth_client.get(
        "/accounts/me", headers={"Authorization": f"Bearer {tokens['refresh_token']}"}
    )

    assert response.status_code == 401


# ---------------------------------------------------------------------------
# 저장되지 않은 프로필
# ---------------------------------------------------------------------------
def test_an_unsaved_profile_has_no_identifier(auth_client):
    """읽을 때마다 새 식별자를 만들면 어느 행도 가리키지 않는 값이 조회마다 달라진다."""
    tokens = log_in(auth_client)

    first = auth_client.get("/accounts/me/profile", headers=bearer(tokens)).json()
    second = auth_client.get("/accounts/me/profile", headers=bearer(tokens)).json()

    assert first["profile_id"] == ""
    assert first["profile_id"] == second["profile_id"]


def test_saving_gives_the_profile_an_identifier(auth_client):
    tokens = log_in(auth_client)

    saved = auth_client.put("/accounts/me/profile", json={}, headers=bearer(tokens)).json()

    assert saved["profile_id"] != ""


def test_member_home_is_private_and_reflects_profile_changes(auth_client):
    path = "/accounts/me/home"
    assert auth_client.get(path).status_code == 401
    headers = bearer(log_in(auth_client))
    result = auth_client.get(path, headers=headers)
    assert result.status_code == 200
    assert "no-store" in result.headers["cache-control"]
    assert result.json()["account"] == auth_client.get("/accounts/me", headers=headers).json()
    auth_client.put(
        "/accounts/me/profile",
        headers=headers,
        json={"preferences": {"interest_categories": ["개발"]}},
    ).raise_for_status()
    updated = auth_client.get(path, headers=headers).json()
    assert updated["profile"]["preferences"]["interest_categories"] == ["개발"]
    auth_client.delete("/accounts/me/profile", headers=headers).raise_for_status()
    assert not auth_client.get(path, headers=headers).json()["profile"]["preferences"][
        "interest_categories"
    ]
