"""로그 한 줄을 **기계가 읽을 수 있는 모양**으로 적는다.

## 왜 JSON 한 줄인가

사람이 읽는 줄(`2026-11-18 09:00 INFO [api] ...`)은 눈으로 보기 좋지만 **거를 수 없다.** 한
사건의 줄만 꺼내려면 글자 맞추기를 해야 하고, 글 모양이 바뀌는 날 그 맞추기가 조용히 빗나간다.

한 줄에 JSON 하나면 기계가 거른다 — 추적 식별자로 거르는 것이 이 체계의 알맹이다. 알림이 들고
온 식별자를 그대로 넣어 그 사건의 줄만 꺼낸다.

줄바꿈을 넣지 않는 이유: 기계의 로그 수집은 **줄 단위**로 모은다. 여러 줄로 적으면 한 사건이
여러 기록으로 쪼개지고, 역추적이 들어간 줄이 특히 그렇게 흩어진다.

## 왜 로컬에서는 쓰지 않는가

사람이 보면서 고치는 환경에서 JSON은 읽기 나쁘다. 거르는 일이 필요한 곳은 **기계 안**이고,
그래서 각 프로세스의 진입점이 환경을 보고 고른다
(`src/shared/observability/logging_setup.py` — API 서버와 배치 컨테이너가 같은 자리를 쓴다).
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from src.shared.observability.trace_context import current_trace_id

_KST = ZoneInfo("Asia/Seoul")

#: 기록 객체가 늘 들고 있는 칸들 — 이것들은 `extra`로 들어온 값이 아니다.
#:
#: 가리는 이유: `extra`로 넘긴 칸만 추려 담아야 하는데, 기록 객체에는 표준 칸이 수십 개 붙어
#: 있다. 목록으로 가리지 않으면 그 전부가 줄에 실려 **한 줄이 읽을 수 없게** 커진다.
_STANDARD_FIELDS = frozenset(logging.LogRecord("", 0, "", 0, "", None, None).__dict__) | {
    "message",
    "asctime",
    "taskName",
}


class JsonFormatter(logging.Formatter):
    """한 줄에 JSON 하나."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "at": datetime.fromtimestamp(record.created, tz=_KST).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            # **늘 적는다.** 없는 줄과 있는 줄이 섞이면 거르는 쪽이 둘을 가려야 한다.
            "trace_id": current_trace_id(),
        }
        for key, value in record.__dict__.items():
            if key not in _STANDARD_FIELDS:
                payload[key] = value
        if record.exc_info:
            # 역추적을 **한 칸에** 담는다. 줄로 흘리면 한 사건이 여러 기록으로 쪼개진다.
            payload["traceback"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)
