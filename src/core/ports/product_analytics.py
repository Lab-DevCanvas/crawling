"""제품 분석 이벤트 하나를 남기는 계약.

도메인과 서비스는 "이 일이 일어났다"만 말한다. 어느 서비스로 어떻게 보내는지는 구현이, 무엇을 실을 수
있는지는 선언(`pipelines/product_events.toml`)이 정한다. 누구의 이벤트인지는 요청을 받는 자리가
`for_visitor()`로 한 번 묶는다. 그래서 이벤트를 남기는 코드는 식별자를 다루지 않는다. 설계는
docs/product-analytics.md.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Visitor:
    """요청을 보낸 쪽. 셋 다 무작위 값이고 이름이나 메일은 없다. 비어 있으면 모른다는 뜻이다."""

    #: 로그인한 계정. 서명을 확인한 값이다.
    account_id: str = ""
    #: 브라우저가 스스로 붙인 식별자. 화면에서 남긴 이벤트와 같은 값이라 둘이 한 흐름으로 이어진다.
    device_id: str = ""
    #: 한 번의 방문. 화면 녹화를 찾는 열쇠다.
    session_id: str = ""

    @property
    def id(self) -> str:
        """이벤트의 주인. 계정을 알면 계정이 먼저다."""
        return self.account_id or self.device_id


class ProductAnalyticsPort(Protocol):
    """이벤트를 남긴다."""

    def track(self, event: str, properties: Mapping[str, object]) -> None:
        """이벤트 하나를 남긴다. **예외를 올리지 않고 기다리게 하지 않는다.**

        이름과 속성 이름은 부르는 코드에 **글자 그대로** 적는다. 변수로 넘기면 선언 밖의 이름을
        CI가 찾지 못하므로 검사기(`scripts/check_product_events.py`)가 거절한다.
        """
        ...

    def for_visitor(self, visitor: Visitor) -> ProductAnalyticsPort:
        """이 방문자의 이벤트로 남기는 수단. 식별 수준이 허락하지 않으면 익명으로 남긴다."""
        ...

    @property
    def visitor_id(self) -> str:
        """이 수단이 남기는 이벤트의 주인. 식별 수준이 허락한 값이고, 익명이면 비어 있다."""
        ...

    def links(self) -> Mapping[str, str]:
        """이 방문자를 화면에서 여는 주소(이름 → 주소). 누구인지 모르거나 만들 수 없으면 비어 있다."""
        ...

    def close(self) -> None:
        """남은 것을 정해진 시간 안에서만 보내고 끝낸다."""
        ...
