"""AI 검색의 설정·공급자 장애·용량 제한을 중앙 HTTP 핸들러로 전달한다."""

from src.shared.errors.base import ServiceUnavailableError, TooManyRequestsError


class AISearchUnavailableError(ServiceUnavailableError):
    http_status = 503
    code = "AI_SEARCH_UNAVAILABLE"

    def __init__(self, detail: str = "AI 검색을 현재 사용할 수 없습니다."):
        super().__init__(detail)


class SearchVariantSetupError(AISearchUnavailableError):
    """검색 변형 선언을 쓸 수 없어 검색 경로를 조립할 수 없다.

    이것은 **설정 오류이지 서버 결함이 아니다.** 그래서 중앙 핸들러를 타는 예외로 두어 503과
    함께 **무엇을 고쳐야 하는지**를 돌려준다 — 처음에는 평범한 예외여서 모든 검색 요청이
    원인을 말하지 않는 500이 됐고, 그 상태는 설정 오류를 서버 결함처럼 보이게 한다.

    메시지에 선언 파일의 내용을 적는 것은 공격자에게 쓸모가 없고, 고치는 사람에게는 유일하게
    필요한 정보다.
    """

    code = "SEARCH_VARIANT_SETUP"


class AIProviderError(AISearchUnavailableError):
    code = "AI_PROVIDER_UNAVAILABLE"

    def __init__(
        self, detail: str = "AI 공급자를 사용할 수 없습니다.", *, status_code: int | None = None
    ):
        super().__init__(detail)
        self.status_code = status_code


class AISearchLimitError(TooManyRequestsError):
    http_status = 429
    code = "AI_SEARCH_LIMIT"

    def __init__(self):
        super().__init__("AI 검색 사용량 한도에 도달했습니다. 잠시 후 다시 시도해주세요.")


class AISearchBusyError(AISearchLimitError):
    code = "AI_SEARCH_BUSY"

    def __init__(self):
        TooManyRequestsError.__init__(self, "현재 검색 요청이 많습니다")


class AISearchRateLimitError(AISearchLimitError):
    code = "AI_SEARCH_RATE_LIMIT"

    def __init__(self):
        TooManyRequestsError.__init__(self, "현재 검색 요청이 많습니다")


class AISearchDailyLimitError(AISearchLimitError):
    code = "AI_SEARCH_DAILY_LIMIT"

    def __init__(self):
        TooManyRequestsError.__init__(
            self, "오늘 서비스 전체의 검색 사용량 한도에 도달했습니다. 내일 다시 이용해주세요."
        )


class AIProviderLimitError(AIProviderError):
    code = "AI_PROVIDER_LIMIT"

    def __init__(self):
        super().__init__("AI 서비스가 일시적으로 요청을 처리하지 못하고 있습니다", status_code=429)
