"""하루에 한 번, **어제 무슨 일이 있었는가**를 한 장으로 보낸다.

실행:
    python scripts/daily_digest.py            # 지난 24시간
    python scripts/daily_digest.py --hours 48

종료 코드: 보내지 못하면 1, 보냈거나 주소가 없어 꺼진 상태면 0. 못 보낸 것을 0으로 끝내면 이
진입점을 깨우는 회차가 매일 초록이고 채널만 비어 있다 — 그 상태가 이 요약이 막으려는 것이다.

## 왜 성공도 알리는가

실패만 알리면 **조용한 채널이 두 가지를 뜻한다**: 아무 일도 없었다, 또는 알리는 길이 고장났다.
이 저장소는 뒤쪽을 실제로 겪었다 — 받는 쪽이 기본 `User-Agent`를 막아 모든 알림이 거절당하는
동안, 채널이 비어 있어서 사람은 "알릴 일이 없었다"로 읽었다. 그 상태가 오래 유지됐다.

하루 한 장이 오면 **그 장이 오지 않는 것 자체가 신호**가 된다. 매 회차를 알리는 쪽과 다르다:
회차마다 알리면 채널이 시끄러워 실패가 물에 묻는다.

## 왜 감사 원장을 세는가

로그는 기계마다 따로 쌓여 세 곳을 열어야 하고, 기계를 갈아 끼우면 사라진다. 감사 원장은 세
기계의 경계 기록을 한 곳에 같은 모양으로 모은다 — 세는 일은 그 원장이 가장 잘한다.

## 왜 이 자리에서 비용이 들지 않는가

세는 일만 한다. 외부 모델을 부르지 않고 저장소를 한 번 집계한다 — 그래서 예정 실행을 둘 수
있다(조합 시험 회차는 질문마다 모델을 불러서 사람이 눌러야 돈다).
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402
from scripts.orchestration.notifications import (  # noqa: E402
    Delivery,
    LinkBases,
    Severity,
    WebhookTarget,
    notify,
    readiness,
)
from src.core.types.audit_event import AuditKind, AuditOutcome  # noqa: E402
from src.infra.db import get_batch_db  # noqa: E402
from src.infra.repositories.audit_repository import AuditRepository  # noqa: E402
from src.shared.config import get_settings  # noqa: E402
from src.shared.observability.logging_setup import configure_logging  # noqa: E402

force_utf8_output()

_KST = ZoneInfo("Asia/Seoul")

#: 요약이 덮는 시간(시). 하루에 한 번 돌 때 빈 틈이 생기지 않게 24보다 약간 넉넉히 둔다 —
#: 정확히 24면 전날 요약과 이번 요약 사이에 몇 분이 비고, 그 틈에 난 사건이 두 요약 모두에서
#: 빠진다.
DEFAULT_HOURS = 25

#: 요약에 이름까지 적는 실패의 수 상한. 넘기면 수만 적는다 — 실패가 쏟아진 날 요약이 실패
#: 목록으로만 채워지면, 그 장에서 읽어야 할 다른 수치가 밀려난다.
MAX_NAMED_FAILURES = 10


def _window(hours: int) -> datetime:
    return datetime.now(_KST) - timedelta(hours=hours)


def build_lines(tally: dict[str, int], failures: list[tuple[str, str]], hours: int) -> list[str]:
    """보낼 글. **세지 못한 것과 0을 가른다.**

    기록이 하나도 없으면 "조용했다"가 아니라 **기록이 비었다**고 적는다. 둘은 전혀 다른 상황이다 —
    뒤쪽은 감사 기록을 쓰는 길이 끊긴 것이고, 그러면 이 요약 자체가 아무것도 말하지 않는다.
    """
    if not tally:
        return [
            f"지난 {hours}시간의 감사 기록이 **하나도 없다.**",
            "회차가 없었던 것일 수도 있고, 기록을 남기는 길이 끊긴 것일 수도 있다 —",
            "둘을 가리려면 그 기계의 컨테이너 로그를 본다.",
        ]
    lines = [f"지난 {hours}시간 요약"]
    for kind in AuditKind:
        counts = {
            outcome.value: tally.get(f"{kind.value}:{outcome.value}", 0) for outcome in AuditOutcome
        }
        if not any(counts.values()):
            continue
        started, ok, failed = counts["started"], counts["ok"], counts["failed"]
        unfinished = max(started - ok - failed, 0)
        piece = f"· {kind.value}: 성공 {ok} · 실패 {failed}"
        if unfinished:
            # 끝이 없는 회차는 **가장 조용한 실패**다. 프로세스가 죽거나 기계가 재부팅되면
            # 끝을 적을 기회가 없고, 세지 않으면 그 회차는 없었던 것이 된다.
            piece += f" · 끝나지 않음 {unfinished}"
        lines.append(piece)
    if failures:
        lines.append("")
        lines.append("실패한 것:")
        lines += [f"· {action} ({trace_id})" for action, trace_id in failures[:MAX_NAMED_FAILURES]]
        if len(failures) > MAX_NAMED_FAILURES:
            lines.append(f"· … 그리고 {len(failures) - MAX_NAMED_FAILURES}건 더")
    return lines


def _failures(repository: AuditRepository, since: datetime) -> list[tuple[str, str]]:
    """실패한 경계의 이름과 **찾아갈 식별자**. 식별자가 없으면 요약이 손잡이를 잃는다."""
    return [
        (event.action, event.trace_id)
        for event in repository.since(since, limit=500)
        if event.failed
    ]


def main(argv: list[str] | None = None) -> int:
    settings = get_settings()
    # 로그 모양과 추적 식별자를 **인자를 보기 전에** 세운다. 인자가 틀려 바로 끝나는 길에서도
    # 그 사유가 거를 수 있는 줄로 남아야 한다 — 부르지 않으면 요약을 못 보낸 날의 사유가
    # 식별자 없는 줄로만 남고, 알림이 들고 온 글자로 그 줄을 찾을 수 없다.
    configure_logging(settings)
    parser = argparse.ArgumentParser(description="하루 요약을 보낸다")
    parser.add_argument("--hours", type=int, default=DEFAULT_HOURS)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="보내지 않고 글만 출력한다(사람이 모양을 확인하는 길)",
    )
    args = parser.parse_args(argv)
    if args.hours < 1:
        parser.error("hours는 1 이상입니다.")

    repository = AuditRepository(get_batch_db())
    since = _window(args.hours)
    tally = repository.tally(since)
    failures = _failures(repository, since)
    lines = build_lines(tally, failures, args.hours)

    if args.dry_run:
        print("\n".join(lines))
        return 0

    # 실패가 있었으면 **경고 색**으로 보낸다. 성공 색으로 보내면 "요약이 왔다"는 안심이
    # 실패를 덮는다 — 색을 보고 판단할 수 있어야 색이 뜻을 갖는다.
    severity = Severity.WARNING if failures else Severity.SUCCESS
    target = WebhookTarget(url=settings.failure_webhook_url, bases=LinkBases.of(settings))
    print(readiness(target))
    delivery = notify(target, "하루 요약", lines, severity)
    print(f"[daily_digest] {delivery.value}")
    # **보내기 실패를 성공으로 끝내지 않는다.** 이 회차가 있는 이유가 "알리는 길이 고장난 것"을
    # 드러내는 것인데, 못 보낸 날에도 0을 돌려주면 그 회차가 매일 초록이고 채널은 비어 있다 —
    # 받는 쪽이 보내는 쪽의 이름을 막아 모든 알림이 사라진 일이 실제로 있었고, 그때 사람은
    # 조용한 채널을 "알릴 일이 없었다"로 읽었다.
    #
    # 주소가 없어 꺼진 것(로컬·CI의 정상)과 가르는 이유: 그쪽을 실패로 보면 주소를 넣지 않은
    # 환경에서 이 진입점이 늘 빨갛고, 그러면 빨간불이 뜻을 잃는다.
    if delivery is Delivery.FAILED:
        print(
            "[daily_digest] 하루 요약을 보내지 못했다 — 알리는 길이 고장났을 수 있다",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
