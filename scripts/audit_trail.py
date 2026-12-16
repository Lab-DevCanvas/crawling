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

from src.core.services.repair.ledger import (
    ACTOR,
    RepairRun,
    accepted,
    as_audit_detail,
)
from src.core.types.audit_event import AuditEvent, AuditKind, AuditOutcome
from src.infra.db import get_db
from src.infra.repositories.audit_repository import AuditRepository
from src.shared.config import get_settings
from src.shared.errors.repair import RepairLedgerIncomplete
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
def audited_round(
    action: str, *, kind: AuditKind = AuditKind.ROUND, actor: str = ""
) -> Iterator[dict[str, object]]:
    """회차 하나의 시작과 끝을 남긴다. 넘겨주는 표에 수치를 담으면 끝 기록에 함께 들어간다.

    표를 넘겨주는 이유: 끝 기록에 "몇 건을 했는가"가 없으면 하루 요약이 회차 수만 셀 수 있다 —
    "스무 회차가 성공했다"는 큐가 비어 있었다는 뜻일 수도, 쉼 없이 일했다는 뜻일 수도 있다.

    `actor`는 사람 요청이면 그 호출자, 기계가 스스로 한 일이면 비운다. 자동 수정 고리는 자기
    이름을 적는다 — 한 배포를 사람이 했는지 고리가 했는지는 **같은 원장에서 비교해야** 답이 나오고,
    그 비교의 유일한 수단이 이 값이다.
    """
    settings = get_settings()
    trace_id = adopt_inherited_trace()
    machine = settings.machine_role
    repository = _repository()
    detail: dict[str, object] = {}
    _write(repository, trace_id, kind, action, AuditOutcome.STARTED, machine, None, {}, actor)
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
            actor,
        )
        if isinstance(error, Exception):
            _track_crash(error, action, trace_id)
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
        actor,
    )


def _track_crash(error: Exception, action: str, trace_id: str) -> None:
    """회차를 멈춘 오류를 추적 서비스에 남긴다. 값이 없으면 아무 일도 하지 않는다.

    여기서 남기는 이유: 수집·색인·검색 동기화가 모두 이 경계 안에서 돈다. 진입점마다
    적으면 새 배치가 빠뜨린다. 소스 하나의 수집 실패처럼 회차가 스스로 처리한 실패는 여기까지 오지
    않으며 회차 보고가 알린다.

    구현을 함수 안에서 들여오는 이유: 값이 없는 회차가 그 묶음을 요구하지 않게 한다.
    """
    try:
        from src.infra.error_tracking_sentry import build_error_tracker

        tracker = build_error_tracker(get_settings(), sends_messages=True)
        if tracker is None:
            return
        tracked = tracker.capture(error, trace_id=trace_id, tags={"action": action})
        # 이 프로세스는 곧 끝난다. 기다리지 않으면 보내기 전에 사라진다.
        tracker.close()
        if tracked is not None:
            logger.error("Sentry에 회차 중단을 남겼다: %s", tracked.url or tracked.event_id)
    except Exception as failure:  # noqa: BLE001 - 추적 실패가 원래 오류를 가리지 않는다
        logger.warning("회차 중단을 추적 서비스에 남기지 못했다: %s", type(failure).__name__)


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
    actor: str = "",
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
                actor=actor,
                machine=machine,
                duration_ms=duration_ms,
                detail=dict(detail),
            )
        )
    except Exception as error:  # noqa: BLE001 - 기록 실패가 회차를 깨뜨리지 않는다
        logger.warning("감사 기록을 남기지 못했다: %s/%s (%s)", action, outcome.value, error)


@contextmanager
def audited_repair(action: str) -> Iterator[dict[str, object]]:
    """자동 수정 고리의 회차 하나를 남긴다 — 시작과 끝, 그리고 아홉 항목 전부.

    `audited_round`를 종류만 바꿔 쓰지 않고 따로 두는 이유: 이 회차는 **기록이 모자라면 성공으로
    받아들여지지 않는다**. 기록은 없어도 아무것도 실패하지 않으므로, 그 판정이 기록을 남기는
    자리와 같은 곳에 있어야 한다. 떼어 두면 바쁜 회차에서 가장 먼저 빠지는 것이 그것이다.

    쓰는 법: 표에 `RepairRun`을 `run` 키로 넣는다. 끝에 그 회차를 받아들일 수 있는지 보고,
    받아들일 수 없으면 `RepairLedgerIncomplete`를 올린다 — 끝 기록은 실패로 남는다."""
    with audited_round(action, kind=AuditKind.REPAIR, actor=ACTOR) as detail:
        yield detail
        run = detail.pop("run", None)
        if not isinstance(run, RepairRun):
            raise RepairLedgerIncomplete(
                "회차 기록(`run`)을 넘기지 않았다 — 되짚을 수 없는 회차는 성공이 아니다"
            )
        detail.update(as_audit_detail(run))
        ok, reasons = accepted(run)
        if not ok:
            raise RepairLedgerIncomplete(
                "회차를 받아들일 수 없다: " + "; ".join(reasons), details={"reasons": reasons}
            )
