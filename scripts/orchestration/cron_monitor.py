"""정해진 시각에 도는 회차가 **돌았는지**를 바깥 감시(Sentry Crons)에 알린다.

## 왜 바깥에 알리는가

회차가 실패하면 실패 알림이 간다. 그런데 **회차가 아예 깨어나지 않으면**(스케줄러가 멈췄다, 기계가
꺼졌다, DAG가 멈춤 상태로 올라왔다) 실패도 없으므로 아무 알림도 가지 않는다. 그 침묵을 우리 기계가
알아챌 수는 없다 — 알아채야 할 그 기계가 멈춘 것이기 때문이다. 그래서 "언제 돌아야 하는가"를 바깥이
들고 있다가, 그 시각에 소식이 없으면 바깥이 알린다.

## 무엇을 보내는가

회차가 끝날 때 한 번: 성공이면 `ok`, 실패면 `error`. 함께 **언제 돌아야 하는지**(크론 표현, 시간대,
늦어도 되는 분, 최대 실행 분)를 실어 보낸다 — 감시를 손으로 만들지 않아도 첫 소식이 감시를 만들고,
스케줄을 바꾸면 다음 소식이 감시를 고친다. 그래서 스케줄의 단일 출처는 DAG에 남는다.

## 실패가 회차를 실패시키지 않는다

알림과 같은 이유다(`notifications.py` 머리말). 이 모듈도 표준 라이브러리만 쓴다 — 오케스트레이터
환경에는 저장소의 의존성이 없다.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from enum import Enum
from typing import Final

#: 소식을 보내는 데 쓰는 제한 시간(초). 회차 끝에서 오래 매달리지 않는다.
TIMEOUT_SECONDS: Final = 10


class CheckIn(Enum):
    """회차가 어떻게 끝났는가."""

    OK = "ok"
    ERROR = "error"


@dataclass(frozen=True)
class Schedule:
    """감시가 알아야 하는 "언제 돌아야 하는가"."""

    #: 다섯 칸 크론 표현 — DAG의 스케줄 값을 그대로 넘긴다.
    crontab: str
    #: 크론 표현을 읽을 시간대.
    timezone: str = "UTC"
    #: 이만큼 늦어도 빠진 것으로 보지 않는다(분).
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

    def url(self, monitor_slug: str) -> str:
        """`https://<키>@<수신 호스트>/<프로젝트>` → 그 감시의 소식 주소. 모양이 틀리면 빈 글자."""
        parts = urllib.parse.urlsplit(self.dsn.strip())
        project = parts.path.strip("/")
        key = parts.username or ""
        if not (parts.scheme and parts.hostname and project.isdigit() and key):
            return ""
        host = parts.hostname + (f":{parts.port}" if parts.port else "")
        slug = urllib.parse.quote(monitor_slug, safe="")
        return f"{parts.scheme}://{host}/api/{project}/cron/{slug}/{key}/"


def payload(status: CheckIn, schedule: Schedule, *, environment: str) -> dict[str, object]:
    """보낼 몸통 — 상태와 함께 감시 설정을 싣는다(첫 소식이 감시를 만든다)."""
    return {
        "status": status.value,
        "environment": environment,
        "monitor_config": {
            "schedule": {"type": "crontab", "value": schedule.crontab},
            "timezone": schedule.timezone,
            "checkin_margin": schedule.checkin_margin,
            "max_runtime": schedule.max_runtime,
        },
    }


def check_in(target: CronTarget, monitor_slug: str, status: CheckIn, schedule: Schedule) -> bool:
    """소식 하나를 보낸다. 보냈으면 참. **예외를 올리지 않는다.**"""
    url = target.url(monitor_slug) if target.enabled else ""
    if not url:
        return False
    body = json.dumps(payload(status, schedule, environment=target.environment)).encode("utf-8")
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


def dag_callbacks(target: CronTarget, monitor_slug: str, schedule: Schedule, logger=None):
    """DAG 회차가 끝날 때 부를 두 콜백(성공, 실패)을 만든다.

    DAG 단위로 거는 이유: 작업 단위로 걸면 작업 하나의 재시도·실패가 회차 전체의 결과처럼 보인다.
    감시가 알고 싶은 것은 "그 시각의 회차가 끝났는가"다.
    """

    def _send(status: CheckIn):
        def callback(_context: object) -> None:
            sent = check_in(target, monitor_slug, status, schedule)
            if logger is not None:
                logger.info("정기 감시 소식(%s, %s): %s", monitor_slug, status.value, sent)

        return callback

    return _send(CheckIn.OK), _send(CheckIn.ERROR)
