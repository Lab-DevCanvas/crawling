"""`AlertPort`의 구현 — 웹훅 하나로 보낸다.

## 왜 `scripts/orchestration/`의 모듈들을 쓰는가

보내는 쪽이 셋이다: DAG 작업, 배포 검증, 그리고 이 서버. 앞의 둘은 **이 저장소의 의존성을 쓸 수
없다**(오케스트레이터 환경이 따로다 — `requirements-airflow.txt`). 그래서 그 모듈들은 표준
라이브러리만으로 지어져 있고, 세 곳이 같은 한 벌을 쓴다.

여기서 같은 일을 다시 구현하지 않는 이유: 모양(상자와 평문을 함께 보내기, 길이 상한에서
자르고 잘렸다고 남기기, 심각도별 색과 머리말, **역추적을 요약과 전문으로 가르기**, 비밀값
가리기)이 두 곳에 생기면 **한쪽만 고쳐진다.** 그 실패는 "받는 쪽에서 어떤 알림은 역추적이
없다" 같은 모습으로만 드러난다 — 실제로 그 상태였다.

그 대가로 `src/`가 `scripts/`를 부르는 방향이 생긴다 — 이 저장소에서 유일한 자리다. 그 방향을
규칙에 적어 두고 검사기가 **이 파일만** 허용한다(`scripts/checks/layer_imports.py`). 적지 않으면
다음 사람이 "src가 scripts를 쓰는 전례가 있다"고 읽고 아무 데서나 부른다.

## 가리기는 이미 있는 한 벌을 쓴다

역추적에는 접속 문자열이나 열쇠가 그대로 실릴 수 있다. 이 저장소에는 그것을 지우는 자리가 이미
있다(`src/shared/secret_scrub.py`) — 설정에 들어 있는 실제 값을 알고, 쿼리에 실린 열쇠와
인코딩된 꼴까지 잡는다. 여기서 가릴 값의 목록을 따로 적으면 **그 목록이 설정보다 늙는다**:
새 열쇠를 설정에 더한 날 알림으로만 그 값이 새어 나가고, 그 사실은 아무것도 실패시키지 않는다.

보내는 쪽(`scripts/orchestration/diagnostics.py`)은 오케스트레이터 환경에서도 돌아야 해서 그
한 벌을 불러올 수 없다. 그래서 그쪽은 **가리는 함수를 인자로 받고**, 이 자리가 넘긴다.

가리기는 보안 경계가 아니다. 빠뜨릴 수 있고, 그래서 받는 채널을 공개된 곳에 두어서는 안 된다.
"""

from __future__ import annotations

from scripts.orchestration.diagnostics import exception_report
from scripts.orchestration.notifications import (
    Attachment,
    LinkBases,
    Severity,
    WebhookTarget,
    notify,
)
from src.core.ports.alerting import AlertAttachment, AlertDelivery, AlertLevel, AlertPort
from src.shared.config import Settings
from src.shared.secret_scrub import scrub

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

    def __init__(self, url: str, *, bases: LinkBases | None = None) -> None:
        self._target = WebhookTarget(url=url, bases=bases or LinkBases())

    @classmethod
    def from_settings(cls, settings: Settings) -> WebhookAlerts:
        """설정에서 보낼 곳과 **찾아갈 자리의 뿌리 주소**를 함께 받는다 — 앱 조립 지점이 쓴다."""
        return cls(settings.failure_webhook_url, bases=LinkBases.of(settings))

    def send(
        self,
        title: str,
        lines: list[str],
        level: AlertLevel,
        *,
        attachments: tuple[AlertAttachment, ...] = (),
        trace_id: str = "",
    ) -> AlertDelivery:
        delivery = notify(
            self._target,
            title,
            lines,
            _LEVELS[level],
            attachments=tuple(Attachment(name=one.name, text=one.text) for one in attachments),
            trace_id=trace_id,
        )
        return _DELIVERIES[delivery.value]

    def send_exception(
        self,
        title: str,
        exc: BaseException,
        level: AlertLevel,
        *,
        context: tuple[str, ...] = (),
        trace_id: str = "",
    ) -> AlertDelivery:
        """역추적을 요약과 전문으로 갈라 보낸다 — 전문은 **파일로** 붙는다."""
        report = exception_report(exc, scrub=scrub, context=context)
        delivery = notify(
            self._target,
            title,
            [*context, *report.summary],
            _LEVELS[level],
            attachments=(Attachment(name=report.filename, text=report.full),),
            trace_id=trace_id,
            signature=report.signature,
        )
        return _DELIVERIES[delivery.value]
