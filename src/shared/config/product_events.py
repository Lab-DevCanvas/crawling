"""
제품 분석 이벤트 선언을 읽는다 — `pipelines/product_events.toml`의 유일한 해석 지점.

역할/범위: **파일을 읽어 값으로 바꾸고, 이벤트 하나가 그 선언에 맞는지 판정하는 것만** 한다. 어디로
보내는지는 `src/infra/product_analytics_posthog.py`가, 코드가 선언 밖의 이름을 쓰는지는
`scripts/check_product_events.py`가 본다. 설계는 docs/product-analytics.md.

모르는 값을 조용히 넘기지 않는다. 선언 밖의 이름이 한 번이라도 나가면 외부 서비스에 이름이 다른 두
이벤트가 쌓이고, 대시보드는 오류 없이 빈 화면을 보인다.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Final

from src.shared.config.settings import CRAWLING_ROOT
from src.shared.errors.base import ConfigurationError

#: 선언 파일의 기본 위치. 테스트는 다른 경로를 넘긴다.
DEFAULT_EVENTS_PATH: Final = CRAWLING_ROOT / "pipelines" / "product_events.toml"

#: 라우터에 없는 경로로 온 요청에 적는 값. 실제 경로를 적으면 거기에 무엇이 들어 있을지 모른다.
UNMATCHED_ROUTE: Final = "unmatched"

#: 경로 틀에 쓸 수 있는 글자. 물음표가 없으므로 질의 문자열이 들어올 수 없다.
_ROUTE = re.compile(r"/[A-Za-z0-9_{}:/.\-]{0,199}")

OWNERS: Final = ("backend", "frontend")


class IdentityMode(StrEnum):
    """무엇으로 사람을 구별하는가."""

    NONE = "none"
    DEVICE = "device"
    ACCOUNT = "account"


class PropertyKind(StrEnum):
    """속성 값의 모양."""

    COUNT = "count"
    CHOICE = "choice"
    ROUTE = "route"
    #: 추적 식별자. 우리 로그·오류 추적과 잇는 열쇠다.
    TRACE = "trace"
    #: 사람이 쓴 짧은 글.
    TEXT = "text"
    #: 요청·응답 본문(JSON).
    BODY = "body"
    #: 그 사람에게 붙이는 특성. 이벤트뿐 아니라 사람에도 적혀, 특성별로 나누어 볼 수 있다.
    TRAITS = "traits"


#: **로그인한 사람의 이벤트에만** 실을 수 있는 종류. 무엇이 들어올지 선언이 다 정할 수 없다.
_ACCOUNT_KINDS: Final = frozenset({PropertyKind.BODY, PropertyKind.TRAITS})

#: **누구의 것인지 아는 이벤트에만**(계정이나 기기) 실을 수 있는 종류.
_PERSONAL_KINDS: Final = _ACCOUNT_KINDS | {PropertyKind.TRACE, PropertyKind.TEXT}

#: 짧은 글의 상한(자).
TEXT_LIMIT: Final = 2000
_TRACE = re.compile(r"[A-Za-z0-9_\-]{1,64}")


class ProductEventDeclarationError(ConfigurationError):
    """선언을 읽을 수 없거나 모양이 맞지 않다. 무엇을 고쳐야 하는지만 말한다."""

    code = "PRODUCT_EVENT_DECLARATION"


class ProductEventRejectedError(ConfigurationError):
    """보내려는 이벤트가 선언에 맞지 않다. **값은 적지 않는다** — 그 값이 본문일 수 있다."""

    code = "PRODUCT_EVENT_REJECTED"


@dataclass(frozen=True)
class EventProperty:
    """속성 하나와 그 값의 모양."""

    name: str
    kind: PropertyKind
    values: tuple[str, ...] = ()

    def allowed_for(self, *, signed_in: bool, known: bool) -> bool:
        """이 방문자의 이벤트에 실어도 되는가."""
        if self.kind in _ACCOUNT_KINDS:
            return signed_in
        return known or self.kind not in _PERSONAL_KINDS

    def accepts(self, value: object) -> bool:
        if self.kind is PropertyKind.BODY:
            return value is None or isinstance(value, dict | list | str)
        if self.kind is PropertyKind.TRAITS:
            return isinstance(value, dict) and all(
                isinstance(name, str) and (one is None or isinstance(one, str | list))
                for name, one in value.items()
            )
        if self.kind is PropertyKind.COUNT:
            # `bool`은 `int`의 하위 종류라 따로 막는다 — 참/거짓이 1/0으로 세어진다.
            return isinstance(value, int) and not isinstance(value, bool) and value >= 0
        if not isinstance(value, str):
            return False
        if self.kind is PropertyKind.CHOICE:
            return value in self.values
        if self.kind is PropertyKind.TEXT:
            return len(value) <= TEXT_LIMIT
        if self.kind is PropertyKind.TRACE:
            return _TRACE.fullmatch(value) is not None
        return value == UNMATCHED_ROUTE or _ROUTE.fullmatch(value) is not None


@dataclass(frozen=True)
class ProductEvent:
    """이벤트 하나의 선언."""

    name: str
    axis: str
    owner: str
    properties: tuple[str, ...]
    description: str


@dataclass(frozen=True)
class ProductEventCatalog:
    """선언 전체."""

    identity: IdentityMode
    properties: Mapping[str, EventProperty]
    events: Mapping[str, ProductEvent]

    def allowed(
        self, properties: Mapping[str, object], *, signed_in: bool, known: bool
    ) -> dict[str, object]:
        """이 방문자의 이벤트에 실을 수 있는 속성만 남긴다."""
        return {
            name: value
            for name, value in properties.items()
            if self.properties[name].allowed_for(signed_in=signed_in, known=known)
        }

    def check(self, event: str, properties: Mapping[str, object]) -> None:
        """서버가 보내려는 이벤트 하나가 선언에 맞는지 본다. 맞지 않으면 올린다."""
        declared = self.events.get(event)
        if declared is None:
            raise ProductEventRejectedError(f"선언에 없는 이벤트다: {event}")
        if declared.owner != "backend":
            raise ProductEventRejectedError(f"서버가 보내는 이벤트가 아니다: {event}")
        for name, value in properties.items():
            if name not in declared.properties:
                raise ProductEventRejectedError(f"{event}에 선언되지 않은 속성이다: {name}")
            if not self.properties[name].accepts(value):
                raise ProductEventRejectedError(
                    f"{event}의 {name} 값이 선언한 모양({self.properties[name].kind.value})이 아니다"
                )


def _table(raw: Mapping[str, object], name: str, source: Path) -> dict[str, object]:
    body = raw.get(name)
    if not isinstance(body, dict) or not body:
        raise ProductEventDeclarationError(f"{source}에 [{name}] 표가 없거나 비어 있다")
    return body


def _texts(value: object, where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(one, str) and one for one in value):
        raise ProductEventDeclarationError(f"{where}가 문자열 목록이 아니다")
    if len(set(value)) != len(value):
        raise ProductEventDeclarationError(f"{where}에 같은 값이 둘 있다")
    return tuple(value)


def _property(name: str, body: object, forbidden: frozenset[str]) -> EventProperty:
    if not isinstance(body, dict):
        raise ProductEventDeclarationError(f"속성 '{name}'이 표 형태가 아니다")
    try:
        kind = PropertyKind(str(body.get("kind")))
    except ValueError as error:
        raise ProductEventDeclarationError(
            f"속성 '{name}'의 kind를 모른다 — 쓸 수 있는 값: {', '.join(PropertyKind)}"
        ) from error
    # 아는 방문자에게만 싣는 속성은 이름이 아니라 종류로 막힌다. 나머지는 모두에게서 나가므로 이름을
    # 본다.
    if kind not in _PERSONAL_KINDS and (blocked := forbidden & set(name.lower().split("_"))):
        raise ProductEventDeclarationError(
            f"속성 '{name}'에 익명으로 내보내지 않기로 한 이름이 들어 있다: "
            f"{', '.join(sorted(blocked))}"
        )
    if kind is not PropertyKind.CHOICE:
        return EventProperty(name, kind)
    values = _texts(body.get("values"), f"속성 '{name}'의 values")
    if not values:
        raise ProductEventDeclarationError(f"속성 '{name}'의 values가 비어 있다")
    return EventProperty(name, kind, values)


def _event(
    name: str, body: object, axes: Mapping[str, object], known: Mapping[str, EventProperty]
) -> ProductEvent:
    if not isinstance(body, dict):
        raise ProductEventDeclarationError(f"이벤트 '{name}'이 표 형태가 아니다")
    axis, owner, description = body.get("axis"), body.get("owner"), body.get("description")
    if not isinstance(axis, str) or axis not in axes:
        raise ProductEventDeclarationError(f"이벤트 '{name}'의 축이 [axes]에 없다: {axis}")
    if not isinstance(owner, str) or owner not in OWNERS:
        raise ProductEventDeclarationError(
            f"이벤트 '{name}'의 owner를 모른다 — 쓸 수 있는 값: {', '.join(OWNERS)}"
        )
    if not isinstance(description, str) or not description.strip():
        raise ProductEventDeclarationError(f"이벤트 '{name}'에 description이 없다")
    properties = _texts(body.get("properties"), f"이벤트 '{name}'의 properties")
    if unknown := [one for one in properties if one not in known]:
        raise ProductEventDeclarationError(
            f"이벤트 '{name}'의 속성이 [properties]에 없다: {', '.join(unknown)}"
        )
    return ProductEvent(name, axis, owner, properties, description)


def load_product_events(path: Path = DEFAULT_EVENTS_PATH) -> ProductEventCatalog:
    """선언을 읽는다. 하나라도 맞지 않으면 전체를 거절한다."""
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ProductEventDeclarationError(f"{path}를 읽을 수 없다: {error}") from error
    try:
        identity = IdentityMode(str(_table(raw, "identity", path).get("mode")))
    except ValueError as error:
        raise ProductEventDeclarationError(
            f"[identity]의 mode를 모른다 — 쓸 수 있는 값: {', '.join(IdentityMode)}"
        ) from error
    axes = _table(raw, "axes", path)
    forbidden = frozenset(
        _texts(_table(raw, "forbidden", path).get("words"), "[forbidden]의 words")
    )
    properties = {
        name: _property(name, body, forbidden)
        for name, body in _table(raw, "properties", path).items()
    }
    events = {
        name: _event(name, body, axes, properties)
        for name, body in _table(raw, "events", path).items()
    }
    return ProductEventCatalog(identity, properties, events)
