"""
로깅 전역 설정 — 표준 `logging` 모듈을 **프로세스 시작 시 한 번만** 구성한다.

역할/범위: 이 파일 하나만 `logging.basicConfig`류 전역 설정을 건드린다. 다른 모듈은 여기서 만든
컨벤션(`logging.getLogger("taco_infocroll.<계층>.<모듈>")`)만 따라 로거를 얻어 쓴다.
자세한 규칙과 collector 계층(print 기반)과의 관계는 docs/error-handling-and-logging.md 참고.

## 왜 환경에 따라 모양을 바꾸는가

사람이 보면서 고치는 환경에서는 사람이 읽는 줄이 낫고, 기계 안에서는 **거를 수 있는 줄**이
낫다. 알림이 들고 온 추적 식별자로 그 사건의 줄만 꺼내는 것이 이 체계의 알맹이인데, 사람이
읽는 모양에서는 그 꺼내기가 글자 맞추기가 되고 글 모양이 바뀌는 날 조용히 빗나간다.

그래서 고르는 일을 여기서 한 번만 한다 — 자리마다 고르게 하면 어떤 로거는 거를 수 없는 줄을
남기고, 그 사실은 그 줄을 찾을 때가 되어서야 드러난다.

## 왜 `src/api/`가 아니라 공용 자리인가

이 모양을 쓰는 프로세스는 API 서버만이 아니다. 배치 컨테이너(수집·색인·검색 동기화·하루 요약)도
같은 모양으로 적어야 **알림이 들고 온 식별자로 그 기계의 줄을 거를 수 있다.** 고르는 자리가
`src/api/` 안에 있던 동안 배치 진입점은 그것을 부를 수 없었고, 그래서 그 줄들은 식별자도 없고
JSON도 아니었다 — 선언은 "배치 컨테이너가 물려받는다"고 말하는데 실제로는 아무도 물려받지
않았다. 공용 자리로 옮겨 그 약속을 지킬 수 있게 했다.

부르는 자리는 **각 프로세스의 진입점**이다: 두 앱의 기동 수명(`src/api/main.py`,
`src/api/workbench.py`)과 각 배치 스크립트의 `main()`. 진입점이 부르는지는 시험이
**그 `main()`을 지나가며** 확인한다(`tests/unit/test_structured_logs.py`).
"""

import logging

from src.shared.config import Settings
from src.shared.observability.json_logs import JsonFormatter
from src.shared.observability.trace_context import set_trace_id
from src.shared.observability.trail import TrailHandler

LOG_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"

#: 사람이 읽는 줄을 쓰는 환경.
HUMAN_READABLE_ENV = "local"


def configure_logging(settings: Settings) -> None:
    """앱 시작(lifespan) 시 1회 호출. api_env에 따라 로그 레벨과 **모양**을 정한다."""
    level = logging.DEBUG if settings.api_env == HUMAN_READABLE_ENV else logging.INFO
    logging.basicConfig(level=level, format=LOG_FORMAT, force=True)
    if settings.api_env != HUMAN_READABLE_ENV:
        for handler in logging.getLogger().handlers:
            handler.setFormatter(JsonFormatter())

    # 우리 로그를 요청이 지나온 길에도 남긴다. 모양을 정하는 줄 뒤에 붙인다 — 이것은 쓰지 않고 모은다.
    logging.getLogger().addHandler(TrailHandler(level=logging.INFO))

    # 이 프로세스가 사건의 한가운데에서 시작됐으면(배치 컨테이너) 그 식별자를 물려받는다.
    # 받지 않으면 그 프로세스의 모든 줄이 "식별자 없음"으로 남아, 깨운 쪽의 알림과 이어지지
    # 않는다 — 이어 주는 것이 이 값의 유일한 쓸모다.
    if settings.trace_id:
        set_trace_id(settings.trace_id)

    # uvicorn 자체 로거는 uvicorn이 이미 포맷을 설정하므로 레벨만 맞춘다(중복 설정 방지).
    logging.getLogger("uvicorn.error").setLevel(level)

    # DB 드라이버의 DEBUG에는 검색어·원문 응답이 포함될 수 있어 로컬에서도 억제한다.
    logging.getLogger("pymongo").setLevel(logging.WARNING)

    # HTTP 클라이언트의 INFO는 요청 주소 전체를 적는다. 공공 API는 인증키를 주소에 싣고, 이 로그는
    # 비밀값을 지우는 스트림(`scrubbed_output`)보다 먼저 만들어져 키가 그대로 남는다.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
