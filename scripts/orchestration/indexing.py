"""
색인을 **벡터 저장소가 있는 기계에서** 한 회차씩 돌린다.

## 왜 원격 실행이 선택이 아니라 강제인가

벡터 저장소는 관리형 데이터베이스가 아니라 색인 기계 안의 컨테이너이고, 데이터는 그 기계의
디스크 볼륨에 있다. 접속 주소의 호스트 이름은 **컨테이너 묶음 안에서만 풀리는 이름**이고
포트를 밖으로 내보내지 않는다 — 그 묶음 밖에서는 주소 자체가 존재하지 않는다.

그래서 색인은 **그 기계에서, 그 묶음 안에서** 돌아야 한다. 오케스트레이터가 다른 기계에 있는
한 원격 실행 수단이 필요하고, 그것은 구성 취향이 아니라 저장소의 위치가 정한 결과다.

## 왜 한 번만 돌리고 끝내는가

지금은 워커가 상시 떠서 짧은 주기로 큐를 확인한다. 그 방식은 **"지금 색인이 돌고 있나"를 밖에서
알 수 없다** — 컨테이너가 살아 있다는 것만 보인다. 한 회차씩 돌리면 회차마다 시작·끝·결과가
남는다. 진입점이 이미 한 회차 모드와 요약 출력을 가지고 있어 새로 만들 것이 없다.

## 재시도를 여기서 세지 않는다

재시도와 포기 판단은 **작업 상태를 들고 있는 데이터베이스가 소유한다** — 실패 횟수를 세고,
다음 시도 시각을 미루고, 한도를 넘으면 포기로 표시한다. 오케스트레이터가 그 위에서 또 세면
같은 실패가 두 번 세어져 **설계보다 빨리 포기 상태에 닿는다.**

나중에 그 소유권을 오케스트레이터로 옮길 수 있다. 옮길 때 고칠 자리가 흩어지지 않도록 횟수를
`dags/_config.py`의 값 하나로 두고, 이 모듈은 횟수를 아예 모른다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Final

from scripts.orchestration.containers import CommandResult, Runner, run_subprocess

#: 색인 한 회차를 돌리는 진입점. `--once`가 한 회차만 돌고 요약을 출력하게 한다.
SYNC_ENTRYPOINT: Final = ("python", "scripts/run_search_sync.py", "--once")

#: 하루 신규 임베딩 요청 수 상한을 넘기는 인자. 비용 상한이 아니라 **요청 수** 상한이다.
BUDGET_FLAG: Final = "--max-new-per-day"

#: 요약에 들어 있는 수치의 이름. 진입점이 내보내는 것과 같아야 한다.
SUMMARY_KEYS: Final = ("received", "done", "failed", "embedded", "reused")


class MalformedSummary(ValueError):
    """회차가 요약을 내놓지 않았거나 읽을 수 없는 모양으로 내놓았다."""


@dataclass(frozen=True)
class RemoteHost:
    """색인이 돌아야 하는 기계. 이름·구역·프로젝트는 기계에 매인 값이라 배선이 넣어 준다."""

    project: str
    zone: str
    name: str


@dataclass(frozen=True)
class ComposeTarget:
    """그 기계에서 색인 컨테이너를 띄우는 데 필요한 것."""

    directory: str
    compose_file: str
    project_name: str
    env_files: tuple[str, ...]
    service: str
    profile: str


def build_remote_command(host: RemoteHost, inner: str) -> list[str]:
    """원격 기계에서 `inner`를 실행하는 명령.

    자격 증명을 이 저장소가 들고 있지 않다. 접속은 클라우드 제공자의 신원 체계를 거치므로
    오케스트레이터 기계에 **접속 키 파일을 두지 않는다** — 권한은 그 기계의 신원에 붙고,
    회수도 그쪽에서 한다. 키 파일을 두는 방식과 달리 회수가 한 곳에서 끝난다.
    """
    return [
        "gcloud",
        "compute",
        "ssh",
        f"--project={host.project}",
        f"--zone={host.zone}",
        "--quiet",
        host.name,
        f"--command={inner}",
    ]


def build_index_shell(target: ComposeTarget, *, max_new_per_day: int) -> str:
    """색인 한 회차를 띄우는 셸 명령.

    `--rm`: 회차마다 컨테이너가 남으면 기계의 디스크를 먹는다.
    `--no-deps`: 저장소와 API는 이미 떠 있다. 함께 띄우려 하면 이미 뜬 것을 다시 만든다.
    """
    env_flags = " ".join(f"--env-file {name}" for name in target.env_files)
    entrypoint = " ".join(SYNC_ENTRYPOINT)
    return (
        f"cd {target.directory} && "
        f"sudo docker compose {env_flags} -f {target.compose_file} "
        f"-p {target.project_name} --profile {target.profile} "
        f"run --rm --no-deps {target.service} "
        f"{entrypoint} {BUDGET_FLAG} {max_new_per_day}"
    )


def build_index_command(
    host: RemoteHost, target: ComposeTarget, *, max_new_per_day: int
) -> list[str]:
    """색인 한 회차의 전체 명령."""
    return build_remote_command(host, build_index_shell(target, max_new_per_day=max_new_per_day))


def parse_summary(result: CommandResult) -> dict[str, int]:
    """회차가 내놓은 요약을 읽는다.

    출력의 **마지막 JSON 줄**을 읽는다. 진입점이 쓰는 기계에서 다른 줄(경고·권한 안내)이 함께
    나올 수 있고, 실제로 읽기 전용 원장 계정이 기동 때 권한 경고를 남긴다. 첫 줄을 읽으면
    그 경고를 요약으로 착각한다.

    읽을 수 없으면 **빈 요약으로 돌려주지 않는다.** 그러면 "아무 변경도 없었다"와 "회차가
    요약을 내놓지 못했다"가 같은 모양이 되고, 뒤쪽은 실패인데 화면이 초록이 된다.
    """
    for line in reversed(result.stdout.splitlines()):
        text = line.strip()
        if not text.startswith("{"):
            continue
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            continue
        missing = [key for key in SUMMARY_KEYS if not isinstance(parsed.get(key), int)]
        if missing:
            raise MalformedSummary(f"요약에 빠진 수치가 있다: {', '.join(missing)}")
        return {key: int(parsed[key]) for key in SUMMARY_KEYS}
    raise MalformedSummary("회차가 요약을 내놓지 않았다")


def is_drained(summary: dict[str, int]) -> bool:
    """더 돌릴 것이 없는가.

    한 회차가 처리하는 건수에 상한이 있어 한 번으로는 큐가 비지 않는다. 받은 변경도, 끝낸
    작업도, 실패한 작업도 없을 때가 비었을 때다 — 실패한 작업은 다음 시도 시각이 미래로
    밀리므로 이 창에서 사라지고, 그래서 이 판정이 끝없이 돌지 않는다.
    """
    return not any(summary[key] for key in ("received", "done", "failed"))


def _add(total: dict[str, int], summary: dict[str, int]) -> None:
    for key in SUMMARY_KEYS:
        total[key] += summary[key]


@dataclass(frozen=True)
class DrainOutcome:
    """회차를 반복해 돌린 결과."""

    summary: dict[str, int]
    passes: int
    exhausted: bool
    exit_code: int

    def as_record(self) -> dict[str, object]:
        return {
            **self.summary,
            "passes": self.passes,
            "exhausted": self.exhausted,
            "exit_code": self.exit_code,
        }


def drain_index(
    host: RemoteHost,
    target: ComposeTarget,
    *,
    max_new_per_day: int,
    max_passes: int,
    runner: Runner = run_subprocess,
) -> DrainOutcome:
    """큐가 빌 때까지 회차를 돌린다.

    `max_passes`로 상한을 두는 이유: 변경이 계속 들어오면 이 작업이 끝나지 않는다. 끝나지
    않는 작업은 다음 회차를 막고, 막힌 것이 **실패로 보이지 않아** 알아채기 더 어렵다.
    상한에 닿은 것은 실패가 아니라 "남은 것이 있다"이므로 결과에 그대로 적어 돌려준다.
    """
    if max_passes < 1:
        raise ValueError("max_passes는 1 이상이어야 한다")
    total = dict.fromkeys(SUMMARY_KEYS, 0)
    command = build_index_command(host, target, max_new_per_day=max_new_per_day)
    passes = 0
    for _ in range(max_passes):
        result = runner(command)
        passes += 1
        if result.exit_code != 0:
            # 실행 자체가 실패했다. 요약을 읽을 수 있으면 거기까지의 수치를 살려 둔다 —
            # 몇 건을 처리한 뒤 끊긴 것과 한 건도 못 한 것은 다른 상황이다.
            try:
                _add(total, parse_summary(result))
            except MalformedSummary:
                pass
            return DrainOutcome(
                summary=total, passes=passes, exhausted=False, exit_code=result.exit_code
            )
        summary = parse_summary(result)
        _add(total, summary)
        if is_drained(summary):
            return DrainOutcome(summary=total, passes=passes, exhausted=False, exit_code=0)
    return DrainOutcome(summary=total, passes=passes, exhausted=True, exit_code=0)


def index_failure_reason(record: dict[str, object]) -> str:
    """이 회차를 실패로 볼 이유. 없으면 빈 문자열.

    실패한 작업이 있으면 **빨간불이 되어야 한다.** 색인은 실패해도 작업 상태 테이블에 남고
    다음 시도가 예약되므로 그 자체로는 아무것도 멈추지 않는다 — 그래서 아무도 보지 않으면
    같은 공고가 조용히 포기 상태까지 간다. 수집에서 겪은 것과 같은 부류다.
    """
    exit_code = record.get("exit_code")
    if exit_code:
        return f"색인 실행이 종료 코드 {exit_code}로 끝났다"
    failed = record.get("failed")
    if isinstance(failed, int) and failed:
        return f"색인에서 {failed}건이 실패했다 — 실패 단계는 작업 이력 테이블에 남는다"
    return ""


def pending_reason(record: dict[str, object]) -> str:
    """경고로 남길 이유. 실패는 아니지만 사람이 알아야 하는 것."""
    if record.get("exhausted"):
        return f"회차 상한 {record.get('passes')}회에 닿았다 — 큐에 남은 변경이 있다"
    return ""
