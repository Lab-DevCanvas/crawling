"""정해진 시각에 도는 회차가 **돌았는지**를 바깥 감시(Sentry Crons)에 알린다.

## 왜 바깥에 알리는가

회차가 실패하면 실패 알림이 간다. 그런데 **회차가 아예 깨어나지 않으면**(스케줄러가 멈췄다, 기계가
꺼졌다, DAG가 멈춤 상태로 올라왔다) 실패도 없으므로 아무 알림도 가지 않는다. 그 침묵을 우리 기계가
알아챌 수는 없다 — 알아채야 할 그 기계가 멈춘 것이기 때문이다. 그래서 "언제 돌아야 하는가"를 바깥이
들고 있다가, 그 시각에 소식이 없으면 바깥이 알린다.

## 무엇을 보내는가

회차마다 두 번: 시작할 때 `in_progress`, 끝날 때 성공이면 `ok`, 실패면 `error`. 두 소식은 회차 이름에서
만든 같은 식별자를 달아 한 회차로 묶인다. 끝만 보내면 "제때 시작했는가"를 끝난 시각으로 재게 되어, 오래
걸린 정상 회차가 빠진 회차로 기록되고 끝나지 않는 회차는 아무도 모른다.

함께 **언제 돌아야 하는지**(크론 표현, 시간대, 시작이 늦어도 되는 분, 최대 실행 분)를 실어 보낸다.
감시를 손으로 만들지 않아도 첫 소식이 감시를 만들고, 스케줄을 바꾸면 다음 소식이 감시를 고친다.
그래서 스케줄의 단일 출처는 DAG에 남는다.

## 실패가 회차를 실패시키지 않는다

알림과 같은 이유다(`notifications.py` 머리말). 이 모듈도 표준 라이브러리만 쓴다 — 오케스트레이터
환경에는 저장소의 의존성이 없다.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Any, Final

from scripts.orchestration.error_events import parse_dsn

#: 소식을 보내는 데 쓰는 제한 시간(초). 회차 끝에서 오래 매달리지 않는다.
TIMEOUT_SECONDS: Final = 10


class CheckIn(Enum):
    """회차가 어디까지 왔는가."""

    STARTED = "in_progress"
    OK = "ok"
    ERROR = "error"


@dataclass(frozen=True)
class Schedule:
    """감시가 알아야 하는 "언제 돌아야 하는가"."""

    #: 다섯 칸 크론 표현 — DAG의 스케줄 값을 그대로 넘긴다.
    crontab: str
    #: 크론 표현을 읽을 시간대.
    timezone: str = "UTC"
    #: 시작 소식이 이만큼 늦어도 빠진 것으로 보지 않는다(분).
    checkin_margin: int = 30
    #: 이보다 오래 돌면 실패로 본다(분).
    max_runtime: int = 300


@dataclass(frozen=True)
class CronTarget:
    """보낼 곳 — 오류 추적과 **같은 주소(DSN)**에서 만든다. 주소가 비면 꺼진 것이다."""

    dsn: str
    environment: str = "production"

    @property
    def enabled(self) -> bool:
        return bool(self.dsn.strip())

    def url(self, monitor_slug: str, query: Mapping[str, str] | None = None) -> str:
        """`https://<키>@<수신 호스트>/<프로젝트>` → 그 감시의 소식 주소. 모양이 틀리면 빈 글자."""
        where = parse_dsn(self.dsn)
        if where is None:
            return ""
        slug = urllib.parse.quote(monitor_slug, safe="")
        address = f"{where.origin}/api/{where.project}/cron/{slug}/{where.key}/"
        return f"{address}?{urllib.parse.urlencode(query)}" if query else address


def round_check_in_id(run_id: str) -> str:
    """회차 이름에서 만든 식별자. 시작과 끝이 다른 프로세스에서 나가도 같은 값이 된다."""
    return uuid.uuid5(uuid.NAMESPACE_URL, run_id).hex if run_id else ""


def payload(
    status: CheckIn, schedule: Schedule, *, environment: str, check_in_id: str = ""
) -> dict[str, object]:
    """보낼 몸통 — 상태와 함께 감시 설정을 싣는다(첫 소식이 감시를 만든다)."""
    return {
        "status": status.value,
        "environment": environment,
        **({"check_in_id": check_in_id} if check_in_id else {}),
        "monitor_config": {
            "schedule": {"type": "crontab", "value": schedule.crontab},
            "timezone": schedule.timezone,
            "checkin_margin": schedule.checkin_margin,
            "max_runtime": schedule.max_runtime,
        },
    }


def check_in(
    target: CronTarget,
    monitor_slug: str,
    status: CheckIn,
    schedule: Schedule,
    *,
    check_in_id: str = "",
) -> bool:
    """소식 하나를 보낸다. 보냈으면 참. **예외를 올리지 않는다.**"""
    # 식별자는 주소의 질의로 받는 것이 수신 쪽 문서의 방식이다. 몸통에는 감시 설정이 실린다.
    query = {
        "check_in_id": check_in_id,
        "status": status.value,
        "environment": target.environment,
    }
    url = target.url(monitor_slug, query if check_in_id else None) if target.enabled else ""
    if not url:
        return False
    body = json.dumps(
        payload(status, schedule, environment=target.environment, check_in_id=check_in_id)
    ).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": "taco-cron-monitor/1.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310 - 주소는 설정의 DSN에서 만든다
            return 200 <= response.status < 300
    except (urllib.error.URLError, OSError, ValueError):
        return False


def _run_id(context: object) -> str:
    """콜백이 받은 문맥에서 회차 이름. 없으면 빈 글자이고, 그러면 식별자 없이 보낸다."""
    if not isinstance(context, Mapping):
        return ""
    return str(context.get("run_id") or getattr(context.get("dag_run"), "run_id", "") or "")


def dag_callbacks(
    target: CronTarget, monitor_slug: str, schedule: Schedule, logger: Any = None
) -> tuple[Callable[[object], None], Callable[[object], None], Callable[[object], None]]:
    """회차의 시작·성공·실패에 부를 세 콜백을 만든다.

    끝의 둘은 DAG 단위로 건다. 작업 단위로 걸면 작업 하나의 재시도·실패가 회차 전체의 결과처럼 보인다.
    시작은 DAG에 거는 자리가 없어 **첫 작업의 실행 콜백**에 건다. 그 작업이 다시 돌아도 식별자가 같아
    회차가 둘로 세어지지 않는다.
    """

    def _send(status: CheckIn) -> Callable[[object], None]:
        def callback(context: object) -> None:
            sent = check_in(
                target,
                monitor_slug,
                status,
                schedule,
                check_in_id=round_check_in_id(_run_id(context)),
            )
            if logger is not None:
                logger.info("정기 감시 소식(%s, %s): %s", monitor_slug, status.value, sent)

        return callback

    return _send(CheckIn.STARTED), _send(CheckIn.OK), _send(CheckIn.ERROR)
