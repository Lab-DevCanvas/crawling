"""
`AppError` 계층 — 이 저장소의 모든 도메인 예외가 상속하는 공통 베이스와 상태코드별 구체 서브클래스.

역할/범위: 예외가 스스로 "어떤 HTTP 상태코드와 머신 판별용 코드로 표현되는가"를 들고 있게 한다.
그 값을 실제 HTTP 응답으로 조립하는 일은 `src/api/errors/problem_details.py`가 담당하고, 이 파일은
응답 포맷을 전혀 모른다.

이 파일은 순수 파이썬만 쓴다(`fastapi` import 금지) — 도메인 예외를 쓰는 쪽에는 API 서버 없이
단독 실행되는 `scripts/`·`src/core/`도 포함되기 때문이다.

`detail`은 사람이 읽는 메시지, `code`는 클라이언트가 분기에 쓰는 SCREAMING_SNAKE_CASE 문자열,
`details`는 선택적인 구조화된 추가 컨텍스트다.
"""

from typing import Any


class AppError(Exception):
    """모든 도메인 예외의 공통 베이스. 이 클래스를 직접 던지지 않고, 아래 구체 서브클래스
    (`NotFoundError` 등) 중 하나를 상속한 도메인 예외를 정의해 던진다."""

    http_status: int = 500
    code: str = "INTERNAL_ERROR"

    def __init__(self, detail: str, *, details: dict[str, Any] | None = None):
        self.detail = detail
        self.details = details
        super().__init__(detail)


class ConfigurationError(AppError):
    """저장소가 들고 있는 선언·설정·틀을 읽을 수 없을 때(500).

    요청이 아니라 **배포된 것 자체**가 잘못된 경우다. 400으로 돌려주면 부르는 쪽이 값을 고쳐
    다시 시도하게 되는데, 고칠 것은 저장소 안에 있으므로 몇 번을 다시 보내도 같은 답이 온다.
    """

    http_status = 500
    code = "CONFIGURATION_INVALID"


class NotFoundError(AppError):
    """리소스가 존재하지 않을 때(404)."""

    http_status = 404
    code = "NOT_FOUND"


class ValidationError(AppError):
    """요청 값 자체는 파싱됐지만 도메인 규칙상 유효하지 않을 때(400)."""

    http_status = 400
    code = "VALIDATION_FAILED"


class UnprocessableEntityError(AppError):
    """값이 정해진 허용 집합(Enum 성격) 밖이거나 알 수 없는 참조일 때(422). FastAPI가 pydantic
    검증 실패에 이미 422를 쓰므로, 그와 결이 같은 "형식은 맞지만 의미가 잘못됨" 도메인 예외도 같은
    상태코드로 맞춘다."""

    http_status = 422
    code = "UNPROCESSABLE_ENTITY"


class ConflictError(AppError):
    """요청 자체는 유효하지만 현재 리소스 상태와 충돌할 때(409)."""

    http_status = 409
    code = "CONFLICT"


class ServiceUnavailableError(AppError):
    """외부 의존성 또는 기능이 준비되지 않았을 때(503)."""

    http_status = 503
    code = "SERVICE_UNAVAILABLE"


class TooManyRequestsError(AppError):
    """서버가 정한 요청 용량을 초과했을 때(429)."""

    http_status = 429
    code = "TOO_MANY_REQUESTS"


class UnauthenticatedError(AppError):
    """요청자가 누구인지 확인할 수 없을 때(401).

    "증명이 없다"와 "증명이 틀렸다"를 같은 상태코드·같은 코드로 돌려준다 — 둘을 가려 주면 어느
    쪽을 고치면 통과하는지 알려주는 것과 같다. 어디서 걸렸는지는 로그에만 남는다.
    """

    http_status = 401
    code = "UNAUTHENTICATED"


class ForbiddenError(AppError):
    """누구인지는 확인됐지만 그 일을 할 권한이 없을 때(403).

    401과 나누는 이유: 401은 "다시 로그인하면 될 수 있다"이고 403은 "다시 로그인해도 안 된다"다.
    섞으면 클라이언트가 갱신을 무한히 시도한다.
    """

    http_status = 403
    code = "FORBIDDEN"
