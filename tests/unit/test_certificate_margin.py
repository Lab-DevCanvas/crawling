"""
인증서 만료 감시의 판정을 고정한다.

왜 필요한가: 만료는 **조용히** 다가오고, 지난 순간 브라우저가 사이트를 통째로 거절한다. 자동
갱신이 걸려 있어도 그것이 멈춘 것을 알아챌 수단이 이 감시뿐이다.

그리고 이 판정은 시간에 따라 답이 달라진다 — 현재 시각을 안에서 읽는 구조라면 **실제로 만료가
가까워질 때까지 한 번도 확인되지 않는다.** 그래서 지금 시각을 받는 모양으로 두고, 그 경계를
여기서 고정한다.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from scripts.verify_deployment import (
    CERTIFICATE_MIN_DAYS,
    VerificationFailure,
    certificate_expiry,
    certificate_host,
    refuse_expiring_certificate,
)

NOW = datetime(2026, 10, 30, 12, 0, tzinfo=UTC)


def test_expiry_is_read_as_utc():
    """시간대를 붙이지 않으면 남은 기간이 이 기계의 지역 시간과 섞여 시차만큼 틀린다."""
    expires_at = certificate_expiry("Jan 28 23:59:59 2027 GMT")

    assert expires_at == datetime(2027, 1, 28, 23, 59, 59, tzinfo=UTC)
    assert expires_at.tzinfo is UTC


def test_a_comfortable_margin_passes():
    """막기만 하고 통과시키지 않으면 정상 상태에서도 매일 실패가 온다."""
    refuse_expiring_certificate("api.example.com", NOW + timedelta(days=90), NOW)


def test_a_thin_margin_is_a_failure():
    """갱신이 멈춘 것을 알아챌 여유를 남긴다 — 만료 뒤에 알면 이미 사이트가 거절된다."""
    with pytest.raises(VerificationFailure) as caught:
        refuse_expiring_certificate(
            "api.example.com", NOW + timedelta(days=CERTIFICATE_MIN_DAYS - 1), NOW
        )

    message = str(caught.value)
    assert "api.example.com" in message
    # 사람이 다음에 무엇을 볼지 적혀 있어야 한다 — 숫자만 있으면 어디를 봐야 할지 모른다.
    assert "api-cert-renew.timer" in message


def test_an_expired_certificate_is_a_failure():
    """이미 지난 것을 통과시키면 이 감시가 존재할 이유가 없다."""
    with pytest.raises(VerificationFailure):
        refuse_expiring_certificate("api.example.com", NOW - timedelta(days=1), NOW)


def test_a_plaintext_address_has_no_certificate_to_look_at():
    """평문으로 서비스되는 환경에서 실패시키면 그 환경의 검증이 통째로 빨간불이 된다."""
    assert certificate_host("http://203.0.113.10:8000") is None


@pytest.mark.parametrize(
    ("base_url", "expected"),
    [
        ("https://api.example.com", "api.example.com"),
        ("https://api.example.com/", "api.example.com"),
        ("https://api.example.com:8443/health", "api.example.com:8443"),
    ],
)
def test_the_host_is_taken_without_the_path(base_url, expected):
    """경로가 섞여 들어가면 연결 대상이 되지 않는다."""
    assert certificate_host(base_url) == expected
