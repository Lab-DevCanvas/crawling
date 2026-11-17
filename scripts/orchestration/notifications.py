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

## 한 눈에 읽히게 보내되, 평문도 함께 보낸다

받는 쪽이 디스코드면 색과 제목이 붙은 상자(embed)로 읽는 것이 훨씬 빠르다 — 실패인지 경고인지
성공인지를 글을 읽기 전에 안다. 그런데 상자만 보내면 **그 모양을 모르는 받는 쪽에는 아무것도
보이지 않는다.** 그래서 한 줄 평문을 함께 보낸다: 상자를 아는 쪽은 상자로 읽고, 모르는 쪽은 그
한 줄로 읽는다. 받는 쪽을 바꿀 때 이 모듈을 고치지 않아도 된다.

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
from logging import Logger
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


class Severity(Enum):
    """그 알림이 **무엇인가.** 색과 머리말이 여기서 나온다.

    왜 값으로 두는가: 색을 부르는 쪽에서 정하게 하면 자리마다 다른 색이 붙고, 그러면 색이
    아무 뜻도 갖지 않는다 — 받는 사람이 색을 보고 판단할 수 없게 된다.
    """

    #: 사람이 손을 써야 한다.
    FAILURE = "failure"
    #: 알아야 하지만 회차는 끝났다(미뤄짐, 포기, 큐에 남음).
    WARNING = "warning"
    #: 끝났다는 사실만 알린다.
    SUCCESS = "success"


#: 심각도별 상자 색과 앞머리.
#:
#: 글자를 함께 두는 이유: 색을 못 보는 경우(평문으로 읽는 받는 쪽, 색각 차이)에도 **같은 구분이
#: 전달되어야** 한다. 색만 두면 그 구분이 일부 사람에게 사라진다.
_PRESENTATION: Final[dict[Severity, tuple[int, str]]] = {
    Severity.FAILURE: (0xD93025, "[실패]"),
    Severity.WARNING: (0xF9AB00, "[경고]"),
    Severity.SUCCESS: (0x1E8E3E, "[완료]"),
}

#: 상자 본문의 길이 상한.
#:
#: `MAX_CONTENT`와 숫자가 다른 이유: 받는 쪽이 평문과 상자에 **서로 다른 상한**을 둔다. 같은
#: 것에 숫자가 둘인 것이 아니라, 서로 다른 두 제약이다.
MAX_DESCRIPTION: Final = 3900


def _truncated(body: str, limit: int) -> str:
    """상한을 넘기면 자르고 **잘렸다는 사실을 남긴다.**

    자르는 쪽을 택한 이유는 `MAX_CONTENT`에 적혀 있다 — 길다는 이유로 아무것도 보내지 않는
    쪽이 더 나쁘다.
    """
    if len(body) <= limit:
        return body
    return body[: limit - len(TRUNCATION_MARK)] + TRUNCATION_MARK


def build_content(title: str, lines: list[str]) -> str:
    """평문으로 읽는 받는 쪽에 보낼 글."""
    return _truncated("\n".join([f"**{title}**", *lines]), MAX_CONTENT)


def build_payload(title: str, lines: list[str], severity: Severity) -> dict[str, object]:
    """보낼 몸통 — 상자와 평문을 **함께** 담는다.

    평문은 한 줄로 줄인다. 상자를 아는 받는 쪽에서는 그 한 줄이 상자 위에 짧게 붙고, 모르는
    쪽에서는 그것만 보인다. 자세한 내용은 상자 본문에 둔다.
    """
    color, prefix = _PRESENTATION[severity]
    return {
        "content": _truncated(f"{prefix} {title}", MAX_CONTENT),
        "embeds": [
            {
                "title": f"{prefix} {title}",
                "description": _truncated("\n".join(lines), MAX_DESCRIPTION),
                "color": color,
            }
        ],
    }


#: 보내는 쪽을 밝히는 이름. **이것이 없으면 받는 쪽이 거절한다.**
#:
#: 실제로 그랬다: 이 저장소의 알림은 한 번도 도착한 적이 없었다. 받는 쪽 앞단(CDN)이 기본
#: `User-Agent`를 막아 `HTTP 403 error code 1010`으로 거절했고, 보내는 쪽은 그것을 "보내기
#: 실패"로만 기록했다 — 수집·배포·검증의 모든 알림이 조용히 사라졌고, 채널이 비어 있어서
#: 사람은 "알릴 일이 없었다"로 읽었다.
#:
#: 이름에 저장소·사람·연락처를 적지 않는다. 받는 쪽이 요구하는 것은 "자동 클라이언트임을
#: 밝히는 이름"이고, 그 이상은 바깥에 내보낼 이유가 없다.
USER_AGENT: Final = "alert-relay/1.0"


def _post(url: str, payload: dict[str, object]) -> None:
    request = urllib.request.Request(  # noqa: S310 - 주소는 배포 환경이 넣는 값이다
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS):  # noqa: S310
        return


def notify(
    target: WebhookTarget,
    title: str,
    lines: list[str],
    severity: Severity = Severity.FAILURE,
) -> Delivery:
    """알림을 보낸다. **예외를 올리지 않는다** — 이유는 머리말에 있다.

    심각도의 기본값이 실패인 이유: 지금 부르는 자리가 전부 실패를 알리고, 기본값이 그보다
    약하면 **실제 실패가 경고로 보이는** 쪽으로 조용히 기울어진다.
    """
    if not target.enabled:
        return Delivery.DISABLED
    try:
        _post(target.url.strip(), build_payload(title, lines, severity))
    except (urllib.error.URLError, OSError, ValueError):
        return Delivery.FAILED
    return Delivery.SENT


def fail_with_alert(target: WebhookTarget, title: str, reason: str, logger: Logger) -> None:
    """사유가 있으면 **보내고 나서** 실패로 올린다. 없으면 아무것도 하지 않는다.

    ## 왜 이 순서가 한 곳에 있어야 하는가

    순서를 틀리면 알림이 나가지 않는다 — 먼저 올리면 그 작업이 그 자리에서 끝난다. 그런데 이
    순서는 **판정하는 모든 자리에서 반복된다**(수집·색인·전수 색인). 자리마다 적으면 자리마다
    틀릴 수 있고, 그걸 막으려면 자리마다 검사를 둬야 한다.

    여기 두면 **한 곳만 맞으면 된다.** 부르는 쪽은 사유를 만들고 넘기기만 하므로 배선에 분기가
    생기지 않는다 — 배선에 판단이 쌓이는 것을 막는 규칙과도 맞는다.

    보내기 결과를 로그에 남기는 이유: 주소가 비면 조용히 꺼지므로, 꺼진 줄 모르고 "실패가
    없다"고 읽는 일을 막아야 한다.
    """
    if not reason:
        return
    logger.warning("%s 알림: %s", title, notify(target, title, [reason]).value)
    raise RuntimeError(reason)


def crash_alert(target: WebhookTarget, logger: Logger):
    """작업이 **예외로 죽을 때** 보낼 콜백을 만든다.

    ## 왜 판정만으로 부족한가

    알림이 판정 작업 안에만 있으면, **판정이 돌지 않는 실패는 아무 알림도 내지 않는다.** 앞
    작업이 예외로 죽으면 판정은 기본 규칙(앞이 전부 성공해야 돈다)에 따라 건너뛰어지고, 그러면
    보낼 자리가 사라진다.

    그 경로로 죽는 것이 오히려 **더 심한 실패**다: 접속 수단이 없거나 인증이 끊겼거나 제한
    시간을 넘긴 경우이고, 판정 실패(수집 결과가 나빴다)보다 손을 써야 할 일이 크다. 가장 큰
    실패 부류가 알림 밖에 있었다.

    오케스트레이터가 이 함수를 작업 맥락과 함께 부른다. 그 맥락에서 **작업 이름만** 꺼내 쓴다 —
    더 꺼내면 오케스트레이터 판 올림에 따라 깨지고, 깨진 알림은 안 오는 알림과 같다.
    """

    def send(context: object) -> None:
        task_id, dag_id = _identify(context)
        notify(
            target,
            f"{dag_id} 작업이 죽었다",
            [
                f"작업 `{task_id}`가 예외로 끝났다 — 판정까지 가지 못했다.",
                "접속 수단·인증·제한 시간을 먼저 본다. 자세한 사유는 그 작업의 로그에 있다.",
            ],
        )
        logger.warning("작업 크래시 알림: %s / %s", dag_id, task_id)

    return send


def _identify(context: object) -> tuple[str, str]:
    """작업 맥락에서 작업·DAG 이름을 꺼낸다. 꺼내지 못해도 **보내기는 한다.**

    이름을 못 읽었다는 이유로 알림을 포기하면, 맥락의 모양이 바뀐 날 알림이 통째로 사라진다 —
    그 사실은 아무것도 실패시키지 않으므로 아무도 모른다.
    """
    if isinstance(context, dict):
        instance = context.get("task_instance")
        task_id = getattr(instance, "task_id", "") or str(context.get("task", "알 수 없음"))
        dag_id = getattr(instance, "dag_id", "") or str(context.get("dag", "알 수 없음"))
        return str(task_id), str(dag_id)
    return "알 수 없음", "알 수 없음"


def readiness(target: WebhookTarget) -> str:
    """지금 알림이 켜져 있는지 사람이 읽을 한 줄.

    꺼진 이유를 **준비 상태로 내보내는** 이유: 주소가 비면 조용히 꺼지므로, 꺼진 줄 모르고
    "실패가 없다"고 읽을 수 있다. 조용한 화면이 둘 중 무엇인지 말해 주는 자리가 필요하다.
    """
    if target.enabled:
        return "알림: 켜짐"
    return "알림: 꺼짐 — 받을 주소가 설정되지 않았다. 설정하면 다시 켜진다"
