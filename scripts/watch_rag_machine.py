"""그 기계가 **죽어가는 중인지** 기계 안에서 보고, 그렇다면 알린다.

실행(그 기계에서, systemd 타이머가 부른다):
    FAILURE_WEBHOOK_URL=... /usr/bin/python3 /opt/taco-rag-maintenance/watch_rag_machine.py

실제 로직 위치: 이 파일이 전부다 — 판단이 `docker`·`df`의 출력 모양에 묶여 있어 떼어 낼 자리가
없고, 그 기계에는 이 저장소의 의존성이 없다(표준 라이브러리만 쓴다).

## 왜 기계 안에서 보는가

밖에서 `/health`를 찍으면 **이미 죽은 것**만 안다. 죽어가는 과정(컨테이너가 재시작을 반복한다,
디스크가 차 간다, 메모리 상한에 계속 부딪힌다)은 바깥에서 보이지 않고, 그때가 손을 쓸 수 있는
유일한 구간이다.

대가는 분명하다 — **기계가 통째로 죽으면 이 알림도 나가지 못한다.** 그 경우는 배포 검증과
상시 검증이 바깥에서 잡는다. 둘은 서로의 빈자리를 덮는다.

## 왜 한 번에 한 건으로 묶어 보내는가

세 가지가 동시에 나빠지는 일은 흔하다(디스크가 차면 컨테이너가 죽는다). 항목마다 따로 보내면
같은 사건이 세 번 와서, 받는 사람이 세 개의 문제로 읽는다.

## 조용할 때는 아무것도 보내지 않는다

"괜찮다"를 주기적으로 보내면 채널이 그 글로 덮이고, 사람이 알림을 읽지 않게 된다. 이 기계가
살아 있다는 사실은 바깥의 상시 검증이 말한다.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

# 두 자리에서 돈다: 저장소 안(`scripts/watch_rag_machine.py`)과, 설치된 기계
# (`/opt/taco-rag-maintenance/watch_rag_machine.py`). 두 자리에서 **같은 경로로** 불러온다 —
# 배포가 보내는 한 벌을 저장소와 같은 디렉터리 모양으로 옮기고 설치본에만 패키지 표지를 만든다
# (`scripts/gcp_deploy_rag.sh`).
#
# 전에는 파일 둘을 이 스크립트 옆에 평평하게 놓고 두 이름을 모두 시도했다. 그 방식은 보내는 한
# 벌이 모듈 하나로 끝나는 동안만 버틴다 — 그 모듈이 다른 모듈을 부르기 시작하면 평평한 설치본
# 에서 불러오기가 깨지고, 그 깨짐은 타이머가 처음 도는 순간에만 드러난다.
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.console import force_utf8_output  # noqa: E402
from scripts.orchestration.diagnostics import NEWLINE, redact  # noqa: E402
from scripts.orchestration.error_events import ErrorEvents  # noqa: E402
from scripts.orchestration.notifications import (  # noqa: E402
    Attachment,
    LinkBases,
    Severity,
    WebhookTarget,
    notify,
)

# 한국어를 출력한다 — 부르지 않으면 윈도우 콘솔에서 그 출력이 죽는다(이 저장소의 하드 규칙).
force_utf8_output()

#: 봐야 하는 컨테이너. 없으면 그것도 알린다 — 내려 둔 것이 아니라 **죽어서 사라진** 경우가 있다.
WATCHED = ("taco-rag-pilot-api-1", "taco-rag-pilot-postgres-1", "taco-rag-pilot-mongo-1")

#: 디스크가 이만큼 차면 알린다. 85%인 이유: PostgreSQL이 쓸 자리를 잃으면 색인이 멈추고, 그
#: 멈춤은 "검색 결과가 조금 옛것"으로만 보인다 — 꽉 찬 뒤에 알면 늦다.
DISK_PERCENT = 85

#: 이 횟수 이상 재시작했으면 알린다. 1이 아닌 이유: 배포가 컨테이너를 바꿀 때 한 번은 정상이다.
RESTART_LIMIT = 3


def _docker(*arguments: str) -> str:
    """`docker`를 부르고 출력을 돌려준다. 실패하면 빈 문자열."""
    binary = shutil.which("docker")
    if binary is None:
        return ""
    try:
        completed = subprocess.run(  # noqa: S603 - 인자를 목록으로 넘긴다
            [binary, *arguments],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return completed.stdout.strip() if completed.returncode == 0 else ""


#: 문제가 된 컨테이너에서 들고 나가는 로그 줄 수.
#:
#: 왜 로그를 함께 보내는가: "상태가 exited다"만 오면 받는 사람이 할 수 있는 일이 그 기계에
#: 접속해 로그를 보는 것뿐이고, 그러면 이 알림이 하는 일이 깨우기밖에 없다. 죽은 이유는 그
#: 컨테이너의 마지막 줄들에 거의 항상 적혀 있다.
LOG_TAIL_LINES = 80


def container_logs(names: list[str]) -> str:
    """문제가 된 컨테이너들의 마지막 로그 — 이름으로 나눠 담는다.

    뭉쳐 두면 어느 컨테이너의 글인지 가릴 수 없다. 받지 못한 것도 그 사실을 적는다 — 빈 자리는
    "조용했다"로 읽히고, 그러면 사람이 엉뚱한 곳을 본다.
    """
    sections: list[str] = []
    for name in names:
        body = _docker("logs", "--tail", str(LOG_TAIL_LINES), name)
        sections += [f"=== {name} ===", body.strip() or "(로그를 받지 못했다)", ""]
    return redact(NEWLINE.join(sections))


def container_problems() -> list[str]:
    """컨테이너 쪽에서 **지금 나쁜 것**만 돌려준다."""
    problems = []
    for name in WATCHED:
        state = _docker("inspect", "-f", "{{.State.Status}} {{.RestartCount}}", name)
        if not state:
            problems.append(f"{name}: 조회할 수 없다(사라졌거나 docker가 답하지 않는다)")
            continue
        status, _, restarts = state.partition(" ")
        if status != "running":
            problems.append(f"{name}: 상태가 {status}다")
            continue
        if restarts.isdigit() and int(restarts) >= RESTART_LIMIT:
            problems.append(f"{name}: 재시작 {restarts}회 — 크래시 루프를 의심할 것")
    return problems


def disk_problems(path: str = "/") -> list[str]:
    """디스크가 차 가는지."""
    usage = shutil.disk_usage(path)
    percent = round(usage.used / usage.total * 100)
    if percent < DISK_PERCENT:
        return []
    free_gb = usage.free / 1024**3
    return [f"디스크 {percent}% 사용 중(남은 공간 {free_gb:.1f}GB) — 색인이 멈출 수 있다"]


def _names_of(problems: list[str]) -> list[str]:
    """문제 글에서 컨테이너 이름만 뽑는다 — 글의 앞머리가 그 이름이다.

    글을 거꾸로 읽는 것이 좋은 모양은 아니다. 그런데 이름과 사유를 따로 돌려주면 이 스크립트의
    모든 함수가 두 벌의 값을 들고 다녀야 하고, 그 기계에는 값 객체를 만들 만한 구조가 없다
    (판단이 `docker` 출력 모양에 묶여 있어 떼어 낼 자리가 없다 — 머리말 참고).
    """
    return [problem.split(":", 1)[0] for problem in problems if ":" in problem]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RAG 기계의 상태를 보고 나쁠 때만 알린다")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="보내지 않고 찾은 것만 출력한다",
    )
    args = parser.parse_args(argv)

    troubled = container_problems()
    problems = troubled + disk_problems()
    if not problems:
        print("[watch] 이상 없음 — 아무것도 보내지 않는다")
        return 0
    for problem in problems:
        print(f"[watch] {problem}")
    if args.dry_run:
        return 0
    # 주소는 환경에서 읽는다. 이 기계에는 이 저장소의 설정 계층을 올릴 의존성이 없다 —
    # 규칙이 말하는 "읽는 곳 하나"가 이 기계에서는 이 파일이다.
    target = WebhookTarget(
        url=os.environ.get("FAILURE_WEBHOOK_URL", ""),
        bases=LinkBases.from_mapping(os.environ),
        errors=ErrorEvents.from_mapping(os.environ),
    )
    # 컨테이너 쪽 문제가 있을 때만 로그를 받아 붙인다. 디스크만 차 가는 경우에는 로그가 사유를
    # 말해 주지 않고, 그때 로그를 받으면 **차 가는 디스크에 글을 더 쓰는** 일이 된다.
    attachments = (
        (Attachment(name="container-logs.txt", text=container_logs(_names_of(troubled))),)
        if troubled
        else ()
    )
    delivery = notify(
        target,
        "RAG 기계 상태 경고",
        problems,
        Severity.WARNING,
        attachments=attachments,
        track=True,
    )
    print(f"[watch] 알림: {delivery.value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
