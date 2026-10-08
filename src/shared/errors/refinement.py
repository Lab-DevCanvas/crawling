"""
데이터 정제(AI 호출) 예외 — AI 공급자 어댑터(`src/infra/ai_anthropic.py`)가 던진다.
공급자를 바꿔도 호출부가 보는 예외는 이것이다 — 벤더 예외 타입이 도메인으로 새지 않는다.
"""

from src.shared.errors.base import AppError


class RefinementAIError(AppError):
    """Claude API 호출 또는 응답 파싱이 실패했을 때(SDK 기본 재시도를 모두 소진한 경우 포함).

    이 예외는 재시도 로직을 스스로 갖지 않는다 — 재시도는 anthropic SDK의 `max_retries`에 맡긴다.
    호출부는 이 예외를 잡아 해당 항목만 REVIEW_REQUIRED로 표시하고 계속 진행한다(한 항목의 실패가
    배치 전체를 죽이지 않게 하기 위함).

    정제 배치는 HTTP 요청 경로가 아니라 `scripts/run_refinement.py`에서 실행되므로 상태코드는
    `AppError` 기본값(500/INTERNAL_ERROR)을 그대로 쓴다."""
