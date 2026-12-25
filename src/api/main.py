"""
FastAPI 앱 엔트리포인트.

역할/범위: 앱 인스턴스 생성, 라우터 등록, CORS/예외 핸들러 등 앱 전역 설정만 담당한다. 비즈니스 로직은
절대 여기 쓰지 않는다(routers/services/repositories로 위임 — docs/layer-responsibilities.md).

실행법:
    cd <저장소 루트>
    pip install -r requirements.txt
    uvicorn src.api.main:app --reload

    설정값은 저장소 루트의 .env에서 읽는다(.env.example 참고). 배포 서버에서는 **Infisical**이
    값의 유일한 출처이고, 배포 워크플로가 그것을 받아 컨테이너 환경변수로 넣어 준다. 저장소
    비밀값(GitHub Secrets)에는 Infisical에 접속하기 위한 부트스트랩 자격증명과 클라우드
    자격증명만 남는다 — docs/secrets-and-config.md.

접속: http://localhost:8000/docs (Swagger UI 자동 생성)
"""

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware

from src.api.auth.csrf import refuse_cross_site_writes
from src.api.auth.dependencies import require_operator
from src.api.deps import build_product_analytics, verify_search_assembly, warm_search_catalog
from src.api.errors.delivery import ReportQueue
from src.api.errors.handlers import (
    app_error_handler,
    unhandled_exception_handler,
    validation_error_handler,
)
from src.api.middleware.correlation import CorrelationIdMiddleware
from src.api.routers import (
    accounts,
    activities,
    ai,
    auth,
    categories,
    crawl_jobs,
    dashboard,
    marketing_cards,
    meta,
    metrics,
    raw,
    source_configs,
)
from src.api.services.request_analytics import measure_requests
from src.api.services.request_audit import audit_requests
from src.api.services.request_tracing import trace_requests
from src.infra.alerting import WebhookAlerts
from src.infra.auth.session_store_mongo import ensure_session_indexes
from src.infra.db import ensure_indexes, get_db
from src.infra.error_tracking_sentry import build_error_tracker
from src.infra.repositories.audit_repository import AuditRepository
from src.shared.config import get_settings
from src.shared.errors.ai_search import SearchVariantSetupError
from src.shared.errors.base import AppError
from src.shared.observability.logging_setup import configure_logging

settings = get_settings()


def _warm_search() -> None:
    try:
        warm_search_catalog(get_db())
    except SearchVariantSetupError:
        pass  # 기동 확인이 이미 알렸다.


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
    # 검색 조합이 **조립할 수 있는지** 기동 때 확인한다. 조립은 요청마다 일어나므로, 선언의
    # 오타나 꺼진 스위치는 서버가 뜬 뒤 요청에서만 드러나고 그동안 health는 통과했다 — 그러면
    # 배포의 자동 복구가 발동하지 않아 **설정이 깨진 배포가 그대로 남는다.**
    #
    # **그런데 여기서 예외를 올리면 안 된다.** 이 값들의 일부는 그 기계의 손으로 만든 설정
    # 파일에서 온다(`SEARCH_VARIANT`·분류 모델 스위치). 거기에 오타가 있으면 프로세스가 죽고
    # `restart: unless-stopped`가 무한히 다시 띄우며, 원인이 이미지가 아니라 기계의 설정이므로
    # **옛 이미지로 되돌려도 똑같이 죽는다** — 배포와 무관한 재부팅으로도 발동해 그 기계의 모든
    # 경로가 함께 사라진다. 검색 설정 오류를 전면 장애로 바꾸는 대가는 너무 크다.
    #
    # 그래서 **기억해 두고 `/health`를 실패시킨다.** 배포의 health 관문은 그대로 작동해 되돌리고
    # (그 배포는 성공으로 남지 않는다), 프로세스는 살아 있어 재시작 루프에 빠지지 않으며 앞단이
    # 연결 거부 대신 503을 돌려준다. 데이터베이스·공급자를 부르지 않으므로 외부 의존이 늦게
    # 떠도 막히지 않는다.
    logger = logging.getLogger("taco_infocroll.api")
    try:
        _app.state.search_variant_error = None
        logger.info("search_variant fingerprint=%s", verify_search_assembly())
    except SearchVariantSetupError as error:
        _app.state.search_variant_error = str(error)
        logger.error("검색 조합을 조립할 수 없습니다(health가 실패한다): %s", error)
    # 첫 검색이 목차를 만드는 시간을 기다리지 않게 뒤에서 미리 만든다.
    if settings.ai_search_enabled:
        threading.Thread(target=_warm_search, name="search-catalog-warm", daemon=True).start()
    # 서버 오류를 사람에게 알리는 수단. **여기서 한 번 만든다** — 요청마다 만들면 가릴 값을
    # 매번 다시 모은다. 주소가 비면 보내는 쪽이 조용히 꺼지므로, 켜고 끄는 스위치를 따로 두지
    # 않는다(값이 스위치다).
    _app.state.alerts = WebhookAlerts.from_settings(settings)
    # 감사 원장. **여기서 만든다** — 모듈을 불러오는 것만으로 저장소 연결이 생기면, 저장소가
    # 없는 환경에서 앱을 import하는 것조차 실패한다.
    _app.state.audit = AuditRepository(get_db())
    _app.state.machine_role = settings.machine_role
    # 오류 추적과 제품 분석. 값이 비면 `None`이고, 그러면 아무것도 보내지 않는다.
    _app.state.errors = build_error_tracker(settings)
    # 요청의 걸린 시간도 같은 수단이 남긴다(주소 하나, 클라이언트 하나).
    _app.state.tracer = _app.state.errors
    _app.state.analytics = build_product_analytics()
    # 오류 보고가 응답을 붙들지 않게 하는 줄. 추적보다 먼저 닫는다 — 남은 보고가 추적을 쓴다.
    reports = _app.state.reports = ReportQueue()
    yield
    reports.close()
    _app.state.reports = None
    # 남은 것을 보낸다. 둘 다 기다리는 시간에 상한이 있어 종료가 늦어지지 않는다.
    for sender in (_app.state.analytics, _app.state.errors):
        if sender is not None:
            sender.close()


app = FastAPI(title=settings.app_name, lifespan=lifespan)

# 자격증명(쿠키)을 실은 요청은 **`*`와 함께 쓸 수 없다.** 브라우저는 그 조합의 응답을
# 통째로 버리므로, 교차 출처 호출이 401도 아니고 네트워크 오류로 끝난다 — 그 실패는 서버
# 로그에 아무것도 남기지 않는다. 그래서 출처를 명시했을 때만 자격증명을 허용한다.
#
# 목록이 `*`인 동안에는 쿠키가 교차 출처로 흐르지 않는다. 그 상태에서도 헤더 경로는 그대로
# 동작하므로 지금 쓰는 호출이 깨지지 않는다.
_ALLOWS_CREDENTIALS = "*" not in settings.cors_allow_origins

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allow_origins,
    allow_credentials=_ALLOWS_CREDENTIALS,
    allow_methods=["*"],
    allow_headers=["*"],
)


# 쿠키로 인증되는 쓰기 요청이 **다른 사이트에서 시작되지 않았는지** 본다.
#
# 헤더로만 받던 때에는 이 공격이 구조적으로 불가능했다 — 다른 사이트의 화면은 우리 헤더를
# 붙일 수 없다. 쿠키는 브라우저가 **자동으로** 싣기 때문에 그 전제가 사라졌다. 판정 기준은
# `src/api/auth/csrf.py`가 소유한다.
@app.middleware("http")
async def _refuse_cross_site_writes(request, call_next):
    # 미들웨어에서 올린 예외는 **중앙 핸들러를 거치지 않는다** — 라우팅 바깥이라 Starlette가
    # 그대로 500으로 내보낸다. 그래서 여기서 직접 Problem Details로 바꾼다. 모양과 그 이유는
    # `src/api/errors/handlers.py`가 소유하므로 그 변환을 가져다 쓴다.
    try:
        # 허용 출처를 **요청마다** 읽는다. 앱을 만들 때 한 번 읽어 두면, 목록을 좁혀도 이미
        # 굳은 넓은 목록으로 계속 판정한다 — 좁혔다고 믿는데 넓은 채로 도는 상태가 된다.
        refuse_cross_site_writes(request, allowed_origins=get_settings().cors_allow_origins)
    except AppError as error:
        return await app_error_handler(request, error)
    return await call_next(request)


# 제품 이벤트. 작업대에는 끼우지 않는다 — 팀이 쓰는 도구라 그 호출이 사용자의 사용량에 섞인다.
app.add_middleware(BaseHTTPMiddleware, dispatch=trace_requests)
app.add_middleware(BaseHTTPMiddleware, dispatch=measure_requests)
# **상관관계 미들웨어보다 먼저 적는다.** 나중에 더한 것이 바깥에서 돌므로, 이렇게 적으면
# 식별자를 세우는 쪽이 먼저 돌고 감사 기록이 그 값을 그대로 쓴다 — 순서가 뒤집히면 식별자가
# 둘이 되고, 알림에 적힌 글자로 감사 기록을 찾을 수 없게 된다.
app.add_middleware(BaseHTTPMiddleware, dispatch=audit_requests)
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
app.include_router(categories.router)
app.include_router(ai.router)
app.include_router(raw.router)
app.include_router(crawl_jobs.router, dependencies=_OPERATOR_ONLY)
app.include_router(source_configs.router, dependencies=_OPERATOR_ONLY)
app.include_router(dashboard.router, dependencies=_OPERATOR_ONLY)
app.include_router(metrics.router, dependencies=_OPERATOR_ONLY)
app.include_router(meta.router)
# 카드 그림은 **인증 없이** 내놓는다 — Meta가 우리 토큰을 들고 오지 않으므로 인증을 걸면
# 그림을 가져가지 못하고 게시가 거절된다. 폴더 안쪽만, `.png`만 내놓는다.
app.include_router(marketing_cards.router)

# 판정 화면은 이 앱에 없다. 질문을 쓰고 정답을 매기는 자리는 **평가 작업대**(별도 컨테이너,
# `src/api/workbench.py`)로 옮겼다 — 운영 API에 인증 없는 입구를 두지 않으려는 것이 그 분리의
# 목적이고, 그래서 이 파일에는 그 화면을 가리키는 줄이 남아 있지 않다.
