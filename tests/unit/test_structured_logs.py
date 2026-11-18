"""기계 안의 로그가 **거를 수 있는 모양**인지.

## 왜 이 확인이 필요한가

알림이 들고 온 추적 식별자로 그 사건의 줄만 꺼내는 것이 이 체계의 알맹이다. 그 꺼내기는 로그가
기계가 읽는 모양일 때만 성립한다 — 사람이 읽는 줄에서는 글자 맞추기가 되고, 글 모양이 바뀌는 날
조용히 빗나간다.

그리고 이 모양은 **운영에서만 쓴다**(로컬은 사람이 읽는 줄이다). 그래서 시험이 보지 않으면
아무도 보지 않는 코드가 되고, 깨진 사실은 그 기계의 로그를 거르려는 순간에야 드러난다.
"""

from __future__ import annotations

import json
import logging

import pytest

from src.api.logging_setup import HUMAN_READABLE_ENV, configure_logging
from src.shared.config import get_settings
from src.shared.observability.json_logs import JsonFormatter
from src.shared.observability.trace_context import (
    UNKNOWN_TRACE_ID,
    current_trace_id,
    set_trace_id,
)


def _record(message: str = "색인 회차 시작", **extra) -> logging.LogRecord:
    record = logging.LogRecord(
        name="taco_infocroll.api.search",
        level=logging.INFO,
        pathname="x.py",
        lineno=1,
        msg=message,
        args=None,
        exc_info=None,
    )
    for key, value in extra.items():
        setattr(record, key, value)
    return record


@pytest.fixture(autouse=True)
def _clean_trace():
    set_trace_id(UNKNOWN_TRACE_ID)
    yield
    set_trace_id(UNKNOWN_TRACE_ID)


def test_a_line_is_one_json_object():
    """여러 줄로 적으면 기계의 로그 수집이 **한 사건을 여러 기록으로 쪼갠다.**"""
    formatted = JsonFormatter().format(_record())

    assert "\n" not in formatted
    parsed = json.loads(formatted)
    assert parsed["message"] == "색인 회차 시작"
    assert parsed["level"] == "INFO"
    assert parsed["logger"] == "taco_infocroll.api.search"
    assert parsed["at"].startswith("20"), "시각을 적지 않았다"


def test_the_handle_is_always_written():
    """있는 줄과 없는 줄이 섞이면 거르는 쪽이 둘을 가려야 한다."""
    set_trace_id("index_changes-abc")

    assert json.loads(JsonFormatter().format(_record()))["trace_id"] == "index_changes-abc"
    set_trace_id("")
    assert json.loads(JsonFormatter().format(_record()))["trace_id"] == UNKNOWN_TRACE_ID


def test_extra_fields_come_through_but_the_standard_ones_do_not():
    """표준 칸까지 실으면 한 줄이 **읽을 수 없게** 커진다."""
    parsed = json.loads(JsonFormatter().format(_record(source="youthcenter", rows=42)))

    assert parsed["source"] == "youthcenter"
    assert parsed["rows"] == 42
    assert "pathname" not in parsed and "msecs" not in parsed


def test_a_traceback_goes_into_one_field():
    """줄로 흘리면 역추적이 흩어져, 그 사건의 줄만 꺼낸 결과가 반쪽이 된다."""
    try:
        raise ValueError("모양 불일치")
    except ValueError:
        record = _record()
        import sys

        record.exc_info = sys.exc_info()

    parsed = json.loads(JsonFormatter().format(record))

    assert "Traceback" in parsed["traceback"]
    assert "ValueError: 모양 불일치" in parsed["traceback"]
    assert "\n" in parsed["traceback"], "역추적이 한 칸에 담기지 않았다"


def test_a_value_that_json_cannot_hold_does_not_lose_the_line():
    """담을 수 없는 값 하나 때문에 줄이 통째로 사라지면, 그 사건이 기록에서 없어진다."""
    parsed = json.loads(JsonFormatter().format(_record(thing=object())))

    assert parsed["message"]


# ---------------------------------------------------------------------------
# 어느 환경에서 어떤 모양을 쓰는가
# ---------------------------------------------------------------------------
def _formatters() -> list[type[logging.Formatter]]:
    return [type(handler.formatter) for handler in logging.getLogger().handlers]


def test_the_machine_gets_the_filterable_shape():
    configure_logging(get_settings().model_copy(update={"api_env": "prod"}))

    assert JsonFormatter in _formatters()


def test_the_local_shell_keeps_the_human_shape():
    """사람이 보면서 고치는 환경에서 JSON은 읽기 나쁘다 — 거르는 일이 필요한 곳은 기계 안이다."""
    configure_logging(get_settings().model_copy(update={"api_env": HUMAN_READABLE_ENV}))

    assert JsonFormatter not in _formatters()


def test_the_process_adopts_the_handle_it_inherited():
    """배치 컨테이너는 깨운 쪽이 넣은 글자를 물려받는다 — 받지 않으면 알림과 이어지지 않는다."""
    configure_logging(get_settings().model_copy(update={"trace_id": "index_changes-xyz"}))

    assert current_trace_id() == "index_changes-xyz"
