"""AI 검색의 설정·공급자 장애·용량 제한을 중앙 HTTP 핸들러로 전달한다."""

from src.shared.errors.base import ServiceUnavailableError, TooManyRequestsError


class AISearchUnavailableError(ServiceUnavailableError):
    http_status = 503
    code = "AI_SEARCH_UNAVAILABLE"

    def __init__(self, detail: str = "AI 검색을 현재 사용할 수 없습니다."):
        super().__init__(detail)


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
