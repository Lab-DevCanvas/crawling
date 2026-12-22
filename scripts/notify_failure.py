"""실패 하나를 사람에게 보낸다 — 셸과 워크플로가 부르는 진입점.

실행:
    python scripts/notify_failure.py --title "RAG 배포 실패" --line "되돌렸다: health 실패"

실제 보내는 일은 `scripts/orchestration/notifications.py`가 한다(표준 라이브러리만 쓰는 한 벌).
여기 있는 것은 그 함수를 셸에서 부를 수 있게 하는 껍데기다. 주소는 설정 한 곳에서 읽는다.

## 왜 셸에서 부를 진입점이 필요한가

배포 스크립트와 워크플로는 파이썬 함수를 부를 수 없고, `python -c`에 여러 줄을 넘기는 방식은
이 저장소에서 이미 사고를 냈다(원격 명령 안의 따옴표와 줄바꿈이 조용히 인자를 뭉친다 —
`tests/unit/test_deploy_rehearsal.py`가 그래서 생겼다). 진입점을 두면 그 자리에 인자만 넘긴다.

## 보내지 못해도 **0으로 끝난다**

이 명령이 실패를 알리는 자리에서 불리기 때문이다. 알림이 실패해 종료 코드가 1이 되면, 원래
실패 위에 "알림도 실패"가 덮여 사람이 보는 사유가 바뀐다. 보낸 결과는 출력으로만 남긴다.

주소가 비면 조용히 꺼진다 — 그 사실도 출력한다(꺼진 것과 보낸 것을 구별하지 않으면, 꺼진 줄
모르고 조용한 화면을 믿게 된다).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# 직접 실행하면 `sys.path[0]`이 이 파일의 폴더가 되어 `scripts.` 꼴의 import가 실패한다
# (cwd와 무관하게 늘 재현된다 — 배포 스크립트와 워크플로가 실제로 이렇게 부른다).
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.console import force_utf8_output  # noqa: E402
from scripts.orchestration.notifications import (  # noqa: E402
    LinkBases,
    Severity,
    WebhookTarget,
    notify,
)
from src.shared.config import get_settings  # noqa: E402

# 한국어를 출력한다 — 부르지 않으면 윈도우 콘솔에서 그 출력이 죽고, 하던 일은 끝났는데 종료
# 코드만 1이 된다(이 저장소의 하드 규칙).
force_utf8_output()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="실패를 웹훅으로 알린다")
    parser.add_argument("--title", required=True, help="알림 제목")
    parser.add_argument(
        "--line",
        action="append",
        default=[],
        help="본문 한 줄(여러 번 줄 수 있다)",
    )
    parser.add_argument(
        "--warning",
        action="store_true",
        help="실패가 아니라 경고로 보낸다(색과 머리말이 달라진다)",
    )
    args = parser.parse_args(argv)

    # 주소는 설정 한 곳에서 읽는다(`FAILURE_WEBHOOK_URL`). 이 진입점은 CI 러너와 개발기에서
    # 불리고 그곳에는 설정 계층이 있다 — 기계 안에서 도는 감시는 이 파일을 쓰지 않는다.
    settings = get_settings()
    target = WebhookTarget(url=settings.failure_webhook_url, bases=LinkBases.of(settings))
    severity = Severity.WARNING if args.warning else Severity.FAILURE
    delivery = notify(target, args.title, args.line, severity)
    print(f"[notify_failure] {delivery.value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
