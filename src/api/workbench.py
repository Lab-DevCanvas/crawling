"""
평가 작업대의 앱 엔트리포인트 — 운영 API와 **다른 앱 객체, 다른 컨테이너, 다른 포트**.

실행:
    uvicorn src.api.workbench:app --host 0.0.0.0 --port 8002

## 왜 별도 앱이고, 왜 별도 묶음이 아닌가

팀이 원격에서 데이터를 보고 질문을 쓰고 정답을 매기는 자리는 운영 API·FE와 **격리**되어야
한다(docs/evaluation-workbench-plan.md 3절). 그 격리의 실체는 **앱 객체·포트·컨테이너·공개
스펙**이고, 이 파일이 그 넷을 가른다.

반대로 `src/` 아래에 **새 묶음을 따로 만들지 않는다.** 이 저장소의 검사기는 레이어
규칙·라우터 규칙·토큰 규칙을 `src/api/...` 경로로 박아 두고 있어, 새 묶음은 그 표 어디에도 없이
**아무 제약도 받지 않고 태어난다.** 같은 묶음 안의 다른 앱이면 그 검사기를 전부 상속한다.

## 자기 문서 경로를 끈다

별도 앱이므로 운영 `openapi.json`에는 작업대 경로가 들어가지 않는다. 그런데 **이 앱 자신의
`/docs`가 열려 있으면** 인증 없는 화면이 자기 경로 전부를 공개한다. 그래서 끈다.

## 운영자 전용 라우터를 인증 없이 싣는 자리

수집 현황은 운영 API에서 운영자 전용이다. 작업대는 그것을 **인증 없이** 보여 준다 — 팀원이
"어느 영역이 허전한가"를 봐야 질문을 쓸 수 있기 때문이다. 판단이 뒤집히면 바꿀 자리는 아래
`include_router` 한 줄이고, 그 대가는 docs/evaluation-workbench-plan.md 9절이 소유한다.
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.middleware.base import BaseHTTPMiddleware

from src.api.errors.delivery import ReportQueue
from src.api.errors.handlers import (
    app_error_handler,
    unhandled_exception_handler,
    validation_error_handler,
)
from src.api.middleware.correlation import CorrelationIdMiddleware
from src.api.routers import dashboard, workbench
from src.api.services.request_audit import audit_requests
from src.infra.alerting import WebhookAlerts
from src.infra.db import get_db
from src.infra.error_tracking_sentry import build_error_tracker
from src.infra.repositories.audit_repository import AuditRepository
from src.shared.config import get_settings
from src.shared.config.containers import CONTAINERS
from src.shared.errors.base import AppError
from src.shared.observability.logging_setup import configure_logging

logger = logging.getLogger("taco_infocroll.workbench")

#: 이 앱이 도는 컨테이너. 포트·경로의 단일 출처는 컨테이너 목록이다.
_CONTAINER = next(container for container in CONTAINERS if container.app == "src.api.workbench:app")
#: 작업대가 받는 경로의 접두사. 선언에 공개 경로가 없으면 조립이 성립하지 않는다 — 그 모순을
#: 기동 시점에 터뜨린다(요청을 받은 뒤에 터지면 설정 오류가 서버 결함처럼 보인다).
if _CONTAINER.public_path is None:
    raise RuntimeError("작업대 컨테이너 선언에 공개 경로가 없다 — src/shared/config/containers.py")
_PREFIX = _CONTAINER.public_path.rstrip("/")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """기동 시 로그 설정만 한다.

    **원장의 인덱스를 여기서 만들지 않는다.** 그 일은 운영 앱의 기동 경로가 한다 — 두 앱이 같은
    인덱스를 만들면 "누가 만드는가"가 둘이 된다. 작업대는 원장을 읽기만 한다.

    정답집 컬렉션(질문·후보)의 유일 인덱스는 **그 저장소 객체가 만들어질 때** 선다
    (`src/infra/repositories/golden_authoring_repository.py`). 요청마다 조립되므로 첫 요청이
    그 일을 한다. 그것을 기동 경로로 끌어오지 않는 이유: 인덱스의 소유자는 그 컬렉션을 쓰는
    저장소이고, 그 자리에 두어야 저장소를 쓰는 **모든 경로**(스크립트 포함)가 같은 보장을 받는다.
    """
    configure_logging(get_settings())
    # **알림 수단과 감사 원장을 여기서도 세운다.** 전에는 세우지 않아서, 이 앱이 500을 내면
    # 핸들러가 보낼 곳을 찾지 못해 **조용히 넘어갔다** — 운영 앱과 같은 핸들러를 쓰면서 같은
    # 알림을 받지 못하는 상태였고, 그 사실은 아무것도 실패시키지 않는다.
    settings = get_settings()
    _app.state.alerts = WebhookAlerts.from_settings(settings)
    _app.state.audit = AuditRepository(get_db())
    _app.state.machine_role = settings.machine_role
    # 오류 추적도 같은 이유로 여기서 만든다. 제품 분석은 만들지 않는다(`src/api/main.py`의 사유).
    _app.state.errors = build_error_tracker(settings)
    reports = _app.state.reports = ReportQueue()
    yield
    reports.close()
    _app.state.reports = None
    if _app.state.errors is not None:
        _app.state.errors.close()


app = FastAPI(
    lifespan=lifespan,
    title="TACO InfoCroll 평가 작업대",
    description="팀이 함께 데이터를 보고 질문을 쓰고 정답을 매기는 자리. 제품 표면이 아니다.",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

# 운영 앱과 같은 순서로 끼운다 — 식별자를 세우는 쪽이 먼저 돌아야 감사 기록이 그 값을 쓴다.
app.add_middleware(BaseHTTPMiddleware, dispatch=audit_requests)
app.add_middleware(CorrelationIdMiddleware)
app.add_exception_handler(AppError, app_error_handler)  # type: ignore[arg-type]
app.add_exception_handler(RequestValidationError, validation_error_handler)  # type: ignore[arg-type]
app.add_exception_handler(Exception, unhandled_exception_handler)

app.include_router(workbench.router)
# 수집 현황 — **인증 없이** 싣는다(머리말 참고). 운영 앱에서는 같은 라우터가 운영자 전용이다.
app.include_router(dashboard.router, prefix=_PREFIX)
