"""`ProductAnalyticsPort`의 구현 — PostHog의 묶음 수신 주소(`/batch/`)로 보낸다.

공급자 SDK를 쓰지 않는다. 필요한 것은 JSON 한 종류를 보내는 일뿐이고, 직접 보내면 **무엇이 나가는지가
이 파일에 전부 보인다** — SDK는 실행 환경 정보를 스스로 덧붙이고 끝낼 때 기다리는 시간의 상한이 없다.

요청 경로는 대기열에 넣기만 하고 돌아간다. 보내는 일은 뒤의 스레드 하나가 하며, 대기열이 가득 차거나
전송이 실패하면 그 이벤트를 버리고 로그에 남긴다. 다시 보내지 않는 이유: 집계에서 몇 건이 빠지는
손해보다, 서비스가 멈춘 동안 쌓인 것이 차지하는 메모리의 손해가 크다.

본문을 가리는 일(`src/shared/pii_mask.py`)도 그 스레드가 나가기 직전에 한다. 한 곳에서 가려야 새
이벤트를 더한 사람이 빠뜨릴 수 없다.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Mapping, Set
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Final
from urllib.parse import quote
from uuid import uuid4

import httpx

from src.core.ports.product_analytics import ProductAnalyticsPort, Visitor, VisitorSource
from src.shared.config import Settings
from src.shared.config.product_events import (
    IdentityMode,
    ProductEventCatalog,
    ProductEventRejectedError,
    PropertyKind,
    load_product_events,
)
from src.shared.pii_mask import mask

logger = logging.getLogger("taco_infocroll.observability")

#: 한 번에 보내는 이벤트 수와, 덜 찼을 때 모으며 기다리는 시간(초).
BATCH_SIZE: Final = 50
BATCH_SECONDS: Final = 5.0
#: 대기열의 상한. 보내지 못하는 동안 메모리가 늘어나는 것을 막는다.
QUEUE_LIMIT: Final = 1000
#: 전송 한 번의 제한(초).
SEND_TIMEOUT_SECONDS: Final = 5.0
#: 끝낼 때 남은 것을 보내며 기다리는 상한(초).
CLOSE_TIMEOUT_SECONDS: Final = 3.0


#: 두 번호가 같은 사람이라고 알리는 수신 쪽의 약속된 이름. 우리 이벤트가 아니라 선언에 없다.
IDENTIFY: Final = "$identify"

_TRAITS: Final = frozenset({PropertyKind.TRAITS})


@dataclass(frozen=True)
class _Waiting:
    """보내기를 기다리는 이벤트 하나. 아직 가리지 않은 값이라 이 프로세스 밖으로 나가지 않는다."""

    event: str
    properties: dict[str, Any]
    #: 비어 있으면 익명이다.
    visitor: Visitor
    #: 이 방문자에게 합칠 앞선 번호. 합치라는 신호에만 있다.
    earlier_id: str = ""
    at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


class _OnePerson(ProductAnalyticsPort):
    """한 사람의 이벤트로 남기는 창구. 보내는 일은 전부 원래 구현이 한다."""

    def __init__(self, sender: PostHogAnalytics, visitor: Visitor) -> None:
        self._sender = sender
        self._visitor = visitor

    def track(self, event: str, properties: Mapping[str, object]) -> None:
        self._sender._enqueue(event, properties, visitor=self._visitor)

    def for_visitor(self, visitor: Visitor) -> ProductAnalyticsPort:
        return self._sender.for_visitor(visitor)

    @property
    def visitor_id(self) -> str:
        return self._visitor.id

    def absorb(self, earlier_id: str) -> None:
        self._sender._absorb(self._visitor, earlier_id)

    def links(self) -> Mapping[str, str]:
        return self._sender._links_of(self._visitor)

    def close(self) -> None:
        """끝내는 것은 원래 구현의 일이다."""


class PostHogAnalytics(ProductAnalyticsPort):
    """키가 있을 때만 만든다 — 만드는 함수는 `build_posthog_analytics()`다."""

    def __init__(
        self,
        api_key: str,
        host: str,
        catalog: ProductEventCatalog,
        *,
        project_id: str = "",
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._address = f"{host.rstrip('/')}/batch/"
        self._catalog = catalog
        # 수신 주소와 화면 주소는 이름만 다르다(`us.i.posthog.com` → `us.posthog.com`).
        self._screen = (
            f"{host.rstrip('/').replace('.i.posthog.com', '.posthog.com')}/project/{project_id}"
            if project_id
            else ""
        )
        self._client = httpx.Client(timeout=SEND_TIMEOUT_SECONDS, transport=transport)
        self._waiting: queue.Queue[_Waiting] = queue.Queue(maxsize=QUEUE_LIMIT)
        self._closing = threading.Event()
        self._sender = threading.Thread(target=self._run, name="product-analytics", daemon=True)
        self._sender.start()

    def track(self, event: str, properties: Mapping[str, object]) -> None:
        self._enqueue(event, properties, visitor=Visitor())

    def for_visitor(self, visitor: Visitor) -> ProductAnalyticsPort:
        if self._catalog.identity is IdentityMode.NONE:
            return self
        if self._catalog.identity is IdentityMode.DEVICE:
            # 접근 토큰 없이 알아낸 계정 번호는 기기 칸에 들어 있다. 그것도 계정이다.
            by_token = visitor.source is VisitorSource.ACCOUNT and not visitor.account_id
            visitor = Visitor() if by_token else replace(visitor, account_id="")
        return _OnePerson(self, visitor) if visitor.id else self

    @property
    def visitor_id(self) -> str:
        return ""

    def absorb(self, earlier_id: str) -> None:
        """익명 창구에는 합칠 계정이 없다."""

    def links(self) -> Mapping[str, str]:
        return {}

    def _links_of(self, visitor: Visitor) -> Mapping[str, str]:
        if not self._screen:
            return {}
        found = {"PostHog 사람": f"{self._screen}/person/{quote(visitor.id, safe='')}"}
        if visitor.session_id:
            found["PostHog 화면 녹화"] = f"{self._screen}/replay/{visitor.session_id}"
        return found

    def _enqueue(self, event: str, properties: Mapping[str, object], *, visitor: Visitor) -> None:
        try:
            self._catalog.check(event, properties)
            allowed = self._catalog.allowed(
                properties, signed_in=bool(visitor.account_id), known=bool(visitor.id)
            )
            self._waiting.put_nowait(_Waiting(event, allowed, visitor))
        except ProductEventRejectedError as error:
            logger.error("제품 이벤트를 버렸다(선언과 다르다): %s", error.detail)
        except queue.Full:
            logger.warning("제품 이벤트를 버렸다(대기열이 가득 찼다): %s", event)

    def _absorb(self, visitor: Visitor, earlier_id: str) -> None:
        if not visitor.account_id or not earlier_id or earlier_id == visitor.account_id:
            return
        try:
            self._waiting.put_nowait(_Waiting(IDENTIFY, {}, visitor, earlier_id))
        except queue.Full:
            logger.warning("앞선 번호를 계정에 합치지 못했다(대기열이 가득 찼다)")

    def close(self) -> None:
        self._closing.set()
        self._sender.join(CLOSE_TIMEOUT_SECONDS)
        if self._sender.is_alive():
            logger.warning("제품 이벤트를 다 보내지 못하고 끝낸다: %d건", self._waiting.qsize())

    def _run(self) -> None:
        while not (self._closing.is_set() and self._waiting.empty()):
            if batch := self._collect():
                self._send(batch)
        self._client.close()

    def _collect(self) -> list[dict[str, Any]]:
        """한 묶음을 모은다. 끝내는 중이면 기다리지 않고 있는 것만 꺼낸다."""
        batch: list[dict[str, Any]] = []
        traits = {name for name, one in self._catalog.properties.items() if one.kind in _TRAITS}
        deadline = time.monotonic() + BATCH_SECONDS
        while len(batch) < BATCH_SIZE:
            try:
                # 짧게 끊어 기다린다. 길게 기다리면 끝내라는 표시를 그만큼 늦게 본다.
                batch.append(_wire(self._waiting.get(timeout=0.2), traits))
            except queue.Empty:
                if self._closing.is_set() or time.monotonic() >= deadline:
                    break
        return batch

    def _send(self, batch: list[dict[str, Any]]) -> None:
        try:
            response = self._client.post(
                self._address, json={"api_key": self._api_key, "batch": batch}
            )
            response.raise_for_status()
        except Exception as error:  # noqa: BLE001 - 보내는 스레드가 끝나면 이후의 것이 전부 사라진다
            # 종류와 응답 코드만 남긴다. 주소나 응답 글에는 무엇이 들어 있을지 모른다.
            status = error.response.status_code if isinstance(error, httpx.HTTPStatusError) else "-"
            logger.warning(
                "제품 이벤트 %d건을 보내지 못했다: %s status=%s",
                len(batch),
                type(error).__name__,
                status,
            )


def _wire(one: _Waiting, traits: Set[str]) -> dict[str, Any]:
    """PostHog가 받는 모양. 바깥으로 나가는 값은 이 표가 전부다."""
    properties = mask(one.properties)
    person: dict[str, Any] = {}
    if one.visitor.account_id:
        for name in traits & properties.keys():
            person.update(properties[name])
    return {
        "event": one.event,
        "timestamp": one.at,
        "properties": {
            **properties,
            # 누구인지 모르는 요청에는 이벤트마다 새 값을 만들어 서로 이어지지 않게 한다. 수신 쪽이
            # 요구하는 칸이라 비울 수 없다.
            "distinct_id": one.visitor.id or str(uuid4()),
            # 익명 이벤트에 이것이 없으면 수신 쪽이 이벤트마다 사람을 하나씩 만든다.
            "$process_person_profile": bool(one.visitor.id),
            # 같은 방문의 화면 이벤트·녹화와 한 줄로 이어진다.
            **({"$session_id": one.visitor.session_id} if one.visitor.session_id else {}),
            # 이것이 없으면 우리 서버의 위치를 그 사람의 위치로 적는다.
            "$geoip_disable": True,
            **({"$set": person} if person else {}),
            **({"$anon_distinct_id": one.earlier_id} if one.earlier_id else {}),
        },
    }


def build_posthog_analytics(settings: Settings) -> PostHogAnalytics | None:
    """설정대로 만든다. 키가 비었거나 쓸 수 없으면 `None`이고 나머지는 그대로 돈다."""
    if not settings.posthog_api_key.strip():
        return None
    try:
        catalog = load_product_events()
        host = httpx.URL(settings.posthog_host.strip())
        if host.scheme not in {"http", "https"} or not host.host:
            logger.error("제품 분석을 켜지 못했다: POSTHOG_HOST가 주소 모양이 아니다")
            return None
        return PostHogAnalytics(
            settings.posthog_api_key.strip(),
            str(host),
            catalog,
            project_id=settings.posthog_project_id.strip(),
        )
    except Exception as error:  # noqa: BLE001 - 잘못된 선언이나 주소가 기동을 막지 않는다
        logger.error("제품 분석을 켜지 못했다: %s", type(error).__name__)
        return None
