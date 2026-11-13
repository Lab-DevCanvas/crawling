"""요청 식별자 둘이 **같은 줄에** 적히는지 본다.

## 왜 이 시험이 필요한가

이 서버는 요청마다 식별자를 둘 만든다. 검색 서비스가 만드는 것(`request_id`)은 성공 로그와
단계 기록과 응답 본문에 들어가고, 미들웨어가 만드는 것(`correlation_id`)은 **오류 응답과 오류
로그에만** 들어간다. 둘을 함께 적는 곳이 없으면, 사용자가 신고한 오류 식별자로 그 요청이 어느
단계에서 무엇을 했는지 찾을 수 없다 — 기록은 있는데 이을 수 없는 상태다.

둘을 잇는 것은 눈에 보이는 기능이 아니라서 조용히 끊어진다. 그래서 기계가 본다.
"""

import asyncio
import logging

from starlette.requests import Request

from src.api.middleware.correlation import UNKNOWN_CORRELATION_ID, get_correlation_id
from src.core.types.ai_search import SearchCommand
from tests.unit.test_ai_search import Backend, service

_CORRELATION = "11111111-2222-3333-4444-555555555555"


def _search_log(caplog) -> str:
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("ai_search "))
    return line


def test_the_success_log_carries_both_identifiers(caplog):
    """성공 로그에 둘이 함께 있어야 오류 식별자로 성공 경로를 되짚을 수 있다."""
    with caplog.at_level(logging.INFO, logger="taco_infocroll.api"):
        result = asyncio.run(
            service(Backend()).search(SearchCommand("추천"), correlation_id=_CORRELATION)
        )

    line = _search_log(caplog)
    assert f"request_id={result.request_id}" in line
    assert f"correlation_id={_CORRELATION}" in line


def test_a_missing_correlation_id_is_written_as_unknown(caplog):
    """부르는 쪽이 넘기지 않아도 자리를 비우지 않는다 — 빈 칸은 "없음"과 "잊음"을 섞는다."""
    with caplog.at_level(logging.INFO, logger="taco_infocroll.api"):
        asyncio.run(service(Backend()).search(SearchCommand("추천")))

    assert f"correlation_id={UNKNOWN_CORRELATION_ID}" in _search_log(caplog)


def test_the_streaming_path_passes_the_same_identifier(caplog):
    """스트리밍만 끊어지는 것이 가장 알아채기 어렵다 — 화면이 쓰는 경로가 그쪽이다."""
    from src.api.streams.ai_search import search_stream

    async def drain():
        stream = search_stream(service(Backend()), SearchCommand("추천"), _CORRELATION)
        return [chunk async for chunk in stream.body_iterator]

    with caplog.at_level(logging.INFO, logger="taco_infocroll.api"):
        events = asyncio.run(drain())

    assert any("event: result" in chunk for chunk in events)
    assert f"correlation_id={_CORRELATION}" in _search_log(caplog)


def test_reading_the_identifier_without_the_middleware_does_not_fail():
    """미들웨어를 거치지 않는 호출(시험·내부 호출)에서도 읽기가 터지지 않아야 한다."""
    request = Request({"type": "http", "method": "POST", "path": "/ai/search", "headers": []})

    assert get_correlation_id(request) == UNKNOWN_CORRELATION_ID
