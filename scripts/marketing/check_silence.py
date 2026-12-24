"""발행이 **아무 말도 하지 않았는지** 본다 — 돌지 못한 회차는 스스로 알릴 수 없다.

실행:
    python scripts/marketing/check_silence.py

왜 이 자리가 따로 있는가: 발행은 n8n이 돌리고 재시도까지 n8n이 맡는다. 그래서 Airflow는
"보냈다"까지만 알고, 회차가 **아예 돌지 못한** 경우(컨테이너가 안 떴다, 웹훅이 오지 않았다,
n8n이 죽어 있었다)는 코드가 돌지 않았으니 코드가 말할 수 없다. 그 침묵을 깨는 유일한 방법은
돌았다는 **흔적의 부재**를 보는 것이고, 흔적(쪽지)은 회차가 도는 기계에 남으므로 이 판단도
그 기계에서 돌아야 한다.

왜 이름이 `check_`가 아닌가: 관문이 아니다. 사람이 손대야 할 것을 알리는 자리이고, 침묵을
찾았을 때도 **종료 코드는 0**이다 — 0이 아니면 회차 실패 알림과 침묵 알림이 겹쳐 같은 사실이
두 번 온다.
"""

from __future__ import annotations

import argparse
import json
import logging
import pathlib
import sys
from datetime import UTC, datetime

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

from scripts.console import force_utf8_output  # noqa: E402
from scripts.env_file import load_env_file  # noqa: E402
from scripts.orchestration import links, notifications  # noqa: E402
from scripts.orchestration.marketing import (  # noqa: E402
    MARKETING_STATE_CONTAINER,
    RECEIPT_NAME,
    WATCH_FLAG_NOT_TURNED_ON,
    automation_webhook,
    silence_reason,
)
from src.shared.config.settings import get_settings  # noqa: E402
from src.shared.observability.logging_setup import configure_logging  # noqa: E402

#: 이 컨테이너에서 쪽지가 보이는 자리. 회차가 쓰는 자리와 **같은 상수**에서 만든다.
#:
#: 회차 모듈을 수입하지 않는 이유: 그 모듈은 저장소 코드와 발행 구현 전부를 끌고 들어온다.
#: 그러면 발행 쪽 수입이 깨지는 날 **그것을 지켜보는 이 검사가 함께 죽는다** — 감시자가
#: 감시 대상과 함께 넘어지면 감시가 아니다.
RECEIPT = pathlib.Path(MARKETING_STATE_CONTAINER) / RECEIPT_NAME


def _receipt() -> dict[str, object] | None:
    """쪽지를 읽는다. 없거나 깨졌으면 **없는 것으로 본다** — 둘 다 "돌았다는 증거가 없다"다."""
    try:
        return dict(json.loads(RECEIPT.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None


def main(argv: list[str] | None = None) -> int:
    force_utf8_output()
    load_env_file()
    settings = get_settings()
    # 로그 모양을 **인자를 보기 전에** 세운다. 감시가 말한 것을 기계의 로그에서 찾을 수
    # 없으면 감시가 아니다.
    configure_logging(settings)
    # 인자를 **받지 않는다.** 그래도 파서를 두는 이유: 틀린 인자로 불렸을 때 일을 시작하기
    # 전에 거절해야 한다 — 거절하지 않으면 그 호출이 알림을 한 번 보낸다.
    parser = argparse.ArgumentParser(description="발행 회차가 아예 돌지 못한 침묵을 본다")
    parser.add_argument(
        WATCH_FLAG_NOT_TURNED_ON,
        action="store_true",
        help="발행을 아직 켜지 않았다 — 감시할 회차가 없으므로 조용히 끝낸다",
    )
    args = parser.parse_args(argv)
    if args.not_turned_on:
        # 깨우는 작업도 같은 이유로 건너뛴다. 사람이 **일부러 꺼 둔** 상태를 두고 매일
        # 알리면, 그 알림은 며칠 안에 무시되고 그 무시는 진짜 실패에도 이어진다.
        print("[marketing] 발행을 아직 켜지 않았다 — 감시할 회차가 없다")
        return 0
    reason = silence_reason(_receipt(), now=datetime.now(UTC))
    if not reason:
        print("[marketing] 발행이 제때 보고했다 — 알리지 않는다")
        return 0

    print(f"[marketing] 침묵: {reason}")
    notifications.automation_report(
        notifications.WebhookTarget.of(
            settings,
            url=automation_webhook(
                automation=settings.automation_webhook_url,
                failure=settings.failure_webhook_url,
            ),
        ),
        logging.getLogger("marketing"),
        title="마케팅 발행이 보고하지 않았다",
        lines=[
            reason,
            "",
            "**무엇을 봐야 하나**",
            "- n8n 실행 기록에 그 회차가 있는가(없으면 웹훅이 오지 않았다)",
            "- 있는데 실패했는가(있으면 n8n이 재시도를 다 썼다)",
        ],
        links=[
            links.n8n_execution(settings.n8n_base_url, execution_id="list"),
            links.airflow_run(settings.airflow_base_url, dag_id="publish_marketing", run_id=""),
            links.repo_file(settings.repo_base_url, path="scripts/marketing/check_silence.py"),
        ],
        severity=notifications.Severity.FAILURE,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
