"""
계정·인증·인가 도메인 예외.

역할/범위: 이 영역의 예외가 어떤 상태코드로 표현되는지만 정한다. 응답 조립은
`src/api/errors/`가 하고, 이 파일은 응답 포맷을 모른다.

## 실패 이유를 메시지에 자세히 담지 않는다

인증 실패에서 "토큰이 없다"와 "서명이 틀리다"와 "세션이 끊겼다"를 가려 주면, 무엇을 고치면
통과하는지 알려주는 것과 같다. 그래서 바깥으로 나가는 말은 같게 두고 추적은 로그가 맡는다.

다만 **401과 403은 가른다.** 401은 "다시 로그인하면 될 수 있다"이고 403은 "다시 로그인해도 안
된다"다. 섞으면 클라이언트가 갱신을 무한히 시도한다.

## 토큰·세션·프로필 예외도 여기 있다

처음에는 그것들을 쓰는 자리(Port와 도메인 서비스)에 함께 뒀다. 저장소 규칙은 예외를 이 폴더에
두게 하고([`../../../AGENTS.md`](../../../AGENTS.md)), 그 규칙에는 이유가 있다 — 예외가 쓰이는
자리마다 흩어지면 "이 영역이 어떤 실패를 낼 수 있는가"를 한눈에 볼 수 없고, 같은 상태코드를
쓰는 예외가 두 곳에서 따로 생긴다. 규칙에 예외를 두는 대신 규칙을 지켰다.
"""

from src.shared.errors.base import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ServiceUnavailableError,
    UnauthenticatedError,
    UnprocessableEntityError,
    ValidationError,
)


class AccountNotFoundError(NotFoundError):
    """세션은 살아 있으나 그 계정 레코드가 없다 — 저장소에서 지워진 경우."""


class OperatorRequiredError(ForbiddenError):
    """운영자 역할이 필요한 작업을 사용자 역할로 요청했다."""


class AuthSetupMissingError(ServiceUnavailableError):
    """인증에 필요한 설정이 없어 그 경로를 돌릴 수 없다.

    조용히 통과시키지 않는 이유: 설정이 없는 채로 넘어가면 "보호를 켰다고 생각하는 동안 아무
    보호도 없는" 상태가 된다. 메시지에는 **무엇을 채워야 하는지**를 적는다 — 그것은 공격자에게
    쓸모가 없고, 고치는 사람에게는 유일하게 필요한 정보다.
    """


class TokenExpired(UnauthenticatedError):
    """수명이 지난 토큰 — 갱신으로 이어진다."""


class TokenInvalid(UnauthenticatedError):
    """서명이 맞지 않거나 구조가 깨진 토큰 — 거부로 이어진다.

    만료와 가르는 이유: 갱신 흐름이 둘을 다르게 다뤄야 한다. 만료는 갱신으로 이어지고 위조는
    거부로 이어지는데, 같은 실패로 묶으면 정상적인 만료에도 재로그인을 요구하게 된다.
    """


class UnknownProvider(UnprocessableEntityError):
    """조립 지점이 그 제공자의 구현을 넣지 않았다.

    401이 아닌 이유: 증명을 확인하지 못한 것이 아니라 **받을 수 없는 값**을 받은 것이다. 401로
    주면 클라이언트가 갱신이나 재로그인을 시도하는데, 그 제공자는 설정이 들어오기 전까지
    영원히 같은 응답을 준다.
    """


class SessionNotActive(UnauthenticatedError):
    """서명은 맞지만 세션이 끊겼다 — 재로그인이 필요하다."""


class ForbiddenProfileField(ValidationError):
    """받지 않기로 한 값이 입력에 섞여 있다.

    400인 이유: 모양은 맞고 값도 읽을 수 있으나 **받지 않기로 한 것**이다. 422(허용 집합 밖)와
    가르는 편이 클라이언트에 유용하다 — 전자는 그 칸을 빼야 하고 후자는 값을 고쳐야 한다.
    """


class ConcurrentAccountWrite(ConflictError):
    """같은 계정·프로필을 동시에 처음 만들려 해서 하나가 밀렸다.

    왜 409인가: 요청 자체는 유효하고 **다시 보내면 성공한다.** 저장 기술의 유일 제약 위반이
    그대로 올라가면 500이 되는데, 그러면 클라이언트는 서버가 고장난 것으로 읽고 재시도하지
    않는다. 실제로 일어나는 경로는 둘이다 — 탭 두 개에서 동시에 첫 로그인, 프로필 저장을 두 번
    동시에 누르는 것.

    유일 제약을 없애서 막지는 않는다. 그것이 있어야 애플리케이션 코드의 "있으면 갱신, 없으면
    삽입"이 동시에 돌 때 둘이 생기는 것을 저장소가 막는다.
    """
