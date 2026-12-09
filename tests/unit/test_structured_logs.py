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

from src.shared.config import get_settings
from src.shared.observability.json_logs import JsonFormatter
from src.shared.observability.logging_setup import HUMAN_READABLE_ENV, configure_logging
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


@pytest.fixture(autouse=True)
def _restore_root_logging():
    """뿌리 로거를 원래대로 돌려놓는다.

    `configure_logging()`은 **전역**을 바꾼다(`force=True`). 돌려놓지 않으면 이 파일 뒤에 도는
    모든 시험이 여기서 세운 모양과 레벨을 물려받고, 그 영향은 시험 순서가 바뀌는 날에만
    드러난다 — 가장 찾기 어려운 부류의 실패다.
    """
    root = logging.getLogger()
    saved = (root.handlers[:], root.level)
    yield
    root.handlers[:] = saved[0]
    root.setLevel(saved[1])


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
    """깨운 쪽이 넣은 글자를 물려받는다 — 받지 않으면 알림과 이어지지 않는다."""
    configure_logging(get_settings().model_copy(update={"trace_id": "index_changes-xyz"}))

    assert current_trace_id() == "index_changes-xyz"


# ---------------------------------------------------------------------------
# 배치 진입점이 실제로 그 모양을 세우는가
# ---------------------------------------------------------------------------
#: 배치 컨테이너로 도는 진입점과, 그 `main()`을 **일을 시작하기 전에** 끝내는 인자.
#:
#: 함수를 직접 부르지 않고 진입점의 `main()`을 지나가는 이유: 전에는 이 확인이
#: `configure_logging()`을 직접 불러, 그 함수가 되는 것만 보고 **아무 배치 진입점도 그것을
#: 부르지 않는 상태**를 통과시켰다. 그 동안 배치 컨테이너의 모든 줄에는 식별자가 없었고 JSON도
#: 아니어서, 알림이 들고 온 글자로 그 기계의 로그를 거를 수 없었다.
#:
#: 인자를 **거절당하는 값**으로 주는 이유: 진짜 일을 시키면 저장소와 외부 공급자에 닿는다. 로그
#: 모양을 세우는 일이 인자를 보기 전에 끝나야 한다는 것이 이 진입점들의 약속이고, 거절되는
#: 인자를 주면 그 약속만 지나간다.
BATCH_ENTRYPOINTS = (
    ("scripts.daily_digest", ["--hours", "0"]),
    ("scripts.index_ai_search", ["--limit", "0"]),
    ("scripts.run_search_sync", ["--poll-seconds", "0"]),
    # 마케팅 쪽 둘. 빠져 있던 동안 발행 회차의 모든 줄에 식별자가 없었고, 그 회차가 바로
    # **바깥 플랫폼에 글을 올리는** 회차다.
    ("scripts.marketing.run_round", ["--lookback-days", "x"]),
    ("scripts.marketing.check_silence", ["--what-is-this"]),
)


@pytest.mark.parametrize(("module_name", "argv"), BATCH_ENTRYPOINTS)
def test_a_batch_entrypoint_sets_up_the_filterable_shape(module_name, argv, monkeypatch):
    """배치 진입점을 지나가면 그 프로세스의 줄이 거를 수 있는 모양이 되어 있어야 한다."""
    import importlib

    module = importlib.import_module(module_name)
    settings = get_settings().model_copy(update={"api_env": "prod", "trace_id": "round-abc"})
    monkeypatch.setattr(module, "get_settings", lambda: settings)

    with pytest.raises(SystemExit):
        module.main(argv)

    assert JsonFormatter in _formatters()
    assert current_trace_id() == "round-abc"


def test_the_collector_entrypoint_sets_up_the_filterable_shape(monkeypatch):
    """수집 진입점은 소스 목록만 묻는 길로 지나간다 — 저장소에 닿지 않는 유일한 길이다."""
    from scripts import run_collectors

    settings = get_settings().model_copy(update={"api_env": "prod", "trace_id": "collect-abc"})
    monkeypatch.setattr(run_collectors, "get_settings", lambda: settings)

    assert run_collectors.main(["--list"]) == 0
    assert JsonFormatter in _formatters()
    assert current_trace_id() == "collect-abc"
