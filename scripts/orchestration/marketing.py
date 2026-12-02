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

from collections.abc import Sequence
from typing import Final

from scripts.orchestration.containers import no_machine_hint

#: 컨테이너 안에서 회차를 여는 자리. 진입점 글자를 이 모듈이 소유한다 — 부르는 쪽(배선)이
#: 경로를 적으면 경로가 두 곳에 생기고, 한쪽만 고쳐도 아무것도 깨지지 않는다.
MARKETING_ENTRYPOINT: Final = ("python", "scripts/marketing/run_round.py")

#: 진입점이 이 코드로 끝나면 **선언이 틀렸다**는 뜻이다(선언에 없는 플랫폼을 불렀다).
#: 손 쓸 곳이 다른 실패와 달라 따로 가른다.
UNDECLARED_PLATFORM_EXIT_CODE: Final = 2


def build_marketing_command(
    *,
    dry_run: bool = False,
    platform: str = "",
    lookback_days: int = 0,
) -> tuple[str, ...]:
    """마케팅 회차의 **진입점 argv.** 컨테이너를 띄우는 일은 `run_entrypoint`가 한다.

    창(`lookback_days`)을 0일 때 넘기지 않는 이유: 0을 넘기면 진입점이 "오늘 것만"으로 읽어
    **수집이 하루라도 밀린 날 아무것도 쓰지 못한다.** 넘기지 않으면 진입점의 기본값이 쓰인다.

    ## 왜 도커 명령까지 만들지 않는가

    만들면 배선이 그것을 **다시 조립해야** 한다. 실제로 그랬고 그 대가가 셋이었다 — 기계
    이름이 설정된 순간 명령이 원격 셸 한 줄이 되어 진입점을 떼어낼 수 없어 모든 회차가
    `ValueError`로 죽고, 이 기계에서 돌 때도 컨테이너 시간 제한과 추적 식별자가 조용히
    버려졌다. 그래서 다른 빌더들(`build_variant_command`·`build_golden_command`)과 **같은
    모양**으로 둔다: 조립은 한 곳에서 한 번만 한다.
    """
    command: list[str] = [*MARKETING_ENTRYPOINT]
    if dry_run:
        command.append("--dry-run")
    if platform.strip():
        command += ["--platform", platform.strip()]
    if lookback_days > 0:
        command += ["--lookback-days", str(lookback_days)]
    return tuple(command)


def marketing_entrypoint_missing(command: Sequence[str]) -> str:
    """진입점 argv의 모양이 틀렸으면 그 사유. 맞으면 빈 문자열.

    이 자리가 필요한 이유: 이 목록은 그대로 컨테이너 안에서 돌아간다. 모양이 틀리면 컨테이너는
    정상적으로 뜨고 **다른 것을 실행한 뒤 0으로 끝난다** — 회차는 초록이고 글은 나가지 않는다.
    """
    if tuple(command[: len(MARKETING_ENTRYPOINT)]) != MARKETING_ENTRYPOINT:
        return f"진입점이 {MARKETING_ENTRYPOINT}로 시작하지 않는다: {list(command)[:3]}"
    return ""


def marketing_failure_reason(record: dict[str, object]) -> str:
    """이 회차를 실패로 볼 이유. 없으면 빈 문자열.

    몇 곳에 올렸는지는 **실패의 기준이 아니다** — 올리지 못하는 플랫폼이 있는 것이 지금의
    정상이기 때문이다. 그 내역은 알림이 따로 전한다.

    출력도 한 번 읽는 이유: 종료 코드가 같아도 손댈 곳이 전혀 다른 실패가 하나 있다(기계 이름이
    비어 회차가 오케스트레이터 안에서 돈 경우). 그 경우를 가려내지 않으면 사람이 글 만드는 쪽을
    뒤지게 된다.
    """
    exit_code = record.get("exit_code")
    if not exit_code:
        return ""
    hint = no_machine_hint(str(record.get("output", "")))
    if hint:
        return f"마케팅 회차가 돌지 못했다 — {hint}"
    if exit_code == UNDECLARED_PLATFORM_EXIT_CODE:
        return (
            "선언에 없는 플랫폼을 불렀다 — 고칠 곳은 코드가 아니라 "
            "`marketing/platforms.toml`이거나 회차에 넘긴 값이다"
        )
    return f"마케팅 회차가 종료 코드 {exit_code}로 끝났다 — 소재나 글을 만들지 못했다"
