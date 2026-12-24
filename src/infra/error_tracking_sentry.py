"""`ErrorTrackerPort`의 구현 — Sentry.

## 자동 수집을 전부 끈다

SDK의 기본값은 프레임워크·로그·HTTP 호출에 통합을 켜 오류와 요청 정보를 모은다. 그러면 오류
하나가 두 번(핸들러와 로그) 남고, 요청 본문과 질의 문자열이 우리가 고르지 않은 경로로 나간다. 그래서
통합을 하나도 켜지 않고, 중앙 핸들러가 건넨 예외만 보낸다.

## 내보내는 것을 고른다

`before_send`는 지울 것을 찾는 대신 **남길 칸만 옮긴다.** 지우는 방식은 SDK가 새 칸을 더한 날 그
칸을 그대로 내보낸다. 요청(본문·쿠키·헤더·질의 문자열)과 지역 변수는 남길 칸에 없다. 우리가 따로 건넨
것(지나온 길, 요청·오류의 세부)은 SDK의 칸이 아니라 힌트로 넘겨 섞이지 않게 한다.

나가는 글은 전부 `_readable()`을 지난다: 서버의 비밀값과 개인을 특정하는 번호를 가리고, 검증 오류와
질의 오류가 메시지에 붙이는 **입력값 자리**를 비운다. 메시지를 통째로 빼지 않는 이유는, 빼면 사건의
제목이 전부 같아져 무엇이 났는지 목록에서 읽을 수 없기 때문이다.

## 요청의 걸린 시간도 같은 길로 보낸다

성능 추적(`RequestTracerPort`)도 이 클래스가 한다. SDK의 자동 계측을 켜지 않고 **사건을 손으로
만든다** — 계측을 켜면 요청 주소·질의 문자열·헤더가 우리가 고르지 않은 칸으로 나간다. 만드는 칸은
경로 틀·메서드·상태·시간·추적 식별자와, 그 안의 저장소·바깥 호출 구간이다. 오류 사건도 같은 추적
식별자를 달아, Sentry 화면에서 오류와 그 요청의 걸린 시간이 이어진다. 사람은 무작위 식별자(계정이나
기기)로만 적는다.
"""

from __future__ import annotations

import logging
import random
import re
import uuid
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any, Final, cast
from urllib.parse import quote

from src.core.ports.error_tracking import ErrorTrackerPort, TrackedError
from src.core.ports.request_tracing import RequestTracerPort
from src.shared.config import Settings
from src.shared.observability.trail import Step
from src.shared.pii_mask import mask, mask_text
from src.shared.secret_scrub import scrub

if TYPE_CHECKING:
    from sentry_sdk.transport import Transport
    from sentry_sdk.types import Event, Hint

logger = logging.getLogger("taco_infocroll.observability")

#: 끝낼 때 남은 것을 보내며 기다리는 상한(초).
CLOSE_TIMEOUT_SECONDS: Final = 2.0

#: 글 하나의 길이 상한. 추적 서비스가 제 기준으로 자르기 전에 우리가 자른다.
TEXT_LIMIT: Final = 1000

#: 라이브러리가 메시지에 **입력값을 붙이는 자리**. 자리의 이름은 남기고 값만 비운다.
_INPUT_VALUES: Final = (
    # 검증 오류: `[type=..., input_value='...', input_type=str]`
    (re.compile(r"input_value=.*?(?=, input_type=)", re.DOTALL), "input_value=…"),
    # 관계형 저장소: `[parameters: (...)]`
    (re.compile(r"\[parameters: .*?\]\s*(?=\(Background|$)", re.DOTALL), "[parameters: …]"),
    # 문서 저장소: 거절된 문서와 겹친 값
    (re.compile(r"(full error: |dup key: ).*", re.DOTALL), r"\1…"),
)

#: 힌트에서 우리가 건넨 것을 담는 칸.
_ADDED: Final = "taco_added"

#: 바깥으로 나가는 사건의 칸 전부. 여기 없는 칸은 무엇이 들어 있든 나가지 않는다.
_SENT_FIELDS: Final = (
    "event_id",
    "timestamp",
    "level",
    "platform",
    "environment",
    "server_name",
    "release",
    "sdk",
    "tags",
    "transaction",
)
_SENT_FRAME_FIELDS: Final = (
    "filename",
    "abs_path",
    "module",
    "function",
    "lineno",
    "in_app",
    "pre_context",
    "context_line",
    "post_context",
)

#: 사람을 적는 태그의 이름. 값은 무작위 식별자(계정이나 기기)이고 나갈 때 사람 칸으로 옮겨진다.
VISITOR_TAG: Final = "visitor"

#: 글 여럿을 한 번에 가리려고 잇는 표시. 줄바꿈이 양쪽에 있어 가리기가 옆 글까지 지우지 않는다.
_SEPARATOR: Final = "\n\x00\n"


def _scrub_all(texts: list[str]) -> list[str]:
    """글 목록을 한 번에 가린다. 하나씩 부르면 설정 전체를 글 수만큼 다시 읽는다."""
    return scrub(_SEPARATOR.join(texts)).split(_SEPARATOR) if texts else []


def _readable(texts: list[str]) -> list[str]:
    """나갈 글로 바꾼다 — 비밀값·개인 번호·입력값을 가리고 길이를 자른다."""
    ready = []
    for text in _scrub_all(texts):
        for pattern, left in _INPUT_VALUES:
            text = pattern.sub(left, text)
        ready.append(mask_text(text)[:TEXT_LIMIT])
    return ready


def _readable_values(value: Any) -> Any:
    """묶음 안의 글을 모두 `_readable()`에 통과시킨다."""
    if isinstance(value, dict):
        return {name: _readable_values(one) for name, one in value.items()}
    if isinstance(value, list):
        return [_readable_values(one) for one in value]
    return _readable([value])[0] if isinstance(value, str) else value


def _breadcrumbs(trail: Iterable[Step]) -> list[dict[str, Any]]:
    """지나온 걸음을 추적 서비스의 모양으로."""
    steps = list(trail)
    return [
        {
            "timestamp": step.at,
            "type": "http" if step.kind == "http" else "default",
            "category": step.kind,
            "level": {"critical": "fatal"}.get(step.level, step.level),
            "message": message,
            "data": {
                **step.data,
                **({"duration_ms": round(step.duration_ms, 1)} if step.duration_ms else {}),
            },
        }
        for step, message in zip(steps, _readable([step.message for step in steps]), strict=True)
    ]


def _spans(trail: Iterable[Step], trace: Mapping[str, str]) -> list[dict[str, Any]]:
    """시간이 있는 걸음을 요청 안의 구간으로."""
    return [
        {
            "span_id": uuid.uuid4().hex[:16],
            "parent_span_id": trace["span_id"],
            "trace_id": trace["trace_id"],
            "op": "http.client" if step.kind == "http" else step.kind,
            "description": step.message,
            "start_timestamp": step.at,
            "timestamp": step.at + step.duration_ms / 1000,
            "status": "internal_error" if step.level == "error" else "ok",
        }
        for step in trail
        if step.duration_ms > 0
    ]


def _outgoing(event: Mapping[str, Any], added: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """보낼 칸만 옮긴 새 사건. `added`는 SDK가 아니라 우리가 건넨 것이다."""
    added = added or {}
    sent: dict[str, Any] = {name: event[name] for name in _SENT_FIELDS if name in event}
    tags = event.get("tags") or {}
    sent["tags"] = dict(zip(tags, _scrub_all([str(one) for one in tags.values()]), strict=True))

    raw = (event.get("exception") or {}).get("values") or []
    messages = _readable([str(one.get("value") or "") for one in raw])
    values = []
    for one, message in zip(raw, messages, strict=True):
        frames = (one.get("stacktrace") or {}).get("frames") or []
        values.append(
            {
                "type": one.get("type"),
                "module": one.get("module"),
                "value": message,
                "stacktrace": {
                    "frames": [
                        {name: frame[name] for name in _SENT_FRAME_FIELDS if name in frame}
                        for frame in frames
                    ]
                },
            }
        )
    sent["exception"] = {"values": values}
    # 추적 문맥은 **식별자만** 옮긴다 — 같은 칸에 SDK가 다른 값을 더해도 나가지 않는다.
    trace = ((event.get("contexts") or {}).get("trace")) or {}
    if trace.get("trace_id"):
        sent["contexts"] = {
            "trace": {key: trace[key] for key in ("trace_id", "span_id") if key in trace}
        }
    if details := added.get("details"):
        sent.setdefault("contexts", {}).update(_readable_values(mask(details)))
    if crumbs := added.get("breadcrumbs"):
        sent["breadcrumbs"] = {"values": crumbs}
    # 사람 칸은 **사건이 들고 온 값을 쓰지 않는다** — SDK가 채운 값일 수 있다. 우리가 태그로 건넨
    # 무작위 식별자만 그 칸으로 옮긴다.
    visitor = sent["tags"].pop(VISITOR_TAG, "")
    if visitor:
        sent["user"] = {"id": visitor}
    return sent


def sentry_trace_id(trace_id: str) -> str:
    """우리 추적 식별자를 Sentry가 받는 32자리 16진수로. 같은 글자는 늘 같은 값이 된다.

    요청의 식별자는 이미 uuid라 그대로 쓴다(화면에서 같은 글자로 찾힌다). 회차 식별자처럼 다른
    모양이면 그 글자에서 이름 기반 uuid를 만든다.
    """
    text = trace_id.strip()
    try:
        return uuid.UUID(text).hex
    except ValueError:
        return uuid.uuid5(uuid.NAMESPACE_URL, text or "unknown").hex


class SentryErrors(ErrorTrackerPort, RequestTracerPort):
    """주소(DSN)가 있을 때만 만든다 — 만드는 함수는 `build_error_tracker()`다."""

    def __init__(
        self,
        dsn: str,
        *,
        org_slug: str,
        sample_rate: float,
        environment: str,
        machine: str,
        release: str,
        traces_sample_rate: float = 0.0,
        transport: Transport | None = None,
        chance: random.Random | None = None,
    ) -> None:
        # 값이 없는 프로세스가 SDK를 메모리에 올리지 않도록 여기서 들여온다.
        from sentry_sdk import Client

        def before_send(event: Event, hint: Hint) -> Event | None:
            return cast("Event", _outgoing(event, hint.get(_ADDED)))

        self._org_slug = org_slug
        self._traces_sample_rate = traces_sample_rate
        self._chance = chance or random.Random()
        # 전역(`sentry_sdk.init`)을 쓰지 않는다. 전역은 다른 코드의 호출까지 이 주소로 보낸다.
        self._client = Client(
            dsn=dsn,
            transport=transport,
            sample_rate=sample_rate,
            environment=environment,
            server_name=machine or "unknown",
            # 비면 SDK가 작업 폴더의 git에서 스스로 찾으므로 값을 항상 준다.
            release=release or "unknown",
            default_integrations=False,
            auto_enabling_integrations=False,
            send_default_pii=False,
            include_local_variables=False,
            max_request_body_size="never",
            max_breadcrumbs=0,
            auto_session_tracking=False,
            send_client_reports=False,
            before_send=before_send,
        )

    def capture(
        self,
        exc: BaseException,
        *,
        trace_id: str,
        tags: Mapping[str, str],
        trail: Iterable[Step] = (),
        details: Mapping[str, Mapping[str, object]] | None = None,
    ) -> TrackedError | None:
        try:
            from sentry_sdk import Scope
            from sentry_sdk.utils import event_from_exception

            event, hint = event_from_exception(exc, client_options=self._client.options)
            event["tags"] = {**tags, "trace_id": trace_id}
            # 목록에서 제목 아래에 보이는 자리. 경로 틀이나 회차 이름이라 어디 일인지 바로 읽힌다.
            event["transaction"] = " ".join(
                str(tags[name]) for name in ("method", "route", "action") if name in tags
            )
            hint[_ADDED] = {
                "breadcrumbs": _breadcrumbs(trail),
                "details": details,
            }
            event["contexts"] = {
                "trace": {"trace_id": sentry_trace_id(trace_id), "span_id": uuid.uuid4().hex[:16]}
            }
            event_id = self._client.capture_event(event, hint, scope=Scope())
        except Exception as error:  # noqa: BLE001 - 추적 실패가 원래 오류의 응답을 막지 않는다
            logger.warning("Sentry에 오류를 남기지 못했다: %s", type(error).__name__)
            return None
        if not event_id:
            return None
        return TrackedError(event_id, self._url(event_id))

    def record_request(
        self,
        *,
        route: str,
        method: str,
        status: int,
        started_at: float,
        finished_at: float,
        trace_id: str,
        tags: Mapping[str, str],
        trail: Iterable[Step] = (),
    ) -> bool:
        if self._traces_sample_rate <= 0 or self._chance.random() >= self._traces_sample_rate:
            return False
        try:
            from sentry_sdk import Scope

            name = f"{method} {route}"
            values = dict(zip(tags, _scrub_all([str(one) for one in tags.values()]), strict=True))
            visitor = values.pop(VISITOR_TAG, "")
            trace = {"trace_id": sentry_trace_id(trace_id), "span_id": uuid.uuid4().hex[:16]}
            event: dict[str, Any] = {
                "type": "transaction",
                "transaction": name,
                "transaction_info": {"source": "route"},
                "start_timestamp": started_at,
                "timestamp": finished_at,
                "contexts": {
                    "trace": {
                        **trace,
                        "op": "http.server",
                        "status": "ok" if status < 500 else "internal_error",
                    }
                },
                "tags": {
                    **values,
                    "http.method": method,
                    "http.status_code": str(status),
                    "trace_id": trace_id,
                },
                "spans": _spans(trail, trace),
            }
            if visitor:
                event["user"] = {"id": visitor}
            return bool(self._client.capture_event(cast("Event", event), scope=Scope()))
        except Exception as error:  # noqa: BLE001 - 추적 실패가 응답을 막지 않는다
            logger.warning("Sentry에 요청 시간을 남기지 못했다: %s", type(error).__name__)
            return False

    def _url(self, event_id: str) -> str:
        if not self._org_slug:
            return ""
        slug = quote(self._org_slug, safe="")
        return f"https://sentry.io/organizations/{slug}/issues/?query=id%3A{event_id}"

    def close(self) -> None:
        try:
            self._client.close(timeout=CLOSE_TIMEOUT_SECONDS)
        except Exception as error:  # noqa: BLE001 - 추적 실패가 종료를 막지 않는다
            logger.warning("Sentry를 끝내지 못했다: %s", type(error).__name__)


def environment_name(raw: str) -> str:
    """기계마다 다르게 적힌 환경 이름을 하나로. 갈리면 같은 운영 환경이 화면에서 둘로 보인다.

    저장소의 의존성 없이 도는 쪽(`scripts/orchestration/error_events.py`)에 같은 규칙이 한 벌 더 있다.
    둘이 같은지는 `tests/unit/test_error_events.py`가 지킨다.
    """
    name = raw.strip().lower()
    return "production" if name in {"", "prod"} else name


def build_error_tracker(settings: Settings) -> SentryErrors | None:
    """설정대로 만든다. 주소가 비었거나 쓸 수 없으면 `None`이고 나머지는 그대로 돈다."""
    if not settings.sentry_dsn.strip():
        return None
    try:
        return SentryErrors(
            settings.sentry_dsn.strip(),
            org_slug=settings.sentry_org_slug.strip(),
            sample_rate=settings.sentry_sample_rate,
            environment=environment_name(settings.api_env),
            machine=settings.machine_role,
            release=settings.build_revision,
            traces_sample_rate=settings.sentry_traces_sample_rate,
        )
    except Exception as error:  # noqa: BLE001 - 잘못 적은 주소가 기동을 막지 않는다
        logger.error("Sentry를 켜지 못했다(SENTRY_DSN을 확인할 것): %s", type(error).__name__)
        return None
