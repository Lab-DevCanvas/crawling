"""실패 알림 하나를 오류 추적(Sentry)의 사건으로도 남긴다 — 표준 라이브러리만으로.

## 왜 알림과 함께 남기는가

알림은 한 번 지나가면 흘러가고, "이 고장이 언제부터 몇 번 났는가"에 답하지 못한다. 그래서 실패
알림마다 사건을 하나 남기고 **그 주소를 알림에 적는다.** API 서버의 오류는 서버가 스스로 남기지만
(`src/infra/error_tracking_sentry.py`), 오케스트레이터의 작업·기계 감시·배포 검증은 그 구현을 쓸 수
없다(저장소의 의존성이 없는 환경이다). 이 모듈이 그 자리를 채운다.

## 왜 보내는 길목 한 곳에서 부르는가

`notifications.notify()`가 실패 알림의 유일한 길목이다. 거기서 부르면 새 알림을 더한 사람이 따로
기억할 것이 없다.

## 같은 고장을 두 번 남기지 않는다

컨테이너 안에서 터진 회차는 그 안에서 이미 사건을 남기고 주소를 로그에 적는다. 그 로그가 보고에 실려
오면 **그 주소를 그대로 쓴다** — 같은 고장이 사건 둘로 갈리면 횟수도 둘로 갈린다.

보내지 못해도 예외를 올리지 않는다. 이유는 `notifications.py` 머리말과 같다.
"""

from __future__ import annotations

import json
import platform
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

#: 사건 하나를 보내는 제한 시간(초). 알림이 이것을 기다린다.
TIMEOUT_SECONDS: Final = 5
CLIENT_NAME: Final = "taco-alert-events/1.0"

#: 사건에 싣는 글의 상한. 전문은 첨부로 따로 붙는다.
MAX_VALUE: Final = 1000
MAX_LINES_TEXT: Final = 8000
MAX_ATTACHMENT: Final = 180_000

#: 추적 서비스의 사건 주소. 이 모듈과 서버의 구현이 같은 모양을 만든다.
_LINK = re.compile(r"https://sentry\.io/organizations/[\w%-]+/issues/\?query=id%3A[0-9a-f]{32}")
_FRAME = re.compile(r'^\s*File "(?P<file>[^"]+)", line (?P<line>\d+), in (?P<name>.+)$')
_RAISED = re.compile(
    r"^(?P<type>(?:[A-Za-z_]\w*\.)*[A-Z]\w*(?:Error|Exception|Exit|Interrupt|Timeout|Warning|Failed))"
    r"(?::\s*(?P<value>.*))?$"
)
_TRACEBACK_HEAD: Final = "Traceback (most recent call last)"


@dataclass(frozen=True)
class DsnParts:
    """주소(DSN)에서 꺼낸 조각."""

    origin: str
    project: str
    key: str


def parse_dsn(dsn: str) -> DsnParts | None:
    """`https://<키>@<수신 호스트>/<프로젝트>`를 가른다. 모양이 틀리면 `None`."""
    parts = urllib.parse.urlsplit(dsn.strip())
    project, key = parts.path.strip("/"), parts.username or ""
    if not (parts.scheme and parts.hostname and project.isdigit() and key):
        return None
    port = f":{parts.port}" if parts.port else ""
    return DsnParts(f"{parts.scheme}://{parts.hostname}{port}", project, key)


#: 기계마다 다르게 적힌 환경 이름을 하나로 모은다. 갈리면 같은 운영 환경이 화면에서 둘로 보인다.
_ENVIRONMENT_NAMES: Final = {"prod": "production", "": "production"}


def environment_name(raw: str) -> str:
    name = raw.strip().lower()
    return _ENVIRONMENT_NAMES.get(name, name)


@dataclass(frozen=True)
class ErrorEvents:
    """사건을 남길 곳. 주소(DSN)가 비면 꺼진 것이다."""

    dsn: str = ""
    org_slug: str = ""
    environment: str = "production"
    release: str = ""

    @classmethod
    def of(cls, source: object) -> ErrorEvents:
        """설정 묶음에서. 이름으로 꺼내는 이유는 `LinkBases.of`와 같다."""
        return cls(
            dsn=str(getattr(source, "sentry_dsn", "") or ""),
            org_slug=str(getattr(source, "sentry_org_slug", "") or ""),
            environment=environment_name(str(getattr(source, "api_env", "") or "")),
            release=str(getattr(source, "build_revision", "") or ""),
        )

    @classmethod
    def from_mapping(cls, values: Mapping[str, str]) -> ErrorEvents:
        return cls(
            dsn=values.get("SENTRY_DSN", ""),
            org_slug=values.get("SENTRY_ORG_SLUG", ""),
            environment=environment_name(values.get("API_ENV", "")),
            release=values.get("BUILD_REVISION", ""),
        )

    def link(self, event_id: str) -> str:
        """그 사건을 여는 주소. 조직 이름이 비면 빈 글자."""
        slug = urllib.parse.quote(self.org_slug.strip(), safe="")
        return (
            f"https://sentry.io/organizations/{slug}/issues/?query=id%3A{event_id}" if slug else ""
        )


def known_link(texts: Sequence[str]) -> str:
    """이미 남은 사건의 주소가 글에 있으면 그 주소. 여럿이면 마지막 것(가장 나중의 고장)."""
    found = [link for text in texts for link in _LINK.findall(text)]
    return found[-1] if found else ""


def _last_traceback(text: str) -> tuple[list[dict[str, object]], str, str]:
    """글에 실린 **마지막** 역추적의 칸들과 예외의 종류·메시지. 없으면 빈 값.

    글에서 읽는 이유: 원격 기계에서 터진 예외는 객체로 오지 않고 출력으로만 온다.
    """
    if _TRACEBACK_HEAD not in text:
        return [], "", ""
    lines = text[text.rfind(_TRACEBACK_HEAD) :].splitlines()[1:]
    frames: list[dict[str, object]] = []
    for index, line in enumerate(lines):
        if found := _FRAME.match(line):
            path = found["file"].replace("\\", "/")
            following = lines[index + 1].strip() if index + 1 < len(lines) else ""
            frames.append(
                {
                    "filename": path.split("/crawling/")[-1].removeprefix("/app/"),
                    "abs_path": path,
                    "lineno": int(found["line"]),
                    "function": found["name"].strip(),
                    "in_app": "site-packages" not in path and "/lib/python" not in path,
                    **({"context_line": following} if following else {}),
                }
            )
        elif frames and (raised := _RAISED.match(line.strip())) and not line.startswith("  "):
            return frames, raised["type"], (raised["value"] or "")
    return frames, "", ""


def _steady(title: str) -> str:
    """제목에서 날짜·횟수처럼 매번 바뀌는 숫자를 뺀다. 두면 같은 고장이 날마다 새 고장으로 갈린다."""
    return re.sub(r"\d[\d\-:./]*", "#", title)


def build_event(
    events: ErrorEvents,
    title: str,
    lines: Sequence[str],
    *,
    full: str = "",
    trace_id: str = "",
    signature: str = "",
    now: float | None = None,
) -> dict[str, object]:
    """사건 하나의 몸통. **이미 가린 글을 받는다** — 가리는 일은 알림과 한 번만 한다."""
    frames, kind, value = _last_traceback(full)
    reason = next((one.strip() for one in lines if one.strip()), title)
    exception: dict[str, object] = {
        "type": kind or title,
        "value": (value or reason)[:MAX_VALUE],
        "mechanism": {"type": "alert", "handled": True},
    }
    if frames:
        exception["stacktrace"] = {"frames": frames}
    trace = uuid.uuid5(uuid.NAMESPACE_URL, trace_id) if trace_id else uuid.uuid4()
    return {
        "event_id": uuid.uuid4().hex,
        "timestamp": time.time() if now is None else now,
        "platform": "python",
        "level": "error",
        "logger": "alert",
        "environment": events.environment,
        "server_name": platform.node() or "unknown",
        **({"release": events.release} if events.release else {}),
        # 목록에서 제목 아래에 보이는 자리다. 예외 이름만으로는 어느 작업인지 알 수 없다.
        "transaction": title,
        "tags": {"source": "alert", **({"trace_id": trace_id} if trace_id else {})},
        # 같은 고장끼리 묶는 열쇠. 알림의 지문과 같은 값이라 알림의 횟수와 화면의 횟수가 같은 것을 센다.
        "fingerprint": [_steady(title), signature] if signature else [_steady(title)],
        "exception": {"values": [exception]},
        "contexts": {
            "trace": {"trace_id": trace.hex, "span_id": uuid.uuid4().hex[:16]},
            "alert": {"title": title, "body": "\n".join(lines)[:MAX_LINES_TEXT]},
        },
    }


def _envelope(event: Mapping[str, object], files: Sequence[tuple[str, str]]) -> bytes:
    """사건과 첨부를 한 봉투에 담는다(머리말 한 줄, 그 뒤로 항목마다 머리말과 내용)."""
    parts = [
        json.dumps({"event_id": event["event_id"]}).encode(),
        json.dumps({"type": "event"}).encode(),
        json.dumps(event, ensure_ascii=False).encode(),
    ]
    for name, text in files:
        body = text.encode("utf-8")[:MAX_ATTACHMENT]
        head = {
            "type": "attachment",
            "length": len(body),
            "filename": name,
            "content_type": "text/plain",
        }
        parts += [json.dumps(head).encode(), body]
    return b"\n".join(parts) + b"\n"


def record(
    events: ErrorEvents,
    title: str,
    lines: Sequence[str],
    *,
    files: Sequence[tuple[str, str]] = (),
    trace_id: str = "",
    signature: str = "",
) -> str:
    """사건을 남기고 **알림에 적을 한 줄**을 돌려준다. 남기지 못했으면 빈 글자.

    이미 남은 사건의 주소가 보고에 있으면 새로 남기지 않고 그 주소를 돌려준다. 본문이 이미 그 주소를
    적었으면 줄을 더하지 않는다.
    """
    if known_link(lines):
        return ""
    if known := known_link([text for _, text in files]):
        return f"Sentry: {known}"
    where = parse_dsn(events.dsn) if events.dsn.strip() else None
    if where is None:
        return ""
    event = build_event(
        events,
        title,
        lines,
        full="\n".join(text for _, text in files),
        trace_id=trace_id,
        signature=signature,
    )
    request = urllib.request.Request(  # noqa: S310 - 주소는 설정의 DSN에서 만든다
        f"{where.origin}/api/{where.project}/envelope/",
        data=_envelope(event, files),
        headers={
            "Content-Type": "application/x-sentry-envelope",
            "User-Agent": CLIENT_NAME,
            "X-Sentry-Auth": (
                f"Sentry sentry_version=7, sentry_client={CLIENT_NAME}, sentry_key={where.key}"
            ),
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS):  # noqa: S310
            pass
    except (urllib.error.URLError, OSError, ValueError):
        return ""
    event_id = str(event["event_id"])
    link = events.link(event_id)
    return f"Sentry: {link}" if link else f"Sentry 사건: {event_id}"
