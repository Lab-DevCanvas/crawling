"""요청 하나의 **경계**를 감사 기록으로 남긴다.

## 왜 경계를 남기는가

실패만 남기면 "어디까지 정상이었나"를 알 수 없다. 요청이 들어오기는 했는가, 들어와서 얼마나
걸렸는가, 끝났는가 — 이 셋이 없으면 "응답이 없다"는 제보를 받았을 때 **요청이 서버에 닿지
않은 것**과 **닿았지만 끝나지 않은 것**을 가릴 수 없다. 두 경우에 손 쓸 곳이 전혀 다르다.

## 왜 미들웨어 폴더가 아니라 서비스인가

미들웨어 계층은 "모든 요청이 지나가는 설비"라서 도메인을 모르게 묶어 두었다
(`scripts/checks/layer_imports.py`). 감사 기록은 도메인 개념(`src/core/types/audit_event.py`)을
다루므로 그 규칙에 맞지 않는다. 규칙에 구멍을 내는 대신 **판단을 이 계층에 두고, 요청 흐름에
끼우는 일은 조립 지점이 한다**(`src/api/main.py`).

## 조용한 경로

health 점검과 그 비슷한 것들은 외부 감시가 **분 단위로** 두드린다. 그것까지 남기면 기록의
대부분이 그 두드림이 되고, 사람이 찾는 사건이 그 사이에 묻힌다. 그래서 목록으로 가린다 —
가리는 경로가 늘어나면 그 사실이 이 목록에 보인다(조건을 코드에 흩어 두면 보이지 않는다).
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from src.core.ports.audit_repository import AuditRepositoryPort
from src.core.types.audit_event import AuditEvent, AuditKind, AuditOutcome
from src.shared.observability.trace_context import set_trace_id

_KST = ZoneInfo("Asia/Seoul")

logger = logging.getLogger("taco_infocroll.api.audit")

#: 감사 기록에 남기지 않는 경로. 외부 감시가 분 단위로 두드리는 것들이다.
#:
#: **실제 경로를 그대로 적는다.** 비교가 정확히 일치이므로 머리만 적은 값(`/metrics`)은 아무것도
#: 가리지 않고, 그 사실은 원장이 그 두드림으로 채워질 때가 되어서야 드러난다 — 실제로 지표
#: 경로는 `/metrics/summary`인데 목록에는 `/metrics`가 적혀 있었다.
QUIET_PATHS: tuple[str, ...] = (
    "/health",
    "/favicon.ico",
    "/metrics/summary",
    "/openapi.json",
)

#: 실패로 보는 응답 코드의 하한. 400대는 부르는 쪽의 잘못이라 **실패로 적지 않는다** —
#: 그렇게 두면 잘못된 요청 하나가 하루 요약을 빨갛게 만들고, 그 빨간불이 뜻을 잃는다.
SERVER_ERROR = 500


def _trace_id_of(request: Any) -> str:
    """이 요청의 식별자. 상관관계 미들웨어가 이미 넣었으면 **그것을 쓴다.**

    새로 만들지 않는 이유: 식별자가 둘이 되면 알림에 적힌 글자와 감사 기록의 글자가 달라지고,
    그러면 그 글자로 찾을 수 있는 것이 반쪽이 된다. 미들웨어가 돌지 않은 경로(시험에서 요청
    객체를 직접 만드는 길)에서만 만든다.
    """
    existing = getattr(request.state, "correlation_id", "")
    if existing:
        return str(existing)
    made = str(uuid.uuid4())
    request.state.correlation_id = made
    return made


async def audit_requests(request: Any, call_next: Callable[[Any], Awaitable[Any]]) -> Any:
    """요청 경계를 남긴다 — 원장은 **앱 상태에서** 꺼낸다.

    상태에서 꺼내는 이유: 이 흐름 함수는 앱을 만들 때 끼워지고, 그때는 저장소 연결이 아직
    없다(기동 수명에서 만든다). 끼울 때 원장을 받으면 모듈을 불러오는 것만으로 저장소 연결이
    생기고, 그러면 저장소가 없는 환경에서 **앱을 import하는 것조차** 실패한다.

    원장이 없으면(시험·로컬) **식별자만 세우고 그냥 통과시킨다** — 기록할 곳이 없다는 이유로
    요청을 막으면, 기록은 일을 설명하는 수단이지 일 자체가 아니라는 원칙이 깨진다.
    """
    trace_id = _trace_id_of(request)
    # 로그 한 줄마다 이 글자가 찍힌다 — 알림이 들고 온 식별자로 그 사건의 줄만 꺼낸다.
    set_trace_id(trace_id)
    repository = getattr(request.app.state, "audit", None)
    machine = str(getattr(request.app.state, "machine_role", "") or "")
    path = request.url.path
    if repository is None or path in QUIET_PATHS:
        return await call_next(request)
    started = time.perf_counter()
    action = f"{request.method} {path}"
    try:
        response = await call_next(request)
    except BaseException:
        # **터진 요청도 끝났다고 적는다.** 적지 않으면 그 요청은 "시작했고 끝나지 않은"
        # 모양으로 남고, 그 모양은 서버가 멈춘 것과 구별되지 않는다.
        _record(
            repository, trace_id, action, AuditOutcome.FAILED, started, machine, {"raised": True}
        )
        raise
    outcome = AuditOutcome.FAILED if response.status_code >= SERVER_ERROR else AuditOutcome.OK
    _record(
        repository,
        trace_id,
        action,
        outcome,
        started,
        machine,
        {"status": response.status_code},
    )
    return response


def _record(
    repository: AuditRepositoryPort,
    trace_id: str,
    action: str,
    outcome: AuditOutcome,
    started: float,
    machine: str,
    detail: dict[str, object],
) -> None:
    """한 건을 남긴다 — **어떤 실패도 요청으로 새지 않게.**

    구현이 예외를 삼키기로 약속했지만(`src/core/ports/audit_repository.py`), 여기서 한 번 더
    막는다: 약속을 어기는 구현이 들어오면 그 실패가 **사용자 응답**으로 나간다. 기록 때문에
    멀쩡한 기능이 죽는 쪽이 가장 나쁜 결과다.
    """
    try:
        repository.record(
            AuditEvent(
                at=datetime.now(_KST),
                trace_id=trace_id,
                kind=AuditKind.REQUEST,
                action=action,
                outcome=outcome,
                machine=machine,
                duration_ms=int((time.perf_counter() - started) * 1000),
                detail=detail,
            )
        )
    except Exception as error:  # noqa: BLE001 - 기록 실패가 요청을 깨뜨리지 않는다
        logger.warning("감사 기록을 남기지 못했다: %s (%s)", action, error)
