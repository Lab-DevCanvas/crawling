"""
API 서버 로깅 설정 — 표준 `logging` 모듈을 앱 시작 시 한 번만 구성한다.

역할/범위: 이 파일 하나만 `logging.basicConfig`류 전역 설정을 건드린다. 다른 모듈은 여기서 만든
컨벤션(`logging.getLogger("taco_infocroll.api.<모듈>")`)만 따라 로거를 얻어 쓴다.
자세한 규칙과 collector 계층(print 기반)과의 관계는 docs/error-handling-and-logging.md 참고.
"""

import logging

from src.shared.config import Settings

LOG_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"


def configure_logging(settings: Settings) -> None:
    """앱 시작(lifespan) 시 1회 호출. api_env에 따라 로그 레벨만 다르게 준다."""
    level = logging.DEBUG if settings.api_env == "local" else logging.INFO
    logging.basicConfig(level=level, format=LOG_FORMAT)

    # uvicorn 자체 로거는 uvicorn이 이미 포맷을 설정하므로 레벨만 맞춘다(중복 설정 방지).
    logging.getLogger("uvicorn.error").setLevel(level)

    # DB 드라이버의 DEBUG에는 검색어·원문 응답이 포함될 수 있어 로컬에서도 억제한다.
    logging.getLogger("pymongo").setLevel(logging.WARNING)
