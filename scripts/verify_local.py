"""자동 검증이 돌리는 것을 **로컬에서 같게** 돌린다.

역할/범위: "배포해서 깨지는 것을 배포 전에 본다"는 목적의 입구다. 지금까지 그 방법은 사람이
진입 문서의 명령을 **베껴 붙이는 것**이었는데, 베낀 목록은 갈라진다 — 실제로 진입 문서에는
검사기 명령이 열다섯 개 적혀 있고 자동 검증의 단계는 스물네 개였다. 사람이 열다섯 개를 다
돌려도 **아홉 개는 돌지 않은 채로** "로컬에서 다 봤다"고 판단하게 된다.

## 왜 목록을 베끼지 않고 읽는가

이 스크립트는 명령을 **들고 있지 않다.** `.github/workflows/ci.yml`을 읽어 그 안의 단계를 그대로
돌린다. 그래서 자동 검증에 단계를 더하면 **여기도 자동으로 늘어난다** — 베껴 두면 더한 사람이
이 파일을 함께 고치는 것을 기억해야 하고, 이 저장소에서 그런 기억은 여러 번 실패했다.

## 돌 수 없는 단계

몇 단계는 로컬에 없는 것을 요구한다(격리된 관계형 저장소, 비밀값 저장소 자격증명, 패키지 등록
자격증명). 그런 단계는 **건너뛰면서 왜 건너뛰는지 적는다** — 조용히 빼면 "다 돌렸다"는 착각이
남는다. 건너뛴 목록은 끝에 다시 보여 준다.

사용법:
    python scripts/verify_local.py              # 로컬에서 돌 수 있는 것 전부
    python scripts/verify_local.py --job test   # 한 묶음만
    python scripts/verify_local.py --list       # 무엇을 돌릴지만 보여 준다
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"

#: 로컬에서 돌리지 않는 단계와 **그 이유**.
#:
#: 키는 자동 검증의 단계 이름 앞부분이다. 이유를 함께 두는 까닭: 이유 없이 빼면 그 단계가
#: 영구히 검사 밖이 되고, 나중에 로컬에서 돌릴 수 있게 되어도 아무도 되돌리지 않는다.
#:
#: 가리키는 단계가 사라지면 그것도 위반이다 — `tests/unit/test_verify_local.py`가 본다.
CANNOT_RUN_LOCALLY: dict[str, str] = {
    "의존성 설치": "이미 설치된 환경에서 돌린다 — 매번 다시 설치하면 몇 분이 늘고 얻는 것이 없다",
    "관계형 저장소 스키마 검증": (
        "격리된 PostgreSQL이 필요하다. 로컬 저장소에 대고 돌리면 **스키마를 실제로 되감는다**"
    ),
    "Infisical 비밀값 키 정합 검사": "비밀값 저장소 자격증명이 필요하다",
    "오케스트레이터 설치": (
        "오케스트레이터는 이 저장소와 다른 의존성 묶음을 쓴다 — 같은 환경에 설치하면 "
        "이 저장소의 의존성이 내려앉는다(requirements-airflow.txt 참고)"
    ),
    "Install dependencies": "생성 도구(npm) 의존성 설치 — 위와 같은 이유다",
}


@dataclass(frozen=True)
class Step:
    """자동 검증의 한 단계."""

    job: str
    name: str
    script: str

    @property
    def skip_reason(self) -> str:
        for prefix, reason in CANNOT_RUN_LOCALLY.items():
            if self.name.startswith(prefix):
                return reason
        return ""


def read_steps(job_filter: str = "") -> list[Step]:
    """자동 검증 정의에서 돌릴 단계를 읽는다."""
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = []
    for job, spec in workflow["jobs"].items():
        if job_filter and job != job_filter:
            continue
        for entry in spec.get("steps", []):
            script = entry.get("run")
            if script:
                steps.append(Step(job=job, name=entry.get("name", "(이름 없음)"), script=script))
    return steps


def run(step: Step) -> int:
    """그 단계를 돌리고 종료 코드를 돌려준다.

    **파이프로 감싸지 않는다.** `명령 | tail` 꼴로 돌리면 종료 상태가 파이프의 것이 되어
    실패가 묻힌다 — 실제로 그렇게 커버리지 하한 실패를 놓친 적이 있다.
    """
    completed = subprocess.run(  # noqa: S602 - 자동 검증 정의에 적힌 셸 명령을 그대로 돌린다
        step.script,
        cwd=REPO_ROOT,
        shell=True,
    )
    return completed.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--job", default="", help="이 묶음만 돌린다(기본: 전부)")
    parser.add_argument("--list", action="store_true", help="무엇을 돌릴지만 보여 준다")
    arguments = parser.parse_args()

    steps = read_steps(arguments.job)
    if not steps:
        print(f"돌릴 단계를 찾지 못했다(묶음: {arguments.job or '전부'})", file=sys.stderr)
        return 1

    runnable = [step for step in steps if not step.skip_reason]
    skipped = [step for step in steps if step.skip_reason]

    if arguments.list:
        for step in runnable:
            print(f"  [{step.job}] {step.name}")
        for step in skipped:
            print(f"  (건너뜀) [{step.job}] {step.name} — {step.skip_reason}")
        return 0

    failures = []
    for index, step in enumerate(runnable, start=1):
        print(f"\n[{index}/{len(runnable)}] {step.job} · {step.name}", flush=True)
        if run(step) != 0:
            failures.append(step)

    print("\n" + "=" * 70)
    for step in skipped:
        print(f"건너뜀: [{step.job}] {step.name}\n        이유: {step.skip_reason}")
    if skipped:
        print("-" * 70)

    if failures:
        print(f"실패 {len(failures)}건:", file=sys.stderr)
        for step in failures:
            print(f"  [{step.job}] {step.name}", file=sys.stderr)
        return 1

    print(f"통과 {len(runnable)}건 · 건너뜀 {len(skipped)}건")
    print("건너뛴 단계는 자동 검증에서만 돈다 — 올린 뒤 결과를 확인할 것.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
