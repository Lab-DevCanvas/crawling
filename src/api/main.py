"""
FastAPI 앱 엔트리포인트.

역할/범위: 앱 인스턴스 생성, 라우터 등록, CORS/예외 핸들러 등 앱 전역 설정만 담당한다. 비즈니스 로직은
절대 여기 쓰지 않는다(routers/services/repositories로 위임 — docs/layer-responsibilities.md).

실행법:
    cd Project/crawling
    pip install -r requirements.txt
    uvicorn src.api.main:app --reload

    (Infisical로 비밀을 주입하는 경우)
    infisical run --env=dev -- uvicorn src.api.main:app --reload

접속: http://localhost:8000/docs (Swagger UI 자동 생성)
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from src.api.core.correlation import CorrelationIdMiddleware
from src.api.core.db import ensure_indexes
from src.api.core.logging import configure_logging
from src.api.errors.handlers import (
    app_error_handler,
    unhandled_exception_handler,
    validation_error_handler,
)
from src.shared.errors.base import AppError
from src.api.routers import activities, crawl_jobs, raw, source_configs
from src.api.routers import dashboard
from src.shared.config import get_settings

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_logging(settings)
    try:
        ensure_indexes()
    except Exception as e:  # noqa: BLE001 — MongoDB가 아직 안 떠 있어도 앱 자체는 뜨게 한다
        logging.getLogger("taco_infocroll.api").warning(
            "MongoDB 인덱스 생성 실패(서버는 계속 기동함, DB 연결 필요한 요청만 실패함): %s", e
        )
    yield


app = FastAPI(title=settings.app_name, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allow_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(CorrelationIdMiddleware)

# AppError를 Exception보다 먼저 등록할 필요는 없다 — Starlette가 예외 타입의 MRO를 따라 가장
# 구체적으로 일치하는 핸들러를 찾으므로, AppError 서브클래스는 항상 app_error_handler로,
# 그 외 모든 예외는 unhandled_exception_handler(진짜 500)로 간다(src/api/errors/handlers.py 참고).
app.add_exception_handler(AppError, app_error_handler)  # type: ignore[arg-type]
# RequestValidationError는 AppError를 상속하지 않는 별개 예외라 따로 등록해야 한다 — FastAPI가
# 라우터 함수 호출 전 pydantic 검증 단계에서 던지는 예외를, 나머지 에러 응답과 동일한 Problem
# Details 모양으로 통일한다(src/api/errors/handlers.py의 validation_error_handler 독스트링 참고).
# FastAPI 기본 핸들러를 덮어쓴다.
app.add_exception_handler(RequestValidationError, validation_error_handler)  # type: ignore[arg-type]
app.add_exception_handler(Exception, unhandled_exception_handler)

app.include_router(activities.router)
app.include_router(raw.router)
app.include_router(crawl_jobs.router)
app.include_router(source_configs.router)
app.include_router(dashboard.router)


@app.get("/health", tags=["meta"])
def health() -> dict:
    return {"status": "ok", "env": settings.api_env}


# REQ-F-029(서비스 지표 측정) — 다른 에이전트가 동시에 이 파일 상단 import 블록/include_router
# 목록을 편집 중이라 병합 충돌을 피하기 위해 파일 맨 끝에 별도로 등록한다.
from src.api.routers import metrics  # noqa: E402

app.include_router(metrics.router)
