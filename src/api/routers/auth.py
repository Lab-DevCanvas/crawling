"""
`/auth` 라우터 — 제공자 로그인·토큰 갱신·로그아웃.

역할/범위: HTTP 계약만 정의한다. 세션 수명·역할 판정·계정 생성 규칙은
`src/core/services/account/login.py`가 갖고, 어느 제공자 구현과 저장소를 쓰는지는
`src/api/deps.py`가 고른다. 설계 전체는 `docs/accounts-and-auth.md`.

## 로그인에 들어오는 길이 둘이다

| 길 | 받는 것 | 누가 쓰나 |
|---|---|---|
| `POST /auth/{provider}/login` | 제공자가 발급한 **ID 토큰** | 이미 로그인을 마친 호출자(프런트가 스스로 할 때) |
| `GET /auth/{provider}/start` → `.../callback` | **인가 코드**(브라우저가 거쳐 온다) | 사용자를 직접 상대할 때 |

뒤쪽이 필요한 이유: 앞쪽은 "누군가 이미 ID 토큰을 들고 있다"를 전제하는데, 그 누군가가 없으면
아무도 로그인할 수 없다. 뒤쪽은 **이 서버가** 사용자를 제공자로 보내고 돌아온 코드를 교환한다.

두 길이 만나는 지점은 하나다 — 코드를 ID 토큰으로 바꾼 뒤에는 **앞쪽과 같은 경로**를 쓴다
(`LoginService.log_in`). 검증·계정 생성·토큰 발급을 두 벌로 만들지 않는다.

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

import secrets

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import RedirectResponse

from src.api.auth.cookies import (
    attach_state,
    attach_tokens,
    clear_state,
    clear_tokens,
)
from src.api.auth.dependencies import AuthenticatedCaller, require_caller
from src.api.auth.transport import extract_login_state, extract_refresh_token
from src.api.deps import get_code_exchange, get_login_service
from src.api.params.auth import AuthorizationCodeQuery, AuthorizationStateQuery
from src.api.presenters.account_presenter import (
    to_logout_response,
    to_token_pair_response,
)
from src.api.responses.auth import (
    CALLBACK_RESPONSES,
    LOGIN_RESPONSES,
    LOGOUT_RESPONSES,
    REFRESH_RESPONSES,
    START_RESPONSES,
)
from src.api.schemas.auth import (
    LoginRequest,
    LogoutResponse,
    ProviderPath,
    RefreshRequest,
    TokenPairResponse,
)
from src.core.ports.authorization_code import AuthorizationCodeExchangePort
from src.core.services.account.login import LoginService
from src.core.types.account.models import IdentityProvider
from src.shared.errors.account import AuthSetupMissingError, IdentityVerificationFailed

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/{provider}/login", response_model=TokenPairResponse, responses=LOGIN_RESPONSES)
async def log_in(
    provider: ProviderPath,
    payload: LoginRequest,
    response: Response,
    service: LoginService = Depends(get_login_service),
) -> TokenPairResponse:
    """제공자가 발급한 증명을 검증해 계정을 열고 토큰 두 개를 발급한다.

    계정이 없으면 이 요청에서 만들어진다 — 회원가입은 별도 절차가 아니다.
    """
    tokens = await service.log_in(
        provider.to_domain(), payload.credential, client_label=payload.client_label
    )
    # 쿠키도 함께 심는다. 몸통으로도 돌려주는 이유: 브라우저가 아닌 호출자는 쿠키 저장고를
    # 갖지 않으므로, 몸통을 없애면 그쪽 로그인이 통째로 막힌다.
    _issue(response, tokens)
    return to_token_pair_response(tokens)


@router.post("/refresh", response_model=TokenPairResponse, responses=REFRESH_RESPONSES)
async def refresh_tokens(
    payload: RefreshRequest,
    request: Request,
    response: Response,
    service: LoginService = Depends(get_login_service),
) -> TokenPairResponse:
    """Refresh 토큰으로 새 토큰 두 개를 받는다.

    갱신을 별도 엔드포인트로 둔 이유: 요청 처리 중에 토큰을 응답에 끼워 주면 **모든 응답이**
    토큰을 실을 수 있게 되어 생성되는 클라이언트 타입이 지저분해지고, 브라우저가 매 응답마다
    토큰이 왔는지 확인해야 한다.

    Refresh 토큰을 **쿠키에서 먼저** 찾고, 없으면 바디에서 받는다. 바디를 계속 받는 이유:
    브라우저가 아닌 호출자는 쿠키를 갖지 않으므로, 쿠키만 받으면 그쪽의 갱신 경로가 사라진다.
    어디서 찾는지는 `transport.py`가 소유한다 — 그 자리가 하나여야 실어 오는 방식을 바꿀 때
    한 곳만 고친다.
    """
    tokens = await service.refresh(extract_refresh_token(request, payload.refresh_token))
    # 갱신에서도 쿠키를 다시 심는다. 심지 않으면 **새 토큰은 몸통에만 있고 브라우저는 옛 쿠키를
    # 계속 보낸다** — 그 쿠키가 만료되는 순간 사용자가 아무 잘못 없이 로그아웃된다.
    _issue(response, tokens)
    return to_token_pair_response(tokens)


@router.post("/logout", response_model=LogoutResponse, responses=LOGOUT_RESPONSES)
async def log_out(
    response: Response,
    caller: AuthenticatedCaller = Depends(require_caller),
    service: LoginService = Depends(get_login_service),
) -> LogoutResponse:
    """이 기기의 로그인만 끊는다. 다른 기기는 그대로 남는다."""
    await service.log_out(caller.account_id, caller.session_id)
    # 쿠키를 치우지 않으면 **로그아웃한 사용자가 계속 인증된 채로 남는다** — 세션은 끊겼지만
    # 브라우저는 그 토큰을 계속 보내고, 만료될 때까지 통과한다.
    clear_tokens(response, cross_site=_cross_site())
    return to_logout_response(1)


@router.post("/logout-all", response_model=LogoutResponse, responses=LOGOUT_RESPONSES)
async def log_out_everywhere(
    response: Response,
    caller: AuthenticatedCaller = Depends(require_caller),
    service: LoginService = Depends(get_login_service),
) -> LogoutResponse:
    """모든 기기의 로그인을 끊는다 — 토큰이 샜다고 판단했을 때 쓰는 통로다."""
    revoked = await service.log_out_everywhere(caller.account_id)
    clear_tokens(response, cross_site=_cross_site())
    return to_logout_response(revoked)


def _cross_site() -> bool:
    """쿠키를 다른 출처에도 보낼 것인가 — 설정이 정한다.

    여기서 설정을 읽는 이유: 쿠키 속성은 응답을 만드는 자리에서만 필요하고, 그 값을 의존성으로
    받아 두면 쿠키를 심지 않는 경로까지 그 설정에 묶인다.
    """
    from src.shared.config import get_settings

    return get_settings().oauth_cookie_cross_site


def _issue(response: Response, tokens: object) -> None:
    """발급된 토큰을 쿠키로 심는다 — 속성은 `cookies.py`가 소유한다."""
    attach_tokens(
        response,
        access_token=tokens.access_token,  # type: ignore[attr-defined]
        refresh_token=tokens.refresh_token,  # type: ignore[attr-defined]
        access_expires_at=tokens.access_expires_at,  # type: ignore[attr-defined]
        refresh_expires_at=tokens.refresh_expires_at,  # type: ignore[attr-defined]
        cross_site=_cross_site(),
    )


@router.get("/{provider}/start", response_class=RedirectResponse, responses=START_RESPONSES)
async def start_login(
    provider: ProviderPath,
    exchange: AuthorizationCodeExchangePort = Depends(get_code_exchange),
) -> RedirectResponse:
    """사용자를 제공자의 로그인 화면으로 보낸다.

    이 경로가 필요한 이유는 머리말의 표에 있다 — 프런트가 스스로 로그인하지 않는 동안 사용자를
    제공자로 보내는 주체가 없다.

    설정이 비면 **503으로 거절한다.** 조용히 넘기면 사용자가 제공자 화면에서 "잘못된 요청"을
    보게 되고, 그 화면은 우리 설정이 비었다는 사실을 말해 주지 않는다.
    """
    # **구글만 이 길이 있다.** 교환 구현이 구글 하나뿐인데 경로가 제공자를 받으므로, 막지
    # 않으면 `/auth/apple/start`가 사용자를 **구글 로그인 화면으로** 보낸다 — 그리고 그 실패는
    # 한참 뒤(검증 단계)에 401로만 드러난다.
    if provider.to_domain() is not IdentityProvider.GOOGLE:
        raise AuthSetupMissingError(
            "이 제공자는 브라우저 로그인을 아직 지원하지 않습니다. "
            "제공자가 발급한 ID 토큰을 /auth/{provider}/login 으로 보내주세요."
        )
    if not exchange.usable:
        raise AuthSetupMissingError(
            "브라우저 로그인에 필요한 설정이 없습니다. "
            "GOOGLE_OAUTH_CLIENT_SECRET과 GOOGLE_OAUTH_REDIRECT_URI를 넣어주세요."
        )
    # 표식을 만들어 **브라우저에 심고** 제공자에게도 보낸다. 돌아올 때 둘을 견준다 —
    # 그 대조가 없으면 공격자가 자기 계정의 코드를 피해자에게 밟게 해 **공격자 계정의 세션을
    # 피해자 브라우저에 심을 수 있다**(그 뒤 피해자가 넣는 정보는 공격자가 읽는 계정에 쌓인다).
    state = secrets.token_urlsafe(16)
    # 302를 쓰는 이유: 뒤따르는 요청이 평범한 조회여야 한다(307은 메서드를 유지한다).
    redirect = RedirectResponse(exchange.authorization_url(state), status_code=302)
    attach_state(redirect, state, cross_site=_cross_site())
    return redirect


@router.get("/{provider}/callback", response_class=RedirectResponse, responses=CALLBACK_RESPONSES)
async def finish_login(
    provider: ProviderPath,
    code: AuthorizationCodeQuery,
    state: AuthorizationStateQuery,
    request: Request,
    response: Response,
    exchange: AuthorizationCodeExchangePort = Depends(get_code_exchange),
    service: LoginService = Depends(get_login_service),
) -> RedirectResponse:
    """제공자가 돌려준 코드를 ID 토큰으로 바꿔 로그인을 끝낸다.

    바꾼 뒤에는 **ID 토큰을 받는 길과 같은 경로**를 쓴다 — 검증·계정 생성·토큰 발급을 두 벌로
    만들지 않는다.

    토큰을 **몸통으로 돌려주지 않고 쿠키로만** 준다. 이 응답은 브라우저가 받는 리다이렉트이고,
    주소나 화면에 토큰을 담으면 주소창·이력·리퍼러에 남는다.
    """
    from src.shared.config import get_settings

    if provider.to_domain() is not IdentityProvider.GOOGLE:
        raise AuthSetupMissingError(
            "이 제공자는 브라우저 로그인을 아직 지원하지 않습니다. "
            "제공자가 발급한 ID 토큰을 /auth/{provider}/login 으로 보내주세요."
        )

    destination = get_settings().oauth_success_redirect.strip()
    if not exchange.usable or not destination:
        raise AuthSetupMissingError(
            "브라우저 로그인에 필요한 설정이 없습니다. "
            "GOOGLE_OAUTH_CLIENT_SECRET·GOOGLE_OAUTH_REDIRECT_URI·OAUTH_SUCCESS_REDIRECT를 "
            "넣어주세요."
        )

    # **시작한 브라우저와 같은가.** 다르면 거절한다 — 이 대조가 없으면 공격자가 미리 받아 둔
    # 코드를 피해자에게 밟게 해 그 세션을 피해자 브라우저에 심을 수 있다.
    #
    # 상수 시간 비교를 쓰는 이유: 값을 한 글자씩 맞춰 보며 시간 차이를 재는 길을 닫는다.
    expected = extract_login_state(request)
    if not expected or not secrets.compare_digest(expected, state):
        raise IdentityVerificationFailed("제공자 증명을 신뢰할 수 없습니다.")

    credential = await exchange.exchange(code)
    tokens = await service.log_in(provider.to_domain(), credential, client_label=None)

    # 돌려보낼 곳은 **설정이 정한 한 곳**이다. 요청이 주는 값을 쓰지 않는 이유는 그 설정의
    # 주석에 있다 — 받으면 공격자가 사용자를 자기 화면으로 보낼 수 있다(열린 리다이렉트).
    redirect = RedirectResponse(destination, status_code=302)
    _issue(redirect, tokens)
    # 표식은 한 번 쓰면 끝이다 — 남겨 두면 같은 값으로 **다시 밟을 수 있다.**
    clear_state(redirect, cross_site=_cross_site())
    return redirect
