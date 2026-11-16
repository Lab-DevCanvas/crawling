"""사람에게 **지금 봐야 하는 일**을 알리는 계약.

## 왜 Port인가

알리는 수단(웹훅, 메일, 아무것도 안 함)은 바뀔 수 있고, 알릴지 말지를 판단하는 쪽은 그 수단을
알 필요가 없다. 도메인은 "이것은 사람이 봐야 한다"만 말하고, 어디로 어떻게 가는지는 조립
지점이 고른다.

## 보내기 실패가 부르는 쪽을 실패시키지 않는다

알림은 **결과를 알리는 수단**이고 결과 자체가 아니다. 웹훅이 죽었다고 요청을 실패로 바꾸면,
고칠 곳이 아닌 곳에 빨간불이 켜진다. 그래서 구현은 예외를 올리지 않고 **보냈는지를 값으로**
돌려준다 — 부르는 쪽이 로그에 남기고 넘어간다.

꺼진 것과 보낸 것을 구별하는 이유: 구별하지 않으면 "알릴 일이 없었다"와 "알림이 꺼져
있었다"를 읽는 사람이 가를 수 없고, 꺼진 줄 모르고 조용한 화면을 믿게 된다.
"""

from __future__ import annotations

from enum import Enum
from typing import Protocol


class AlertDelivery(Enum):
    """보내기 결과."""

    SENT = "sent"
    #: 보낼 곳이 설정되지 않아 보내지 않았다. **실패가 아니다.**
    DISABLED = "disabled"
    #: 보내려 했으나 실패했다. 부르는 쪽을 실패시키지 않는다.
    FAILED = "failed"


class AlertLevel(Enum):
    """그 알림이 무엇인가 — 받는 쪽의 색과 머리말이 여기서 나온다."""

    #: 사람이 손을 써야 한다.
    FAILURE = "failure"
    #: 알아야 하지만 지금 당장 손쓸 일은 아니다.
    WARNING = "warning"


class AlertPort(Protocol):
    """알림 한 건을 보낸다."""

    def send(self, title: str, lines: list[str], level: AlertLevel) -> AlertDelivery:
        """제목과 본문 줄들을 보낸다. **예외를 올리지 않는다.**"""
        ...
