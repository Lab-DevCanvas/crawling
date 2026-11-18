"""배치 회차의 **경계**를 감사 원장에 남긴다 — 컨테이너 안에서 도는 쪽.

## 왜 컨테이너 안인가

오케스트레이터는 이 저장소의 의존성을 쓸 수 없어 원장에 직접 쓸 수 없다
(`requirements-airflow.txt`). 실제 일은 전부 컨테이너 안에서 돌고, 그 안에서는 저장소 코드를
쓸 수 있다 — 이미 수집 이력을 그렇게 남긴다(`scripts/record_pipeline_run.py`).

그래서 회차의 시작과 끝을 **일하는 쪽**이 적는다. 깨우는 쪽이 적으면 "깨웠다"만 남고, 그
컨테이너가 떠오르지도 못한 경우와 떠서 일하다 죽은 경우가 같은 모양이 된다.

## 왜 시작도 적는가

끝만 적으면 **끝나지 않은 회차가 기록에 아예 없다.** 그것이 가장 나쁜 실패다 — 프로세스가
메모리 상한에 걸려 죽거나 기계가 재부팅되면 끝을 적을 기회가 없고, 그러면 기록에는 "그 회차가
없었던 것"으로 남는다. 시작을 먼저 적어 두면 끝이 없는 회차가 **눈에 보인다.**

## 실패해도 일을 막지 않는다

기록은 일을 설명하는 수단이고 일 자체가 아니다. 원장이 죽었다고 색인을 멈추면 고칠 곳이 아닌
곳이 멈춘다. 그래서 어떤 실패도 삼키되 **글로 남긴다**.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from zoneinfo import ZoneInfo

from src.core.types.audit_event import AuditEvent, AuditKind, AuditOutcome
from src.infra.db import get_db
from src.infra.repositories.audit_repository import AuditRepository
from src.shared.config import get_settings
from src.shared.observability.trace_context import current_trace_id, set_trace_id

_KST = ZoneInfo("Asia/Seoul")

logger = logging.getLogger("taco_infocroll.audit")


def adopt_inherited_trace() -> str:
    """깨운 쪽이 넣은 식별자를 이 프로세스의 것으로 삼는다.

    없으면 비워 둔 채로 둔다 — 없는 값을 만들어 넣으면 **깨운 쪽의 알림과 다른 글자**가 되고,
    그러면 그 글자로 찾을 수 있는 것이 반쪽이 된다. 비어 있다는 사실이 보이는 쪽이 낫다.
    """
    inherited = get_settings().trace_id
    if inherited:
        set_trace_id(inherited)
    return current_trace_id()


@contextmanager
def audited_round(action: str, *, kind: AuditKind = AuditKind.ROUND) -> Iterator[dict[str, object]]:
    """회차 하나의 시작과 끝을 남긴다. 넘겨주는 표에 수치를 담으면 끝 기록에 함께 들어간다.

    표를 넘겨주는 이유: 끝 기록에 "몇 건을 했는가"가 없으면 하루 요약이 회차 수만 셀 수 있다 —
    "스무 회차가 성공했다"는 큐가 비어 있었다는 뜻일 수도, 쉼 없이 일했다는 뜻일 수도 있다.
    """
    settings = get_settings()
    trace_id = adopt_inherited_trace()
    machine = settings.machine_role
    repository = _repository()
    detail: dict[str, object] = {}
    _write(repository, trace_id, kind, action, AuditOutcome.STARTED, machine, None, {})
    started = time.perf_counter()
    try:
        yield detail
    except BaseException as error:
        _write(
            repository,
            trace_id,
            kind,
            action,
            AuditOutcome.FAILED,
            machine,
            int((time.perf_counter() - started) * 1000),
            {**detail, "error": type(error).__name__},
        )
        raise
    _write(
        repository,
        trace_id,
        kind,
        action,
        AuditOutcome.OK,
        machine,
        int((time.perf_counter() - started) * 1000),
        detail,
    )


def _repository() -> AuditRepository | None:
    """원장 손잡이. 만들 수 없으면 `None` — **일을 막지 않는다.**"""
    try:
        return AuditRepository(get_db())
    except Exception as error:  # noqa: BLE001 - 기록 수단이 없는 것이 일을 막아선 안 된다
        logger.warning("감사 원장을 열지 못했다: %s", error)
        return None


def _write(
    repository: AuditRepository | None,
    trace_id: str,
    kind: AuditKind,
    action: str,
    outcome: AuditOutcome,
    machine: str,
    duration_ms: int | None,
    detail: dict[str, object],
) -> None:
    if repository is None:
        return
    try:
        repository.record(
            AuditEvent(
                at=datetime.now(_KST),
                trace_id=trace_id,
                kind=kind,
                action=action,
                outcome=outcome,
                machine=machine,
                duration_ms=duration_ms,
                detail=dict(detail),
            )
        )
    except Exception as error:  # noqa: BLE001 - 기록 실패가 회차를 깨뜨리지 않는다
        logger.warning("감사 기록을 남기지 못했다: %s/%s (%s)", action, outcome.value, error)
