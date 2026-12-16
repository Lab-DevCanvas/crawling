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


# ── 실패하는 것이 증명되지 않았던 점검들 ─────────────────────────────────
#
# 2026-12-12 감사: 점검 열두 개 중 여섯 개는 **실패하는 모습이 한 번도 확인된 적이 없었다.**
# 통과만 고정된 판정은 통과가 무엇을 뜻하는지 말해 주지 않는다 — 조건을 잘못 써서 늘 초록불인
# 점검도 똑같이 통과만 한다. 아래가 그 여섯 개의 실패 경로를 고정한다.


def test_an_expiring_certificate_is_refused():
    """갱신이 멈춘 것을 잡는 유일한 자리다 — 기준보다 짧으면 반드시 실패여야 한다."""
    now = datetime.now(UTC)
    nearly_expired = now + timedelta(days=verify_deployment.CERTIFICATE_MIN_DAYS - 1)

    with pytest.raises(verify_deployment.VerificationFailure, match="인증서"):
        verify_deployment.refuse_expiring_certificate("api.example.test", nearly_expired, now)


def test_a_certificate_with_room_to_spare_passes(capsys):
    now = datetime.now(UTC)
    plenty = now + timedelta(days=verify_deployment.CERTIFICATE_MIN_DAYS + 10)

    verify_deployment.refuse_expiring_certificate("api.example.test", plenty, now)

    assert "[OK]" in capsys.readouterr().out


def test_ledger_duplicates_are_reported():
    """upsert나 유니크 인덱스가 깨지면 같은 공고가 두 문서가 된다."""
    db = _database()
    for _ in range(2):
        db["common_activities"].insert_one({"source": "allcon", "source_native_id": "1"})

    with pytest.raises(verify_deployment.VerificationFailure, match="중복"):
        verify_deployment.check_storage_duplicates(db)


def test_raw_collection_duplicates_are_reported():
    """최신본 컬렉션은 `source_native_id`가 유일해야 한다."""
    db = _database()
    db["common_activities"].insert_one({"source": "allcon", "source_native_id": "1"})
    for _ in range(2):
        db["raw_allcon"].insert_one({"source_native_id": "1"})

    with pytest.raises(verify_deployment.VerificationFailure, match="raw_allcon"):
        verify_deployment.check_storage_duplicates(db)


def test_a_repeated_version_in_the_history_is_reported():
    """같은 항목의 같은 버전이 두 번 보존되면 롤백이 어느 쪽을 복원할지 결정할 수 없다."""
    db = _database()
    db["common_activities"].insert_one({"source": "allcon", "source_native_id": "1"})
    for _ in range(2):
        db["raw_allcon_versions"].insert_one({"source_native_id": "1", "version": 3})

    with pytest.raises(verify_deployment.VerificationFailure, match="version"):
        verify_deployment.check_storage_duplicates(db)


def test_history_collections_may_hold_the_same_item_many_times(capsys):
    """이력에 같은 항목이 여러 버전으로 쌓이는 것은 **정상**이다 — 그것이 이력의 존재 이유다."""
    db = _database()
    db["common_activities"].insert_one({"source": "allcon", "source_native_id": "1"})
    for version in (1, 2, 3):
        db["raw_allcon_versions"].insert_one({"source_native_id": "1", "version": version})

    verify_deployment.check_storage_duplicates(db)

    assert "[OK]" in capsys.readouterr().out


def test_a_silent_audit_trail_is_reported():
    """기록을 남기는 쪽은 모든 실패를 일부러 삼킨다 — 그래서 끊긴 것을 밖에서 봐야 한다."""
    db = _database()
    long_ago = datetime.now(UTC) - timedelta(hours=verify_deployment.AUDIT_SILENCE_HOURS + 1)
    db["audit_events"].insert_one({"at": long_ago})

    with pytest.raises(verify_deployment.VerificationFailure, match="감사 기록"):
        verify_deployment.check_audit_trail(db)


def test_an_audit_collection_that_never_existed_is_only_a_warning(capsys):
    """이 점검은 그 기능이 배포되기 전에도 돈다 — 없는 것을 고장으로 알리면 안 된다."""
    verify_deployment.check_audit_trail(_database())

    assert "경고" in capsys.readouterr().out


def test_a_broken_round_fails_the_source_check(monkeypatch):
    """회차가 망가진 소스는 반드시 실패여야 한다 — 이 점검의 raise 경로다."""
    monkeypatch.setattr(verify_deployment, "SOURCE_REGISTRY", {"allcon": object()})
    monkeypatch.setattr(verify_deployment, "fetch_recent_rounds", lambda *a, **k: [])
    monkeypatch.setattr(
        verify_deployment,
        "latest_seen_by_source",
        lambda db: {"allcon": datetime.now(UTC)},
    )

    with pytest.raises(verify_deployment.VerificationFailure, match="수집이 망가진"):
        verify_deployment.check_source_freshness(_database())


# ── 점검이 실제로 돌도록 등록돼 있는가 ──────────────────────────────────
#
# 정의만 있고 `main()`이 부르지 않는 점검은 **가장 조용한 고장**이다. 코드가 있으니 읽는 사람은
# 그것이 지켜 준다고 믿지만, 통과 결과에는 그 판정이 한 번도 들어가지 않는다.


def test_every_check_is_actually_run():
    import ast
    import inspect

    source = inspect.getsource(verify_deployment)
    tree = ast.parse(source)

    defined = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name.startswith("check_")
    }
    main = next(
        node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "main"
    )
    referenced = {node.id for node in ast.walk(main) if isinstance(node, ast.Name)}

    assert defined, "점검 함수를 하나도 찾지 못했다 — 이 시험의 전제가 깨졌다"
    assert defined <= referenced, (
        f"정의됐지만 main()이 부르지 않는 점검: {sorted(defined - referenced)}"
    )


@pytest.mark.parametrize("status", [502, 401, 200, 422])
def test_rag_proxy_requires_backend_validation(monkeypatch, status):
    httpx = verify_deployment.httpx
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: httpx.Response(status, json={}))
    with pytest.raises(verify_deployment.VerificationFailure):
        verify_deployment.check_rag_proxy()


def test_rag_proxy_empty_request(monkeypatch):
    def post(url, **kwargs):
        assert kwargs["json"] == {}
        return verify_deployment.httpx.Response(
            422,
            json={
                "code": "REQUEST_VALIDATION_FAILED",
                "instance": "/ai/search",
                "detail": "request validation failed: body.message: Field required",
            },
        )

    monkeypatch.setattr(verify_deployment.httpx, "post", post)
    verify_deployment.check_rag_proxy()
