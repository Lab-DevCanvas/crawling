"""운영 검색 한 건의 기록 — 무엇이 남고, 무엇이 남지 않고, 실패하면 어떻게 되는가.

## 왜 이 묶음이 필요한가

기록은 **아무도 보지 않아도 서비스가 정상으로 보이는** 장치다. 그래서 조용히 비어 가거나,
반대로 검색을 깨뜨리는 쪽으로 망가진다. 둘 다 기계가 본다.
"""

import asyncio
import logging

import pytest

from src.api.services.ai_search_service import AISearchService
from src.core.types.search_trace import SearchTrace
from src.shared.config.variants import OBSERVED_STAGE_ORDER
from src.shared.errors.ai_search import AISearchUnavailableError
from tests.unit.test_ai_search import Backend, service


class Recorder:
    """받은 기록만 모으는 가짜 저장 자리."""

    def __init__(self) -> None:
        self.traces: list[SearchTrace] = []

    def record(self, trace: SearchTrace) -> None:
        self.traces.append(trace)


def _search(backend: Backend | None = None, **kwargs) -> tuple[Recorder, object]:
    recorder = Recorder()
    built = service(backend or Backend(), trace=recorder, **kwargs)
    return recorder, built


def test_one_request_leaves_exactly_one_record():
    """성공 경로와 `finally`가 둘 다 부른다 — 두 번 남으면 집계가 전부 두 배가 된다."""
    recorder, built = _search()

    asyncio.run(built.search(SearchCommandFixture()))

    assert len(recorder.traces) == 1


def test_the_record_carries_both_identifiers_and_the_variant():
    """되짚기의 출발점이 셋이다: 신고된 오류 식별자, 검색 식별자, 그리고 어느 조합이었나."""
    recorder, built = _search(variant="baseline")

    result = asyncio.run(built.search(SearchCommandFixture(), correlation_id="corr-1"))
    trace = recorder.traces[0]

    assert trace.request_id == result.request_id
    assert trace.correlation_id == "corr-1"
    assert trace.variant == "baseline"
    assert trace.status == result.status
    assert trace.total_ms >= 0


def test_the_stages_follow_the_declared_pipeline_order():
    """단계 이름과 순서가 선언을 벗어나면 "어느 단계에서 잃었나"가 말이 되지 않는다."""
    recorder, built = _search()

    asyncio.run(built.search(SearchCommandFixture()))
    names = [stage.name for stage in recorder.traces[0].stages]

    assert names, "단계가 하나도 남지 않았다"
    assert names == [name for name in OBSERVED_STAGE_ORDER if name in names]
    for stage in recorder.traces[0].stages:
        # 떨어진 후보는 들어온 것에서 나간 것을 뺀 것이다 — 나간 것이 들어온 것의 부분집합이
        # 아니면 그 계산이 성립하지 않는다.
        assert set(stage.left) <= set(stage.entered) or stage.name == "retrieval"


def test_a_failed_search_is_recorded_too():
    """되짚을 값이 가장 큰 쪽이 실패한 요청이다 — 그쪽이 빠지면 기록의 쓸모가 거의 없다."""

    class Broken(Backend):
        async def retrieve(self, intent, limit):
            raise RuntimeError("검색 저장소가 흔들렸다")

    recorder, built = _search(Broken())

    with pytest.raises(AISearchUnavailableError):
        asyncio.run(built.search(SearchCommandFixture()))

    assert [t.status for t in recorder.traces] == ["failed"]


def test_a_broken_recorder_does_not_break_the_search(caplog):
    """기록은 검색의 전제가 아니다. 다만 조용히 비어 가지 않도록 실패는 로그에 남는다."""

    class Broken:
        def record(self, trace):
            raise RuntimeError("기록 자리가 흔들렸다")

    built = service(Backend(), trace=Broken())

    with caplog.at_level(logging.WARNING, logger="taco_infocroll.api"):
        result = asyncio.run(built.search(SearchCommandFixture()))

    assert result.status == "ok"
    assert any("검색 기록 실패" in r.getMessage() for r in caplog.records)


def test_without_a_recorder_no_identifier_lists_are_built():
    """기록도 평가 수집기도 없으면 후보 식별자 목록을 만들지 않는다 — 공짜가 아닌 일이다."""
    built: AISearchService = service(Backend())

    assert built.trace is None and built.stage_recorder is None
    assert built._marks([object()]) == ()  # type: ignore[list-item]


def test_concurrent_requests_do_not_mix_their_stages():
    """문맥 변수에 모으므로 동시 요청이 서로의 기록에 섞이면 안 된다."""
    recorder = Recorder()
    built = service(Backend(), trace=recorder)

    async def run_many():
        await asyncio.gather(*(built.search(SearchCommandFixture()) for _ in range(2)))

    asyncio.run(run_many())

    assert len(recorder.traces) == 2  # 동시 처리 상한이 2다
    assert len({t.request_id for t in recorder.traces}) == 2
    for trace in recorder.traces:
        names = [stage.name for stage in trace.stages]
        assert len(names) == len(set(names)), "한 요청에 같은 단계가 두 번 적혔다"


def SearchCommandFixture():
    from src.core.types.ai_search import SearchCommand

    return SearchCommand("추천")


def test_the_log_implementation_writes_one_parseable_line_without_the_question(caplog):
    """지금 담는 자리는 로그다. **질문 본문을 남기지 않는다**는 약속이 지켜지는 곳이라 기계가 본다.

    한 줄로 모으는 것도 계약이다 — 단계가 여러 줄로 흩어지면 로그가 섞이는 환경에서 요청
    하나를 되짚을 때 그 모으기가 틀릴 수 있다.
    """
    import json

    from src.infra.search_trace_log import LoggingSearchTrace

    recorder = Recorder()
    built = service(Backend(), trace=recorder, variant="baseline")
    asyncio.run(built.search(SearchCommandFixture()))

    with caplog.at_level(logging.INFO, logger="taco_infocroll.api"):
        LoggingSearchTrace().record(recorder.traces[0])

    lines = [
        r.getMessage() for r in caplog.records if r.getMessage().startswith("ai_search_trace ")
    ]
    assert len(lines) == 1
    payload = json.loads(lines[0].removeprefix("ai_search_trace "))
    assert payload["variant"] == "baseline"
    assert payload["stages"] and all(
        {"name", "entered", "left"} <= set(s) for s in payload["stages"]
    )
    assert "추천" not in lines[0], "질문 본문이 기록에 새어 나왔다"


def test_the_record_says_where_the_request_came_from():
    """평가가 **같은 조립 자리**를 쓴다 — 구별하지 않으면 실사용 집계가 전부 틀린다."""
    recorder, built = _search()
    asyncio.run(built.search(SearchCommandFixture()))

    assert recorder.traces[0].source == "operational"


def test_the_evaluation_entrypoint_marks_its_rounds(monkeypatch, fake_db):
    """조합 × 질문 수로 곱해진 기록이 사람의 검색과 섞이면 안 된다."""
    from src.api import deps
    from src.shared.config import get_settings

    monkeypatch.setenv("AI_SEARCH_ENABLED", "true")
    get_settings.cache_clear()
    service = deps.build_ai_search_service(fake_db, "baseline", trace_source="evaluation")

    assert service.trace_source == "evaluation"
    get_settings.cache_clear()


def test_the_source_reaches_the_record_not_just_the_service():
    """**속성만 보면 놓친다.** 값을 들고 있으면서 기록에 싣지 않으면 집계는 전부 운영으로 보인다.

    실제로 그 결함을 심어 봤을 때 아무 시험도 깨지지 않았다 — 조립이 값을 넘기는 것까지만
    확인하고 있었기 때문이다.
    """
    recorder = Recorder()
    built = service(Backend(), trace=recorder, trace_source="evaluation")

    asyncio.run(built.search(SearchCommandFixture()))

    assert recorder.traces[0].source == "evaluation"
