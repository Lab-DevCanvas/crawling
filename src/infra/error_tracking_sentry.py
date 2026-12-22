"""`ErrorTrackerPort`의 구현 — Sentry.

## 자동 수집을 전부 끈다

SDK의 기본값은 프레임워크·로그·HTTP 호출에 통합을 켜 오류와 요청 정보를 모은다. 그러면 오류
하나가 두 번(핸들러와 로그) 남고, 요청 본문과 질의 문자열이 우리가 고르지 않은 경로로 나간다. 그래서
통합을 하나도 켜지 않고, 중앙 핸들러가 건넨 예외만 보낸다.

## 내보내는 것을 고른다

`before_send`는 지울 것을 찾는 대신 **남길 칸만 옮긴다.** 지우는 방식은 SDK가 새 칸을 더한 날 그
칸을 그대로 내보낸다. 요청(본문·쿠키·헤더·질의 문자열)·사용자·지역 변수·지나간 로그는 남길 칸에
없다. 남은 글은 `src/shared/secret_scrub.py`를 지난다.

## 요청의 걸린 시간도 같은 길로 보낸다

성능 추적(`RequestTracerPort`)도 이 클래스가 한다. SDK의 자동 계측을 켜지 않고 **사건을 손으로
만든다** — 계측을 켜면 요청 주소·질의 문자열·헤더가 우리가 고르지 않은 칸으로 나간다. 만드는 칸은
경로 틀·메서드·상태·시간·추적 식별자뿐이다. 오류 사건도 같은 추적 식별자를 달아, Sentry 화면에서
오류와 그 요청의 걸린 시간이 이어진다. 사람은 계정 식별자(내부 무작위 값)로만 적는다.

예외 메시지는 요청을 받는 프로세스에서 보내지 않는다. 검증 오류와 저장소 오류는 메시지에 입력값을
그대로 담고, 어느 예외가 그런지는 목록으로 다 적을 수 없다. 메시지는 같은 추적 식별자로 우리 로그와
알림에서 읽는다. 배치는 사용자 입력을 다루지 않으므로 비밀값만 지우고 보낸다.
"""

from __future__ import annotations

import logging
import random
import uuid
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Final, cast
from urllib.parse import quote

from src.core.ports.error_tracking import ErrorTrackerPort, TrackedError
from src.core.ports.request_tracing import RequestTracerPort
from src.shared.config import Settings
from src.shared.secret_scrub import scrub

if TYPE_CHECKING:
    from sentry_sdk.transport import Transport
    from sentry_sdk.types import Event, Hint

logger = logging.getLogger("taco_infocroll.observability")

#: 끝낼 때 남은 것을 보내며 기다리는 상한(초).
CLOSE_TIMEOUT_SECONDS: Final = 2.0

#: 보내지 않은 메시지를 대신하는 글.
WITHHELD_MESSAGE: Final = "(메시지는 보내지 않는다 - trace_id로 로그에서 찾는다)"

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

#: 사람을 적는 태그의 이름. 값은 계정 식별자(내부 무작위 값)이고 나갈 때 사람 칸으로 옮겨진다.
ACCOUNT_TAG: Final = "account"

#: 글 여럿을 한 번에 가리려고 잇는 표시. 줄바꿈이 양쪽에 있어 가리기가 옆 글까지 지우지 않는다.
_SEPARATOR: Final = "\n\x00\n"


def _scrub_all(texts: list[str]) -> list[str]:
    """글 목록을 한 번에 가린다. 하나씩 부르면 설정 전체를 글 수만큼 다시 읽는다."""
    return scrub(_SEPARATOR.join(texts)).split(_SEPARATOR) if texts else []


def _outgoing(event: Mapping[str, Any], *, sends_messages: bool) -> dict[str, Any]:
    """보낼 칸만 옮긴 새 사건."""
    sent: dict[str, Any] = {name: event[name] for name in _SENT_FIELDS if name in event}
    tags = event.get("tags") or {}
    sent["tags"] = dict(zip(tags, _scrub_all([str(one) for one in tags.values()]), strict=True))

    raw = (event.get("exception") or {}).get("values") or []
    messages = (
        _scrub_all([str(one.get("value") or "") for one in raw])
        if sends_messages
        else [WITHHELD_MESSAGE] * len(raw)
    )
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
    # 사람 칸은 **사건이 들고 온 값을 쓰지 않는다** — SDK가 채운 값일 수 있다. 우리가 태그로 건넨
    # 계정 식별자(`account`)만 그 칸으로 옮긴다.
    account = sent["tags"].pop(ACCOUNT_TAG, "")
    if account:
        sent["user"] = {"id": account}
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
        sends_messages: bool,
        traces_sample_rate: float = 0.0,
        transport: Transport | None = None,
        chance: random.Random | None = None,
    ) -> None:
        # 값이 없는 프로세스가 SDK를 메모리에 올리지 않도록 여기서 들여온다.
        from sentry_sdk import Client

        def before_send(event: Event, _hint: Hint) -> Event | None:
            return cast("Event", _outgoing(event, sends_messages=sends_messages))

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
        self, exc: BaseException, *, trace_id: str, tags: Mapping[str, str]
    ) -> TrackedError | None:
        try:
            from sentry_sdk import Scope
            from sentry_sdk.utils import event_from_exception

            event, hint = event_from_exception(exc, client_options=self._client.options)
            event["tags"] = {**tags, "trace_id": trace_id}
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
    ) -> bool:
        if self._traces_sample_rate <= 0 or self._chance.random() >= self._traces_sample_rate:
            return False
        try:
            from sentry_sdk import Scope

            name = f"{method} {route}"
            values = dict(zip(tags, _scrub_all([str(one) for one in tags.values()]), strict=True))
            account = values.pop(ACCOUNT_TAG, "")
            event: dict[str, Any] = {
                "type": "transaction",
                "transaction": name,
                "transaction_info": {"source": "route"},
                "start_timestamp": started_at,
                "timestamp": finished_at,
                "contexts": {
                    "trace": {
                        "trace_id": sentry_trace_id(trace_id),
                        "span_id": uuid.uuid4().hex[:16],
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
                "spans": [],
            }
            if account:
                event["user"] = {"id": account}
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


def build_error_tracker(settings: Settings, *, sends_messages: bool) -> SentryErrors | None:
    """설정대로 만든다. 주소가 비었거나 쓸 수 없으면 `None`이고 나머지는 그대로 돈다."""
    if not settings.sentry_dsn.strip():
        return None
    try:
        return SentryErrors(
            settings.sentry_dsn.strip(),
            org_slug=settings.sentry_org_slug.strip(),
            sample_rate=settings.sentry_sample_rate,
            environment=settings.api_env,
            machine=settings.machine_role,
            release=settings.build_revision,
            sends_messages=sends_messages,
            traces_sample_rate=settings.sentry_traces_sample_rate,
        )
    except Exception as error:  # noqa: BLE001 - 잘못 적은 주소가 기동을 막지 않는다
        logger.error("Sentry를 켜지 못했다(SENTRY_DSN을 확인할 것): %s", type(error).__name__)
        return None
