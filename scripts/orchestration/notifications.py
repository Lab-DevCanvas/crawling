"""
실패를 사람에게 보낸다 — 웹훅 하나로.

## 왜 표준 라이브러리만 쓰는가

보내는 쪽이 둘이다: DAG 작업과, 밖에서 도는 배포 검증. DAG 작업은 **이 저장소의 의존성을 쓸 수
없다**(오케스트레이터 환경이 따로다 — `requirements-airflow.txt` 참고). 그래서 두 쪽이 같은
코드를 쓰려면 표준 라이브러리로만 만들어야 한다. 같은 일을 두 벌 만들면 한쪽만 고쳐진다.

## 보내기 실패가 작업을 실패시키지 않는다

알림은 **결과를 알리는 수단**이고 결과 자체가 아니다. 웹훅이 죽었다고 수집 회차를 실패로
기록하면, 고칠 곳이 아닌 곳에 빨간불이 켜지고 "수집이 실패했다"는 거짓이 이력에 남는다.
그래서 보내기 결과를 **값으로 돌려준다** — 부르는 쪽이 로그에 남기고 넘어간다.

## 주소가 없으면 조용히 꺼진다 — 그 사실을 말한다

주소를 넣지 않은 환경(로컬, CI)에서 알림을 시도하면 매번 실패가 쌓인다. 그래서 주소가 비면
아무것도 하지 않는다. 다만 **꺼진 것과 보낸 것을 구별해서 돌려준다** — 구별하지 않으면 "실패가
없다"와 "알림이 꺼져 있었다"를 읽는 사람이 가를 수 없고, 꺼진 줄 모르고 조용한 화면을 믿게 된다.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from enum import Enum
from typing import Final

#: 받는 쪽이 한 번에 받는 글의 길이 상한. 넘기면 보내기가 거절된다.
#:
#: 자르는 쪽을 택한 이유: 길다는 이유로 **아무것도 보내지 않는 쪽**이 더 나쁘다. 실패가
#: 열세 소스에서 한꺼번에 나면 그 글이 길어지는데, 그때가 바로 알림이 필요한 순간이다.
MAX_CONTENT = 1900

#: 잘렸다는 사실을 남기는 꼬리. 잘린 글을 전부로 읽으면 남은 실패를 못 본다.
TRUNCATION_MARK: Final = "\n… (줄임)"

#: 보내기에 쓰는 제한 시간(초). 오래 매달려 있으면 작업이 끝나지 않는다.
TIMEOUT_SECONDS: Final = 10


class Delivery(Enum):
    """보내기 결과."""

    SENT = "sent"
    #: 주소가 없어 보내지 않았다. 실패가 아니다.
    DISABLED = "disabled"
    #: 보내려 했으나 실패했다. **부르는 쪽을 실패시키지 않는다.**
    FAILED = "failed"


@dataclass(frozen=True)
class WebhookTarget:
    """보낼 곳. 주소가 비면 꺼진 것이다."""

    url: str

    @property
    def enabled(self) -> bool:
        return bool(self.url.strip())


def build_content(title: str, lines: list[str]) -> str:
    """보낼 글. 길면 자르고 **잘렸다는 사실을 남긴다.**"""
    body = "\n".join([f"**{title}**", *lines])
    if len(body) <= MAX_CONTENT:
        return body
    return body[: MAX_CONTENT - len(TRUNCATION_MARK)] + TRUNCATION_MARK


def _post(url: str, content: str) -> None:
    request = urllib.request.Request(  # noqa: S310 - 주소는 배포 환경이 넣는 값이다
        url,
        data=json.dumps({"content": content}, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS):  # noqa: S310
        return


def notify(target: WebhookTarget, title: str, lines: list[str]) -> Delivery:
    """실패를 보낸다. **예외를 올리지 않는다** — 이유는 머리말에 있다."""
    if not target.enabled:
        return Delivery.DISABLED
    try:
        _post(target.url.strip(), build_content(title, lines))
    except (urllib.error.URLError, OSError, ValueError):
        return Delivery.FAILED
    return Delivery.SENT


def readiness(target: WebhookTarget) -> str:
    """지금 알림이 켜져 있는지 사람이 읽을 한 줄.

    꺼진 이유를 **준비 상태로 내보내는** 이유: 주소가 비면 조용히 꺼지므로, 꺼진 줄 모르고
    "실패가 없다"고 읽을 수 있다. 조용한 화면이 둘 중 무엇인지 말해 주는 자리가 필요하다.
    """
    if target.enabled:
        return "알림: 켜짐"
    return "알림: 꺼짐 — 받을 주소가 설정되지 않았다. 설정하면 다시 켜진다"
