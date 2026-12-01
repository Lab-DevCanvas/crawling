"""마케팅 회차를 깨우는 실행 모듈. **표준 라이브러리만 쓴다.**

역할/범위: 수집·색인이 끝난 뒤 그날의 공고로 글을 만들어 올리는 회차를 **다른 기계의
컨테이너**로 띄운다. 이 모듈은 명령을 만들고 결과를 읽을 뿐, 글을 만들지도 올리지도 않는다.

오케스트레이터 환경에는 저장소 코드도 비밀값도 없다(`requirements-airflow.txt`). 그래서 일은
코드와 비밀값이 있는 기계에서 한다 — 수집·색인과 같은 구조다.

## 왜 실패해도 회차를 빨갛게 하지 않는가

네 플랫폼 중 셋이 앱 심사를 기다리고 있어 **올리지 못하는 것이 정상**이다. 그것을 실패로
끝내면 회차가 매일 빨간불이 되고, 그 빨간불은 한 달 안에 아무도 보지 않게 된다.

빨간불이 되는 것은 **회차가 제 일을 못했을 때**다 — 소재를 하나도 찾지 못했거나 글을 한 편도
만들지 못했을 때. 진입점이 그때만 0이 아닌 코드로 끝낸다.
"""

from __future__ import annotations

from typing import Final

from scripts.orchestration.containers import ContainerSpec, build_command

#: 진입점이 이 코드로 끝나면 **선언이 틀렸다**는 뜻이다(선언에 없는 플랫폼을 불렀다).
#: 손 쓸 곳이 다른 실패와 달라 따로 가른다.
UNDECLARED_PLATFORM_EXIT_CODE: Final = 2


def build_marketing_command(
    spec: ContainerSpec,
    *,
    dry_run: bool = False,
    platform: str = "",
    lookback_days: int = 0,
    trace_id: str = "",
) -> list[str]:
    """마케팅 회차 컨테이너를 띄우는 명령.

    창(`lookback_days`)을 0일 때 넘기지 않는 이유: 0을 넘기면 진입점이 "오늘 것만"으로 읽어
    **수집이 하루라도 밀린 날 아무것도 쓰지 못한다.** 넘기지 않으면 진입점의 기본값이 쓰인다.
    """
    arguments = ["python", "scripts/marketing/run_round.py"]
    if dry_run:
        arguments.append("--dry-run")
    if platform.strip():
        arguments += ["--platform", platform.strip()]
    if lookback_days > 0:
        arguments += ["--lookback-days", str(lookback_days)]
    return build_command(spec, *arguments, trace_id=trace_id)


def marketing_failure_reason(record: dict[str, object]) -> str:
    """이 회차를 실패로 볼 이유. 없으면 빈 문자열.

    종료 코드만 본다. 몇 곳에 올렸는지는 **실패의 기준이 아니다** — 올리지 못하는 플랫폼이
    있는 것이 지금의 정상이기 때문이다. 그 내역은 알림이 따로 전한다.
    """
    exit_code = record.get("exit_code")
    if not exit_code:
        return ""
    if exit_code == UNDECLARED_PLATFORM_EXIT_CODE:
        return (
            "선언에 없는 플랫폼을 불렀다 — 고칠 곳은 코드가 아니라 "
            "`marketing/platforms.toml`이거나 회차에 넘긴 값이다"
        )
    return f"마케팅 회차가 종료 코드 {exit_code}로 끝났다 — 소재나 글을 만들지 못했다"
