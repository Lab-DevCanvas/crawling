"""
인가 기능 스위치의 동작과, **모든 엔드포인트가 분류돼 있는지**를 고정한다.

이 파일이 지키는 것은 둘이다.

1. 스위치가 꺼져 있으면 기존 엔드포인트가 지금처럼 열려 있고, 켜면 운영자만 쓸 수 있다.
2. 새 엔드포인트가 생기면 **분류하지 않는 한 테스트가 실패한다.** 분류를 빠뜨린 엔드포인트는
   스위치를 켜도 보호되지 않고, 그 사실은 누가 그 경로를 호출해 보기 전까지 드러나지 않는다.

분류를 코드 내부(라우터 객체의 의존성 목록)에서 읽지 않고 **공개 OpenAPI 표면**과 실제 응답으로
확인한다 — 내부 구조는 프레임워크 판에 따라 바뀌고, 그러면 이 테스트가 보호 여부와 무관한
이유로 깨진다.
"""

from __future__ import annotations

import pytest

from src.api.main import app
from src.api.schemas.auth import ProviderPath
from src.core.types.account.enums import IdentityProvider, Role
from src.shared.config import get_settings
from tests.unit.conftest import OPERATOR_EMAIL, bearer, log_in

# ---------------------------------------------------------------------------
# 엔드포인트 분류 — 새 엔드포인트를 더하면 둘 중 하나에 적어야 한다.
# ---------------------------------------------------------------------------
#: 운영자만 쓸 수 있어야 하는 경로(스위치가 켜졌을 때).
OPERATOR_ONLY: frozenset[tuple[str, str]] = frozenset(
    {
        ("PUT", "/activities"),
        ("GET", "/activities/review-queue"),
        ("DELETE", "/activities/{activity_id}"),
        ("PATCH", "/activities/{activity_id}/publish-status"),
        ("POST", "/activities/{activity_id}/unmerge"),
        ("DELETE", "/raw/{source}/{native_id}"),
        ("POST", "/raw/{source}/{native_id}/restore/{version}"),
        ("POST", "/crawl-jobs"),
        ("GET", "/crawl-jobs/failures"),
        ("GET", "/crawl-jobs/{job_id}"),
        ("GET", "/accounts/fit-stats"),
        ("GET", "/dashboard/sources"),
        ("GET", "/metrics/summary"),
        ("GET", "/source-configs"),
        ("GET", "/source-configs/{source_id}"),
        ("PUT", "/source-configs/{source_id}"),
        ("PUT", "/source-configs/{source_id}/policy-status"),
        ("POST", "/source-configs/{source_id}/activate"),
        ("POST", "/source-configs/{source_id}/deactivate"),
    }
)

#: 로그인한 사람 누구나 쓰는 경로 — 스위치와 **무관하게 항상** 인증을 요구한다.
#: 대상이 토큰이 말하는 계정 하나이므로 역할을 볼 필요가 없다.
CALLER_ONLY: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", "/auth/logout"),
        ("POST", "/auth/logout-all"),
        ("GET", "/accounts/me"),
        ("PATCH", "/accounts/me"),
        ("DELETE", "/accounts/me"),
        ("GET", "/accounts/me/profile"),
        ("GET", "/accounts/me/home"),
        ("GET", "/accounts/me/fit-history"),
        ("POST", "/accounts/me/fit-history"),
        ("POST", "/accounts/me/fit-counts"),
        ("GET", "/accounts/me/workspace"),
        ("PUT", "/accounts/me/workspace"),
        ("PUT", "/accounts/me/profile"),
        ("DELETE", "/accounts/me/profile"),
    }
)

#: 인증 없이 누구나 쓰는 경로. 사용자가 보는 공개 조회와, 토큰을 받기 전에 불러야 하는 경로다.
PUBLIC: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/health"),
        # 카드 그림은 **인증 없이** 내놓는다 — Meta가 우리 토큰을 들고 오지 않으므로 인증을
        # 걸면 그림을 가져가지 못하고 게시가 거절된다. 이미 올라간 게시물의 그림은 Instagram
        # 에서도 공개라, 같은 그림이 이쪽에서도 공개인 것은 새로 생기는 노출이 아니다.
        ("GET", "/marketing/cards/{name}"),
        ("GET", "/categories"),
        ("GET", "/activities/home"),
        ("GET", "/activities/calendar"),
        ("GET", "/activities/browse"),
        ("GET", "/activities"),
        ("GET", "/activities/search"),
        ("GET", "/activities/{activity_id}"),
        ("GET", "/raw/{source}"),
        ("GET", "/raw/{source}/{native_id}"),
        ("GET", "/raw/{source}/{native_id}/versions"),
        ("POST", "/ai/search"),
        ("POST", "/ai/interest-similarities"),
        ("POST", "/auth/{provider}/login"),
        ("POST", "/auth/refresh"),
        # 브라우저를 상대하는 로그인의 두 경로. **로그인하기 전에 불리므로** 공개여야 한다 —
        # 보호하면 로그인하려는 사람이 로그인을 요구받는다.
        #
        # 공개지만 아무 일도 공짜로 해 주지는 않는다: `start`는 설정이 비면 503으로 거절하고,
        # `callback`은 제공자가 서명한 코드를 교환해 검증을 통과해야 한다.
        ("GET", "/auth/{provider}/start"),
        ("GET", "/auth/{provider}/callback"),
    }
)


def _declared_operations() -> set[tuple[str, str]]:
    spec = app.openapi()
    return {
        (method.upper(), path)
        for path, methods in spec["paths"].items()
        for method in methods
        if method.upper() in {"GET", "POST", "PUT", "PATCH", "DELETE"}
    }


def test_every_endpoint_is_classified():
    """분류되지 않은 엔드포인트는 스위치를 켜도 보호되지 않는다 — 그것을 여기서 막는다."""
    classified = OPERATOR_ONLY | CALLER_ONLY | PUBLIC
    declared = _declared_operations()

    assert declared - classified == set(), "분류하지 않은 엔드포인트가 있다"
    assert classified - declared == set(), "없는 엔드포인트가 분류 목록에 남아 있다"


def test_the_classifications_do_not_overlap():
    """한 경로가 두 분류에 들면 어느 규칙이 적용되는지 이 목록만 보고는 알 수 없다."""
    assert not OPERATOR_ONLY & CALLER_ONLY
    assert not OPERATOR_ONLY & PUBLIC
    assert not CALLER_ONLY & PUBLIC


def test_the_provider_path_names_match_the_stored_vocabulary():
    """경로 이름과 저장되는 어휘는 값이 다르고 **멤버 이름으로** 맞물린다 — 한쪽만 늘면 그
    제공자는 경로가 없거나 변환되지 않는다."""
    assert {member.name for member in ProviderPath} == {member.name for member in IdentityProvider}
    for member in ProviderPath:
        assert member.to_domain().name == member.name


# ---------------------------------------------------------------------------
# 스위치가 꺼져 있을 때 — 지금의 의도된 상태
# ---------------------------------------------------------------------------
def test_the_switch_is_off_by_default():
    """기본값이 꺼짐인 것이 결정이다 — 켜지면 팀원의 기존 호출이 함께 깨진다.

    **선언된 기본값을 직접 본다.** `get_settings()`로 보면 저장소 루트 `.env`에 그 키가 꺼짐으로
    적혀 있는 기계에서는 기본값을 켬으로 바꿔도 테스트가 통과한다 — 값이 아니라 선언을 지켜야
    하는 자리다(실제로 결함 주입에서 그 구멍이 드러났다).
    """
    from src.shared.config.settings import Settings

    assert Settings.model_fields["auth_enforcement_enabled"].default is False


@pytest.mark.parametrize(
    "method,path",
    [("GET", "/source-configs"), ("GET", "/dashboard/sources"), ("GET", "/metrics/summary")],
)
def test_operator_endpoints_are_open_while_the_switch_is_off(client, method, path, monkeypatch):
    """끈 상태에서는 **정상 응답**이어야 한다.

    401·403만 보지 않는 이유: 그 단언은 **503도 통과한다.** 실제로 서명 비밀값이 비어 있는
    환경에서 인가 의존성이 하위 provider 때문에 503을 던지고 있었고, 이 테스트는 초록불이었다 —
    스위치를 끈 목적이 깨질 기존 호출을 지키는 것이므로 그 상태는 스위치가 뜻을 잃은 것이다.

    비밀값을 **비운 채로** 돈다. 로컬 `.env`의 값을 쓰면 그 값이 있는 기계에서만 통과한다.
    """
    monkeypatch.setenv("JWT_SECRET", "")
    monkeypatch.setenv("DATABASE_URL", "")

    response = client.request(method, path)

    assert response.status_code == 200, response.text


def test_the_switch_being_off_does_not_open_the_account_endpoints(client, monkeypatch):
    """스위치는 **기존 엔드포인트의 보호**만 끈다. 이쪽까지 열리면 프로필이 익명으로 저장된다.

    비밀값이 있는 상태로 본다 — 없으면 이 경로는 (의도대로) 503이고, 그러면 이 테스트가 보려는
    "인증을 요구한다"가 아니라 "설정이 없다"를 보게 된다.

    환경변수를 넣은 **뒤에 캐시를 비운다.** `client` fixture가 앱을 띄우는 동안 이미 설정을 한 번
    읽어 캐시에 담기므로, 비우지 않으면 그때의 값(비어 있는 비밀값)이 그대로 쓰여 503이 난다 —
    `.env`가 없는 CI에서만 드러나는 순서 의존이었다.
    """
    monkeypatch.setenv("JWT_SECRET", "test-secret-for-switch-test")
    get_settings.cache_clear()

    assert client.get("/accounts/me").status_code == 401
    assert client.get("/accounts/me/profile").status_code == 401
    assert client.put("/accounts/me/profile", json={}).status_code == 401


# ---------------------------------------------------------------------------
# 스위치를 켰을 때
# ---------------------------------------------------------------------------
@pytest.fixture
def enforced(auth_client, monkeypatch):
    """`test_auth_api.py`의 조립을 그대로 쓰고 스위치만 켠다."""
    from src.shared.config import get_settings

    monkeypatch.setenv("AUTH_ENFORCEMENT_ENABLED", "true")
    get_settings.cache_clear()
    assert get_settings().auth_enforcement_enabled is True
    return auth_client


@pytest.mark.parametrize(
    "method,path",
    sorted(OPERATOR_ONLY),
    ids=lambda value: value if isinstance(value, str) else str(value),
)
def test_every_operator_endpoint_refuses_an_anonymous_request_when_enforced(enforced, method, path):
    """목록에 적어 둔 경로가 실제로 막히는지 전부 확인한다 — 하나씩 고르면 빠뜨린 것이
    드러나지 않는다."""
    response = enforced.request(method, path.replace("{", "x").replace("}", ""))

    assert response.status_code == 401, response.text


@pytest.mark.parametrize("method,path", sorted(CALLER_ONLY))
def test_every_authenticated_endpoint_refuses_an_anonymous_request(auth_client, method, path):
    response = auth_client.request(method, path)

    assert response.status_code == 401, response.text


@pytest.mark.parametrize("method,path", sorted(PUBLIC - {("POST", "/ai/search")}))
def test_public_endpoints_stay_open_when_enforced(enforced, method, path):
    """켜도 공개 조회는 열려 있어야 한다 — 닫히면 FE가 로그인 전에 아무것도 못 보여준다.

    `POST /ai/search`는 제외한다. 그 경로는 기능이 꺼져 있어 503으로 거부되는데, 그것은 인가와
    무관한 이유다(`docs/secrets-and-config.md`).
    """
    response = enforced.request(method, path.replace("{", "x").replace("}", ""))

    assert response.status_code not in (401, 403), response.text


def test_a_user_role_is_refused_with_403(enforced):
    """401이 아닌 이유: 다시 로그인해도 결과가 같다. 401로 주면 클라이언트가 갱신을 되풀이한다."""
    headers = bearer(log_in(enforced, "user@example.com"))

    response = enforced.get("/source-configs", headers=headers)

    assert response.status_code == 403
    assert response.json()["code"] == "FORBIDDEN"


def test_an_operator_role_passes(enforced):
    headers = bearer(log_in(enforced, OPERATOR_EMAIL))

    response = enforced.get("/source-configs", headers=headers)

    assert response.status_code == 200, response.text


def test_revoking_the_operator_role_takes_effect_on_the_next_request(enforced, accounts):
    """역할을 토큰에 싣지 않은 이유가 이것이다 — 실으면 만료까지 운영자로 남는다."""
    headers = bearer(log_in(enforced, OPERATOR_EMAIL))
    assert enforced.get("/source-configs", headers=headers).status_code == 200

    for account in accounts.accounts.values():
        account.role = Role.USER

    assert enforced.get("/source-configs", headers=headers).status_code == 403


def test_a_logged_out_operator_is_401_not_403(enforced):
    """세션이 끊긴 것은 "다시 로그인하면 된다"다 — 403으로 주면 클라이언트가 포기한다."""
    headers = bearer(log_in(enforced, OPERATOR_EMAIL))
    enforced.post("/auth/logout", headers=headers)

    assert enforced.get("/source-configs", headers=headers).status_code == 401


def test_enforcement_without_an_account_store_refuses_instead_of_passing(enforced, monkeypatch):
    """보호를 켰는데 역할을 확인할 수 없으면 **통과시키지 않는다.**

    통과시키면 "보호를 켰다고 생각하는 동안 아무 보호도 없는" 상태가 되고, 그것은 스위치를 켠
    사람이 가장 알아채기 어려운 실패다. 그래서 503으로 거부해 바로 드러나게 한다.
    """
    from src.api import deps

    headers = bearer(log_in(enforced, OPERATOR_EMAIL))
    # 관계형 저장소 설정이 없는 환경을 재현한다 — provider가 `None`을 돌려주는 바로 그 상태다.
    enforced.app.dependency_overrides[deps.get_account_repository] = lambda: None

    response = enforced.get("/source-configs", headers=headers)

    assert response.status_code == 503, response.text
    assert "DATABASE_URL" in response.json()["detail"]


def test_fit_stats_always_requires_operator(auth_client):
    path = "/accounts/fit-stats"
    assert auth_client.get(path).status_code == 401
    user = bearer(log_in(auth_client, "user@example.com"))
    assert auth_client.get(path, headers=user).status_code == 403
    data = {"viewed": 12, "clicked": 5, "saved": 2}
    assert auth_client.post("/accounts/me/fit-counts", headers=user, json=data).status_code == 204
    operator = bearer(log_in(auth_client, OPERATOR_EMAIL))
    days = auth_client.get(path, headers=operator).json()["days"]
    assert len(days) == 30 and days[0]["viewed"] == 0
    assert days[-1] == {"day": days[-1]["day"], "variants": {}, "bands": {}, **data}
    for band in ("0", "80", "80", "90"):
        assert (
            auth_client.post(
                "/accounts/me/fit-counts",
                headers=user,
                json={**data, "band": band, "variant": "A" if band == "80" else "B"},
            ).status_code
            == 204
        )
    for invalid in ("100", "80.x", "81", 80):
        assert (
            auth_client.post(
                "/accounts/me/fit-counts", headers=user, json={**data, "band": invalid}
            ).status_code
            == 422
        )
    today = auth_client.get(path, headers=operator).json()["days"][-1]
    assert today["variants"]["A"]["viewed"] == today["variants"]["B"]["viewed"] == 24
    assert today["viewed"] == 60
    assert today["bands"] == {
        "0": data,
        "80": {"viewed": 24, "clicked": 10, "saved": 4},
        "90": data,
    }
