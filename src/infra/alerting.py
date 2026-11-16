"""`AlertPort`의 구현 — 웹훅 하나로 보낸다.

## 왜 `scripts/orchestration/notifications.py`를 쓰는가

보내는 쪽이 셋이다: DAG 작업, 배포 검증, 그리고 이 서버. 앞의 둘은 **이 저장소의 의존성을 쓸 수
없다**(오케스트레이터 환경이 따로다 — `requirements-airflow.txt`). 그래서 그 모듈은 표준
라이브러리만으로 지어져 있고, 세 곳이 같은 한 벌을 쓴다.

여기서 같은 일을 다시 구현하지 않는 이유: 모양(상자와 평문을 함께 보내기, 길이 상한에서
자르고 잘렸다고 남기기, 심각도별 색과 머리말)이 두 곳에 생기면 **한쪽만 고쳐진다.** 그 실패는
"받는 쪽에서 어떤 알림은 색이 없다" 같은 모습으로만 드러난다.

그 대가로 `src/`가 `scripts/`를 부르는 방향이 생긴다 — 이 저장소에서 유일한 자리다. 그 방향을
규칙에 적어 두고 검사기가 **이 파일만** 허용한다(`scripts/checks/layer_imports.py`). 적지 않으면
다음 사람이 "src가 scripts를 쓰는 전례가 있다"고 읽고 아무 데서나 부른다.
"""

from __future__ import annotations

from scripts.orchestration.notifications import Severity, WebhookTarget, notify
from src.core.ports.alerting import AlertDelivery, AlertLevel, AlertPort

#: 도메인의 심각도를 보내는 쪽의 심각도로 옮긴다. 두 열거형을 하나로 합치지 않는 이유:
#: 도메인이 받는 쪽의 표현(색·머리말)을 알게 되면 수단을 바꿀 때 도메인을 고쳐야 한다.
_LEVELS = {
    AlertLevel.FAILURE: Severity.FAILURE,
    AlertLevel.WARNING: Severity.WARNING,
}

_DELIVERIES = {
    "sent": AlertDelivery.SENT,
    "disabled": AlertDelivery.DISABLED,
    "failed": AlertDelivery.FAILED,
}


class WebhookAlerts(AlertPort):
    """주소가 비면 **조용히 꺼진다** — 그 사실은 값으로 돌려준다."""

    def __init__(self, url: str) -> None:
        self._target = WebhookTarget(url=url)

    def send(self, title: str, lines: list[str], level: AlertLevel) -> AlertDelivery:
        delivery = notify(self._target, title, lines, _LEVELS[level])
        return _DELIVERIES[delivery.value]
