"""
값이 **있는데 쓸 수 없는** 경우를 준비됨으로 세지 않는지 고정한다.

왜 필요한가: 자리표시자를 넣어 두면 비어 있지 않으므로 준비 상태 보고가 "켜짐"이라고 말하는데,
제공자는 그 식별자를 모르므로 로그인이 전부 거절된다. 그리고 그 거절이 503이 아니라 401로 오기
때문에 **값이 문제라는 신호가 어디에도 없다.** 실제로 운영 환경이 그 상태로 돌고 있었다.

여기서 고정하는 것은 "짐작으로 내용을 판정하지 않는다"는 경계이기도 하다 — 보는 것은 그 값이
쓰일 자리가 문법적으로 요구하는 것뿐이다.
"""

from __future__ import annotations

import pytest

from src.shared.config.readiness import (
    SHAPE_CHECKS,
    SHAPE_REASONS,
    FeatureState,
    describe,
    shape_reason,
)
from src.shared.config.settings import Settings

#: 로그인 둘이 모양까지 통과하는 설정. 개별 시험이 여기서 한 값만 바꿔 본다.
USABLE: dict[str, object] = {
    "jwt_secret": "x" * 64,
    "database_url": "postgresql://user@host/db",
    "google_oauth_client_id": "123-abc.apps.googleusercontent.com",
    "google_oauth_client_secret": "a-real-looking-secret",
    "google_oauth_redirect_uri": "https://api.example.com/auth/google/callback",
    "oauth_success_redirect": "https://front.example.com/signed-in",
    "cors_allow_origins": ["https://front.example.com"],
}


def _state(name: str, **overrides: object) -> FeatureState:
    statuses = describe(Settings(**{**USABLE, **overrides}))  # type: ignore[arg-type]
    return next(status.state for status in statuses if status.feature.name == name)


def _unusable(name: str, **overrides: object) -> tuple[str, ...]:
    statuses = describe(Settings(**{**USABLE, **overrides}))  # type: ignore[arg-type]
    return next(status.unusable for status in statuses if status.feature.name == name)


def test_usable_values_are_ready():
    """막기만 하고 통과시키지 않으면 어떤 값을 넣어도 꺼진 것으로 보고된다."""
    assert _state("Google 로그인") is FeatureState.READY
    assert _state("브라우저 로그인") is FeatureState.READY


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("google_oauth_client_id", "test"),
        ("google_oauth_redirect_uri", "test"),
        ("oauth_success_redirect", "test"),
    ],
)
def test_a_placeholder_is_not_a_configured_value(field_name, value):
    """비어 있지 않다는 것만으로는 그 자리에서 동작하지 않는다."""
    feature = "Google 로그인" if field_name == "google_oauth_client_id" else "브라우저 로그인"

    assert _state(feature, **{field_name: value}) is FeatureState.MISSING_VALUES
    assert _unusable(feature, **{field_name: value}) == (field_name,)


def test_plain_http_callback_is_refused():
    """제공자가 평문 콜백 주소를 받지 않는다 — 넣어도 등록 자체가 되지 않는다."""
    assert (
        _state("브라우저 로그인", google_oauth_redirect_uri="http://api.example.com/cb")
        is FeatureState.MISSING_VALUES
    )


def test_a_wildcard_origin_list_is_usable():
    """`*`는 뜻이 있는 값이고 지금의 기본값이다 — 그것까지 막으면 기본 상태가 빨간불이 된다."""
    assert _unusable("브라우저 로그인", cors_allow_origins=["*"]) == ()


def test_an_origin_list_that_is_not_a_list_is_refused():
    """출처 목록 자리에 문자열 하나를 넣으면 교차 출처 판정이 성립하지 않는다."""
    assert _unusable("브라우저 로그인", cors_allow_origins=["not-an-origin"]) == (
        "cors_allow_origins",
    )


def test_every_declared_shape_has_a_check_and_a_reason():
    """모양 이름을 선언했는데 판정 함수나 설명이 없으면 보고가 그 자리에서 터진다."""
    assert set(SHAPE_CHECKS) == set(SHAPE_REASONS)


def test_each_shaped_field_can_explain_itself():
    """설명이 비면 사람이 무엇을 고쳐야 하는지 알 수 없다 — 그러면 검사가 쓸모가 없다."""
    for field_name in ("google_oauth_client_id", "cors_allow_origins"):
        assert shape_reason(field_name)

    assert shape_reason("mongodb_uri") == ""
