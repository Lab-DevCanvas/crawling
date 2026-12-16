"""제품 분석 이벤트 하나를 남기는 계약.

도메인과 서비스는 "이 일이 일어났다"만 말한다. 어느 서비스로 어떻게 보내는지, 누구의 이벤트인지
(식별 수준)는 구현과 선언(`pipelines/product_events.toml`)이 정한다 — 그래서 이 계약에는 식별자
인자가 없다. 설계는 docs/product-analytics.md.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol


class ProductAnalyticsPort(Protocol):
    """이벤트를 남긴다."""

    def track(self, event: str, properties: Mapping[str, object]) -> None:
        """이벤트 하나를 남긴다. **예외를 올리지 않고 기다리게 하지 않는다.**

        이름과 속성 이름은 부르는 코드에 **글자 그대로** 적는다. 변수로 넘기면 선언 밖의 이름을
        CI가 찾지 못하므로 검사기(`scripts/check_product_events.py`)가 거절한다.
        """
        ...

    def close(self) -> None:
        """남은 것을 정해진 시간 안에서만 보내고 끝낸다."""
        ...
