"""
`src/api/errors.py` 중앙 에러 핸들러 자체에 대한 계약 테스트.

역할/범위: 개별 라우터의 404/409/422 분기는 각 라우터 테스트 파일(`tests/api/test_raw.py` 등)이
이미 상태코드 단위로 검증한다 — 이 파일은 "모든 에러 응답이 공통으로 지켜야 하는 것"만 다룬다.
1. `X-Correlation-Id` 응답 헤더가 도메인 4xx와 처리되지 않은 500 둘 다에서 나온다(리뷰 지적사항).
2. FastAPI 자체 pydantic 검증 실패(`RequestValidationError`)도 Problem Details 모양으로 통일됐다
   (이전에는 FastAPI 기본 `{"detail": [...]}` 모양을 그대로 내려줘 이 API의 나머지 에러 경로와
   달랐다 — `schemas/errors.py`의 `ProblemDetail` 독스트링이 명시하던 갭, 이번에 해소).
"""

from fastapi.testclient import TestClient

from src.api.deps import get_activity_service
from src.api.main import app


def test_domain_4xx_has_correlation_id_header(client, fake_db):
    res = client.get("/raw/saramin/no-such-id")

    assert res.status_code == 404
    assert res.headers["content-type"].startswith("application/problem+json")
    assert "x-correlation-id" in res.headers
    body = res.json()
    assert res.headers["x-correlation-id"] == body["correlationId"]


def test_unhandled_500_has_correlation_id_header(client):
    """`unhandled_exception_handler`가 실제로 응답을 만들어도 Starlette의 `ServerErrorMiddleware`는
    항상 예외를 다시 raise한다("서버가 로그를 남기거나 테스트 클라이언트가 원하면 다시 raise할 수
    있게" — starlette 자체 주석). 기본 `TestClient`(conftest의 `client` fixture)는 그 raise를 그대로
    전파하므로, 핸들러가 만든 실제 HTTP 응답을 확인하려면 `raise_server_exceptions=False`를 켠
    별도 클라이언트가 필요하다."""

    def _boom():
        raise RuntimeError("boom")

    app.dependency_overrides[get_activity_service] = _boom
    try:
        with TestClient(app, raise_server_exceptions=False) as raw_client:
            res = raw_client.get("/activities")
    finally:
        del app.dependency_overrides[get_activity_service]

    assert res.status_code == 500
    assert res.headers["content-type"].startswith("application/problem+json")
    assert "x-correlation-id" in res.headers
    body = res.json()
    assert res.headers["x-correlation-id"] == body["correlationId"]
    assert body["detail"] == "internal server error"  # 실제 예외 메시지는 노출하지 않는다


def test_request_validation_error_returns_problem_detail_shape(client):
    res = client.post("/crawl-jobs", json={"source": 123})

    assert res.status_code == 422
    assert res.headers["content-type"].startswith("application/problem+json")
    assert "x-correlation-id" in res.headers

    body = res.json()
    assert body["type"] == "about:blank"
    assert body["status"] == 422
    assert body["code"] == "REQUEST_VALIDATION_FAILED"
    assert isinstance(body["detail"], str)  # FastAPI 기본 모양(리스트)이 아니라 사람이 읽는 문자열
    assert body["correlationId"] == res.headers["x-correlation-id"]
    assert "errors" in body["details"]
    assert isinstance(body["details"]["errors"], list)
    assert body["details"]["errors"][0]["loc"]
