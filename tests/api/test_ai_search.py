"""AI 엔드포인트 등록·요청 검증·오류 응답 계약."""

import pytest

from src.api.deps import get_ai_search_service
from src.api.main import app
from src.shared.errors.ai_search import AIProviderError
from tests.unit.test_ai_search import Backend, service


def test_ai_endpoint(client):
    app.dependency_overrides[get_ai_search_service] = lambda: service(Backend("plan"))
    response = client.post("/ai/search", json={"message": "지원 계획 만들어줘"})
    assert response.status_code == 200
    assert response.json()["mode"] == "plan"
    assert response.json()["plan"][0]["kind"] == "suggestion"
    assert client.post("/ai/search", json={"message": ""}).status_code == 422


def test_ai_disabled(client):
    s = service(Backend())
    s.enabled = False
    app.dependency_overrides[get_ai_search_service] = lambda: s
    response = client.post("/ai/search", json={"message": "추천"})
    assert response.status_code == 503
    assert response.json()["code"] == "AI_SEARCH_UNAVAILABLE"


def test_stream_progress_precedes_verified_result(client):
    import json

    app.dependency_overrides[get_ai_search_service] = lambda: service(Backend())
    response = client.post(
        "/ai/search", json={"message": "추천"}, headers={"Accept": "text/event-stream"}
    )
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-accel-buffering"] == "no"
    frames = [frame.split("\n") for frame in response.text.strip().split("\n\n")]
    payloads = [json.loads(lines[1][6:]) for lines in frames]
    assert [p["stage"] for p in payloads[:-1]] == [
        "interpreting",
        "searching",
        "filtering",
        "generating",
        "verifying",
    ]
    assert frames[-1][0] == "event: result"
    assert payloads[-1]["results"]


def test_stream_quota_error_preserves_code(client):
    import json

    s = service(Backend())
    s.admission.active = s.admission.concurrency
    app.dependency_overrides[get_ai_search_service] = lambda: s
    response = client.post(
        "/ai/search", json={"message": "추천"}, headers={"Accept": "text/event-stream"}
    )
    assert response.text.startswith("event: error")
    payload = json.loads(response.text.split("data: ")[1])
    assert payload["code"] == "AI_SEARCH_BUSY"
    assert payload["status"] == 429


def test_internal_trace_links_message_and_response_without_exposing_steps(client):
    from tests.unit.test_search_trace import Store

    store = Store()
    app.dependency_overrides[get_ai_search_service] = lambda: service(Backend(), trace_store=store)
    response = client.post(
        "/ai/search", json={"message": "추천", "conversation_id": "chat", "message_id": "message"}
    )
    assert response.status_code == 200
    data = response.json()
    assert all(row["request_id"] == data["request_id"] for row in store.rows)
    assert all(row["message_id"] == "message" for row in store.rows)
    assert "trace" not in data


def test_json_failure_links_internal_trace(client):
    from src.shared.errors.ai_search import AIProviderError
    from tests.unit.test_search_trace import Store

    store, backend = Store(), Backend()

    async def fail(*args):
        raise AIProviderError("private provider error")

    backend.interpret = fail
    app.dependency_overrides[get_ai_search_service] = lambda: service(backend, trace_store=store)
    # 앞선 결과를 가리키는 질문은 낱말로 대신 답할 수 없어 실패로 끝난다.
    response = client.post(
        "/ai/search", json={"message": "추천", "previous_result_ids": ["a" * 24]}
    )
    assert response.status_code == 503
    assert response.json()["details"]["request_id"] == store.rows[-1]["request_id"]
    assert store.rows[-1]["status"] == "failed"
    assert "trace" not in response.json()["details"]


@pytest.mark.parametrize("accept", ["application/json", "text/event-stream"])
def test_answer_without_the_model_still_reports_the_outage(client, monkeypatch, accept):
    """모델 없이 답을 냈다고 해서 장애 알림까지 사라지면, 아무도 모르는 채로 품질이 떨어져 있다."""
    reported = []
    monkeypatch.setattr(
        "src.api.routers.ai.report_stream_error", lambda _, exc: reported.append(exc)
    )
    backend = Backend()

    async def refuse(*args):
        raise AIProviderError("credits", status_code=402)

    backend.interpret = refuse
    app.dependency_overrides[get_ai_search_service] = lambda: service(backend)

    response = client.post("/ai/search", json={"message": "추천"}, headers={"Accept": accept})

    assert response.status_code == 200
    assert '"status":"degraded"' in response.text
    assert "fault" not in response.text
    assert [exc.status_code for exc in reported] == [402]
