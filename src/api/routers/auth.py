"""
`/auth` 라우터 — 제공자 로그인·토큰 갱신·로그아웃.

역할/범위: HTTP 계약만 정의한다. 세션 수명·역할 판정·계정 생성 규칙은
`src/core/services/account/login.py`가 갖고, 어느 제공자 구현과 저장소를 쓰는지는
`src/api/deps.py`가 고른다. 설계 전체는 `docs/accounts-and-auth.md`.

## 회원가입 엔드포인트가 없다

첫 로그인에서 계정이 없으면 그 자리에서 만든다. 가입을 따로 두면 제공자가 이미 확인해 준 정보를
사용자에게 다시 묻게 된다.

## 제공자를 경로에 둔 이유

`POST /auth/{provider}/login`처럼 경로로 가르면, 제공자를 하나 더 받을 때 **경로가 하나 늘고**
생성되는 클라이언트에 함수가 하나 늘 뿐 기존 함수의 모양이 바뀌지 않는다. 바디의 필드로 받으면
제공자를 더할 때마다 같은 함수의 허용 값이 바뀌어 클라이언트가 조용히 넓어진다.

## 여기서 도메인 예외를 잡지 않는다

`UnknownProvider`(422)·`SessionNotActive`(401)·`TokenExpired`/`TokenInvalid`(401)·
`IdentityVerificationFailed`(401)는 모두 `AppError` 서브클래스라 중앙
핸들러(`src/api/errors/handlers.py`)가 Problem Details로 바꾼다 — 라우터가 변환을 적어 두면 새
경로가 그것을 빠뜨렸을 때 같은 실패가 그 경로에서만 500으로 나간다.
"""

from fastapi import APIRouter, Depends

from src.api.auth.dependencies import AuthenticatedCaller, require_caller
from src.api.deps import get_login_service
from src.api.presenters.account_presenter import (
    to_logout_response,
    to_token_pair_response,
)
from src.api.responses.auth import LOGIN_RESPONSES, LOGOUT_RESPONSES, REFRESH_RESPONSES
from src.api.schemas.auth import (
    LoginRequest,
    LogoutResponse,
    ProviderPath,
    RefreshRequest,
    TokenPairResponse,
)
from src.core.services.account.login import LoginService

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/{provider}/login", response_model=TokenPairResponse, responses=LOGIN_RESPONSES)
async def log_in(
    provider: ProviderPath,
    payload: LoginRequest,
    service: LoginService = Depends(get_login_service),
) -> TokenPairResponse:
    """제공자가 발급한 증명을 검증해 계정을 열고 토큰 두 개를 발급한다.

    계정이 없으면 이 요청에서 만들어진다 — 회원가입은 별도 절차가 아니다.
    """
    tokens = await service.log_in(
        provider.to_domain(), payload.credential, client_label=payload.client_label
    )
    return to_token_pair_response(tokens)


@router.post("/refresh", response_model=TokenPairResponse, responses=REFRESH_RESPONSES)
async def refresh_tokens(
    payload: RefreshRequest, service: LoginService = Depends(get_login_service)
) -> TokenPairResponse:
    """Refresh 토큰으로 새 토큰 두 개를 받는다.

    갱신을 별도 엔드포인트로 둔 이유: 요청 처리 중에 토큰을 응답에 끼워 주면 **모든 응답이**
    토큰을 실을 수 있게 되어 생성되는 클라이언트 타입이 지저분해지고, 브라우저가 매 응답마다
    토큰이 왔는지 확인해야 한다.

    Refresh 토큰을 **바디로** 받는다 — `Authorization` 헤더는 Access 토큰 자리이고, 둘을 같은
    자리로 받으면 이 엔드포인트만 그 의미가 달라져 추출 지점이 둘로 갈린다.
    """
    return to_token_pair_response(await service.refresh(payload.refresh_token))


@router.post("/logout", response_model=LogoutResponse, responses=LOGOUT_RESPONSES)
async def log_out(
    caller: AuthenticatedCaller = Depends(require_caller),
    service: LoginService = Depends(get_login_service),
) -> LogoutResponse:
    """이 기기의 로그인만 끊는다. 다른 기기는 그대로 남는다."""
    await service.log_out(caller.account_id, caller.session_id)
    return to_logout_response(1)


@router.post("/logout-all", response_model=LogoutResponse, responses=LOGOUT_RESPONSES)
async def log_out_everywhere(
    caller: AuthenticatedCaller = Depends(require_caller),
    service: LoginService = Depends(get_login_service),
) -> LogoutResponse:
    """모든 기기의 로그인을 끊는다 — 토큰이 샜다고 판단했을 때 쓰는 통로다."""
    revoked = await service.log_out_everywhere(caller.account_id)
    return to_logout_response(revoked)
