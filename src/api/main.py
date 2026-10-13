"""
FastAPI 앱 엔트리포인트.

역할/범위: 앱 인스턴스 생성, 라우터 등록, CORS/예외 핸들러 등 앱 전역 설정만 담당한다. 비즈니스 로직은
절대 여기 쓰지 않는다(routers/services/repositories로 위임 — docs/layer-responsibilities.md).

실행법:
    cd <저장소 루트>
    pip install -r requirements.txt
    uvicorn src.api.main:app --reload

    설정값은 저장소 루트의 .env에서 읽는다(.env.example 참고). 배포 서버에서는 배포 워크플로가
    GitHub Secrets의 값을 컨테이너 환경변수로 넣어 준다 — docs/secrets-and-config.md.

접속: http://localhost:8000/docs (Swagger UI 자동 생성)
"""

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from src.api.auth.dependencies import require_operator
from src.api.errors.handlers import (
    app_error_handler,
    unhandled_exception_handler,
    validation_error_handler,
)
from src.api.logging_setup import configure_logging
from src.api.middleware.correlation import CorrelationIdMiddleware
from src.api.routers import (
    accounts,
    activities,
    ai,
    auth,
    crawl_jobs,
    dashboard,
    meta,
    metrics,
    raw,
    source_configs,
)
from src.infra.auth.session_store_mongo import ensure_session_indexes
from src.infra.db import ensure_indexes, get_db
from src.shared.config import get_settings
from src.shared.errors.base import AppError

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_logging(settings)
    try:
        ensure_indexes()
        # 세션 TTL 인덱스는 **API 기동 경로에서만** 만든다. 공용 `ensure_indexes()`에 넣으면
        # 그것을 예외 없이 부르는 수집 cron까지 인증 인덱스 생성에 묶인다. 어댑터 생성자에서
        # 만들지 않는 이유는 반대쪽이다 — 그 어댑터는 요청마다 만들어진다.
        ensure_session_indexes(get_db())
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

# 운영자 역할을 요구하는 의존성. **기능 스위치가 꺼져 있으면 아무것도 확인하지 않고 통과시킨다**
# (지금의 의도된 상태 — src/api/auth/dependencies.py, docs/accounts-and-auth.md).
#
# 라우터 단위의 보호를 **여기에 모은** 이유: 어느 엔드포인트가 보호 대상인지가 한 화면에
# 보여야 한다. 라우터 파일마다 흩어져 있으면 새 라우터를 더할 때 빠뜨린 것이 드러나지 않는다.
# 일부 메서드만 보호하는 라우터(조회는 공개, 변경은 운영자)는 그 라우터 파일에서 경로별로
# 붙인다 — 그쪽은 "이 메서드만"이라는 정보가 경로 옆에 있어야 읽힌다.
_OPERATOR_ONLY = [Depends(require_operator)]

app.include_router(auth.router)
app.include_router(accounts.router)
app.include_router(activities.router)
app.include_router(ai.router)
app.include_router(raw.router)
app.include_router(crawl_jobs.router, dependencies=_OPERATOR_ONLY)
app.include_router(source_configs.router, dependencies=_OPERATOR_ONLY)
app.include_router(dashboard.router, dependencies=_OPERATOR_ONLY)
app.include_router(metrics.router, dependencies=_OPERATOR_ONLY)
app.include_router(meta.router)
