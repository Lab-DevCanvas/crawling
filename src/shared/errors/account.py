"""
계정·인증·인가 도메인 예외.

역할/범위: 이 영역의 예외가 어떤 상태코드로 표현되는지만 정한다. 응답 조립은
`src/api/errors/`가 하고, 이 파일은 응답 포맷을 모른다.

## 실패 이유를 메시지에 자세히 담지 않는다

인증 실패에서 "토큰이 없다"와 "서명이 틀리다"와 "세션이 끊겼다"를 가려 주면, 무엇을 고치면
통과하는지 알려주는 것과 같다. 그래서 바깥으로 나가는 말은 같게 두고 추적은 로그가 맡는다.

다만 **401과 403은 가른다.** 401은 "다시 로그인하면 될 수 있다"이고 403은 "다시 로그인해도 안
된다"다. 섞으면 클라이언트가 갱신을 무한히 시도한다.
"""

from src.shared.errors.base import ForbiddenError, NotFoundError, ServiceUnavailableError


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
