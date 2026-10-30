"""
상시 검증의 개별 점검이 **무엇을 실패로 보는지** 고정한다.

왜 필요한가: 이 점검들이 "배포된 서버가 살아 있고 데이터가 쌓이는가"의 유일한 감시다. 판정이
느슨해지면 통과가 아무것도 보장하지 않게 되고, 그 상태는 **아무 증상 없이** 지나간다 — 매일
초록불인데 수집은 멈춰 있는 식이다.

네트워크와 저장소를 타지 않는다. 바깥 경계만 대역으로 바꾸고 판정은 실물을 돌린다.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import mongomock
import pytest

from scripts import verify_deployment


class _Response:
    def __init__(self, status_code: int, text: str = "") -> None:
        self.status_code = status_code
        self.text = text


def test_health_passes_on_200(monkeypatch, capsys):
    monkeypatch.setattr(verify_deployment.httpx, "get", lambda *a, **k: _Response(200, "ok"))

    verify_deployment.check_health()

    assert "[OK] /health" in capsys.readouterr().out


def test_health_failure_names_the_status_and_body(monkeypatch):
    """상태 코드만 있으면 무엇이 잘못됐는지 알 수 없다 — 몸통의 앞부분이 원인을 가리킨다."""
    monkeypatch.setattr(
        verify_deployment.httpx, "get", lambda *a, **k: _Response(502, "bad gateway")
    )

    with pytest.raises(verify_deployment.VerificationFailure) as caught:
        verify_deployment.check_health()

    assert "502" in str(caught.value)
    assert "bad gateway" in str(caught.value)


def test_certificate_is_skipped_for_a_plaintext_address(monkeypatch, capsys):
    """평문 환경에서 실패시키면 그 환경의 검증이 통째로 빨간불이 된다."""
    monkeypatch.setattr(verify_deployment, "API_BASE_URL", "http://203.0.113.10:8000")

    verify_deployment.check_certificate()

    assert "건너뜀" in capsys.readouterr().out


def _database():
    return mongomock.MongoClient()["verify_test"]


def test_freshness_passes_when_something_was_updated(capsys):
    db = _database()
    db["common_activities"].insert_one({"last_seen_at": datetime.now(UTC)})

    verify_deployment.check_data_freshness(db)

    assert "[OK] common_activities" in capsys.readouterr().out


def test_freshness_failure_says_the_window_and_the_total():
    """총 문서 수를 함께 적는 이유: "0건"만 보면 저장소가 빈 것인지 멈춘 것인지 가릴 수 없다."""
    db = _database()
    stale = datetime.now(UTC) - timedelta(hours=verify_deployment.FRESHNESS_WINDOW_HOURS + 5)
    db["common_activities"].insert_many([{"last_seen_at": stale}, {"last_seen_at": stale}])

    with pytest.raises(verify_deployment.VerificationFailure) as caught:
        verify_deployment.check_data_freshness(db)

    message = str(caught.value)
    assert str(verify_deployment.FRESHNESS_WINDOW_HOURS) in message
    assert "2" in message
