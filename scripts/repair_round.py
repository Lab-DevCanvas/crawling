"""
자동 수정 고리 한 회차를 **실제로 돌리는** 진입점 — 판정은 전부 `src/core/services/repair/`가 한다.

역할/범위: 신호를 받아 맥락을 읽고, 모형을 부르고, 시험을 돌리고, 결과를 JSON으로 적는다.
"해도 되는가"는 하나도 여기서 정하지 않는다 — 그 판정은 고리가 바꿀 수 없는 자리
(`src/core/services/repair/`, `fences.READ_ONLY`)에 있고, 이 파일은 그것을 부를 뿐이다.

## 왜 오케스트레이터가 이것을 직접 수입하지 않는가

오케스트레이터 환경은 이 저장소의 의존성을 쓸 수 없고, `dags/`와 `scripts/orchestration/`은
`src.*`를 불러올 수 없다(`tests/unit/test_dag_thinness.py`). 처음에는 이 파일을
`scripts/orchestration/`에 두었는데 그 규칙을 그대로 어겼다 — 지금 불러오는 판정부가 표준
라이브러리만 쓰더라도, 그 안에 의존성이 하나 들어오는 날 **DAG가 뜨지 않는다.** 그 실패는 작업이
처음 도는 순간에야 드러난다.

그래서 이 저장소의 다른 긴 작업과 같은 모양을 쓴다: 오케스트레이터는 **명령을 만들어 돌리고 그
JSON을 읽을 뿐**이고(`scripts/orchestration/auto_repair.py`), 실제 일은 이 저장소의 환경에서
도는 이 파일이 한다. 배선은 `dags/auto_repair.py`, 값은 `dags/_config.py`가 소유한다.

## 모형을 부르는 자리를 갈아 끼울 수 있게 둔다

`Model`은 호출 규약이고 구현이 둘이다.

- `ClaudeCli` — `claude -p`로 부른다. 구독 자격증명으로 돈다.
- `ScriptedModel` — 미리 적어 둔 답을 순서대로 돌려준다.

두 번째가 있는 이유는 시험용 장식이 아니다. **모형 없이 흐름 전체를 한 번 돌려 보는 것**이
이 고리를 처음 켜는 유일한 안전한 방법이다 — 울타리·시험 증거·되돌리기 경로가 실제 신호에서
어떻게 움직이는지를, 모형이 무엇을 쓸지 모르는 상태로 확인할 수 있다. 실제 자격증명을 꽂기
전에 그 확인을 하지 않으면 첫 회차가 배포까지 가면서 처음 시험되는 상태가 된다.

## 맥락을 읽는 양을 바이트로도 묶는다

`diagnose.MAX_CONTEXT_FILES`가 파일 수를 묶지만, 이 저장소에는 2000줄이 넘는 파일이 있다.
파일 수만 묶으면 열두 개가 한 회차의 한도를 먹을 수 있다. 자르는 쪽을 **앞에서부터**로 두는
이유: 모듈 머리글이 그 파일의 역할과 범위를 들고 있고, 그것이 고칠 자리를 고르는 데 가장
쓸모 있는 부분이다.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol, cast

# 이 파일을 `python scripts/repair_round.py`로 직접 부르면 sys.path[0]이 `scripts/`가 되어
# `from src...`가 실패한다 — 이 저장소의 다른 스크립트와 같은 관례로 뿌리를 맨 앞에 넣는다.
CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from scripts.audit_trail import audited_repair, audited_round  # noqa: E402
from src.core.services.repair import (  # noqa: E402
    budget,
    classify,
    delivery,
    diagnose,
    fences,
    ledger,
    release,
    testgen,
)
from src.core.services.repair.ledger import (  # noqa: E402
    ACTOR,
    as_audit_detail,
)
from src.core.types.audit_event import AuditKind  # noqa: E402
from src.shared.config import get_settings  # noqa: E402
from src.shared.errors.repair import RepairLedgerIncomplete  # noqa: E402

#: 이 저장소를 돌릴 수 있는 가장 낮은 해석기.
#:
#: 실제로 걸렸다: 3.11에서 돌렸더니 PEP 695 문법(`async def _run[T](...)`)에서 시험 수집이
#: 통째로 터졌고, 그 빨강은 "고치기 전부터 빨갰다"로 읽혀 **모든 회차가 거절됐다**. 환경 문제가
#: 판정 문제로 둔갑하는 자리이므로 기동 검사에서 본다.
MINIMUM_PYTHON = (3, 12)

#: 모형 한 번 호출에 허용할 왕복 수. 한 단계는 한 번 묻고 한 번 답하는 일이므로 여유를 조금만
#: 둔다 — 왕복이 늘어난다는 것은 모형이 계획 밖의 일을 하고 있다는 뜻이다.
MAX_MODEL_TURNS = 2

#: PR의 CI가 등록되기를 기다리는 시간과 간격(초). 가지를 민 직후에는 검사가 아직 없다.
CHECKS_APPEAR_SECONDS = 300
CHECKS_POLL_SECONDS = 15
#: 등록된 CI가 끝나기를 기다리는 시간(초). 평소 4분 안팎이다.
CHECKS_TIMEOUT_SECONDS = 1800

#: 병합 뒤 순서대로 실행되는 workflow 파일과 그 실행을 시작하는 이벤트.
CI_WORKFLOW = ("ci.yml", "push")
DEPLOY_WORKFLOW = ("deploy-gcp.yml", "workflow_run")
VERIFY_WORKFLOW = ("server-verify.yml", "workflow_run")

#: 한 파일에서 맥락으로 읽을 글자 수의 상한. 더 큰 파일은 앞부분과 터진 자리 주변만 싣는다.
MAX_CONTEXT_CHARS = 30_000
#: 한 회차가 맥락으로 읽을 글자 수의 상한. 넘으면 뒤의 파일을 싣지 않는다. 진단과 수정이 같은 맥락을
#: 많으면 세 번 읽으므로 `budget.MAX_ROUND_TOKENS`의 3분의 1보다 작아야 한다.
MAX_TOTAL_CONTEXT_CHARS = 100_000
#: 큰 파일을 발췌할 때 앞부분의 줄 수(불러오기와 상수)와 터진 줄 앞뒤의 줄 수.
EXCERPT_HEAD_LINES = 60
EXCERPT_AROUND_LINES = 120
#: 쓸 수 없는 수정안을 돌려받았을 때 사유를 붙여 다시 묻는 횟수.
MAX_EDIT_RETRIES = 2


@dataclass(frozen=True)
class ModelCall:
    """모형에 보내는 한 번. `step`은 `diagnose.MODEL_PLAN`의 이름과 같아야 한다 — 그 이름으로
    계획을 지켰는지 기록에서 확인한다(`diagnose.model_plan_violations`)."""

    step: str
    size: str
    prompt: str


@dataclass(frozen=True)
class ModelReply:
    """모형이 돌려준 것. 토큰 수를 함께 받는 이유는 원장이 비용을 토큰으로 남기기 때문이다."""

    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    #: 실제로 쓴 모형의 이름. 기록에 남는다.
    model: str = ""


class Model(Protocol):
    def __call__(self, call: ModelCall) -> ModelReply: ...


class ModelUnavailable(RuntimeError):
    """모형을 부르지 못했다. 고장을 진단하지 않았으므로 시작하지 못한 회차로 다룬다."""


@dataclass
class ClaudeCli:
    """`claude -p`로 부른다.

    자식 프로세스의 환경을 **손대지 않는다.** 한때는 `ANTHROPIC_API_KEY`를 지워서 넘겼는데,
    기동 검사(`credential_problem_now`)가 이미 그 키가 있으면 시작을 거부하므로 같은 것을 두 번
    막는 일이었다. 막는 자리가 둘이면 한쪽을 고치는 날 다른 쪽이 그대로 남고, 그 남은 쪽이
    "막혀 있다"는 착각을 만든다.
    """

    big_model: str
    small_model: str
    #: 한 번 호출에 허용할 시간(초).
    timeout: int = 900
    executable: str = "claude"

    def __call__(self, call: ModelCall) -> ModelReply:
        model = self.big_model if call.size == diagnose.BIG else self.small_model
        completed = subprocess.run(
            [
                self.executable,
                "-p",
                "--model",
                model,
                "--output-format",
                "json",
                # **도구를 주지 않는다.** 이 고리에서 모형이 하는 일은 글로 답하는 것뿐이고,
                # 고치는 것은 제안 통로를 지난 뒤 이 쪽이 쓴다. 도구를 열어 두면 모형이 통로
                # 밖에서 디스크를 만질 수 있고, 울타리는 제안에 적힌 본문만 본다 — 통로 밖의
                # 변경은 아무 판정도 받지 않는다. `--tools`는 도구를 목록에서 빼고(호출마다 들어가는
                # 도구 설명도 함께 빠진다), `--allowedTools`는 남은 것의 자동 승인을 막는다.
                "--tools=",
                "--allowedTools",
                "",
                "--max-turns",
                str(MAX_MODEL_TURNS),
            ],
            # 인자로 넘기지 않는다. 리눅스는 인자 하나를 128KB로 제한하고, 한글 맥락은 그보다 크다.
            input=call.prompt,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=self.timeout,
            check=False,
        )
        if completed.returncode != 0:
            trouble = (completed.stderr or "") + (completed.stdout or "")
            if budget.quota_exhausted(trouble):
                # 한도는 코드를 고쳐서 낫지 않는다. 고장으로 세면 그 수가 상한을 먹어, 고칠 수
                # 있는 고장이 올 때 남은 시도가 없다. 미루고 알린다 — 설계가 약속한 동작이다.
                raise QuotaExhausted(
                    "모형 한도에 막혔다 — 이 회차는 미룬다. 자격증명을 바꾸거나 한도가 "
                    f"돌아온 뒤 다시 깨어난다: {trouble.strip()[:300]}"
                )
            raise ModelUnavailable(
                f"`{model}` 호출이 종료 코드 {completed.returncode}로 끝났다: "
                f"{_cli_error(completed.stdout, completed.stderr)}"
            )
        return _reply_from_cli(completed.stdout, model)


def _cli_error(stdout: str | None, stderr: str | None) -> str:
    """명령줄이 실패한 사유. JSON 출력에서는 사유가 표준 오류가 아니라 `result`에 있다."""
    try:
        said = str(json.loads(stdout or "").get("result") or "")
    except (ValueError, AttributeError):
        said = stdout or ""
    return " ".join(part.strip() for part in (said, stderr or "") if part.strip())[:600]


def _reply_from_cli(stdout: str, model: str) -> ModelReply:
    """`claude -p --output-format json`의 출력을 읽는다.

    모양이 달라졌을 때 **조용히 0토큰으로 넘어가지 않게** 한다 — 0토큰은 원장의 기록 검사가
    거부하는 값이므로, 여기서 틀리면 그 회차가 "비용을 비교할 수 없다"로 떨어지고 왜 그런지는
    남지 않는다.
    """
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError as error:
        raise RuntimeError(f"모형 출력을 읽을 수 없다: {stdout[:200]}") from error
    usage = payload.get("usage") or {}
    return ModelReply(
        text=payload.get("result", ""),
        # `input_tokens`에는 캐시를 거친 입력이 빠져 있다. 더하지 않으면 원장의 비용이 실제보다 작다.
        input_tokens=sum(
            int(usage.get(kind) or 0)
            for kind in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
        ),
        output_tokens=int(usage.get("output_tokens", 0)),
        model=payload.get("model") or model,
    )


@dataclass
class ScriptedModel:
    """미리 적어 둔 답을 순서대로 돌려준다 — 모형 없이 흐름 전체를 돌려 보는 자리.

    답이 모자라면 **예외로 멈춘다.** 빈 답으로 이어가면 그 뒤의 판정이 전부 "모형이 아무것도
    내놓지 않았다"는 상태를 평가하게 되고, 그것은 실제 회차에서 일어나는 상태가 아니다.
    """

    replies: list[ModelReply]
    calls: list[ModelCall] = field(default_factory=list)

    def __call__(self, call: ModelCall) -> ModelReply:
        self.calls.append(call)
        if len(self.calls) > len(self.replies):
            raise RuntimeError(
                f"적어 둔 답이 모자란다 — {call.step} 단계에서 {len(self.calls)}번째 호출이 "
                f"일어났고 답은 {len(self.replies)}개다."
            )
        return self.replies[len(self.calls) - 1]


def excerpt(text: str, lines_of_interest: Sequence[int]) -> str:
    """상한을 넘는 파일에서 앞부분과 `lines_of_interest` 주변만 남긴다. 생략한 자리를 표시한다.

    앞에서부터 자르면 정작 터진 줄이 빠지고, 모형은 보지 못한 코드를 짐작해 고친다.
    """
    lines = text.splitlines(keepends=True)
    kept = set(range(min(EXCERPT_HEAD_LINES, len(lines))))
    size = sum(len(lines[index]) for index in kept)
    for line in lines_of_interest:
        for index in range(line - 1 - EXCERPT_AROUND_LINES, line + EXCERPT_AROUND_LINES):
            if index in kept or not 0 <= index < len(lines):
                continue
            size += len(lines[index])
            if size > MAX_CONTEXT_CHARS:
                break
            kept.add(index)
    shown: list[str] = []
    previous = -1
    for index in [*sorted(kept), len(lines)]:
        if index > previous + 1:
            shown.append(f"(… {previous + 2}~{index}번째 줄 생략 …){NEWLINE}")
        if index < len(lines):
            shown.append(lines[index])
        previous = index
    return "".join(shown)


def read_context(
    root: Path, paths: Sequence[str], frames: Sequence[diagnose.Frame] = ()
) -> dict[str, str]:
    """맥락으로 읽는다. 없는 파일은 **조용히 건너뛰지 않고 그 사실을 값으로 남긴다.**

    사라진 파일이 그냥 빠지면 모형은 그 자리가 원래 없다고 보고 짐작으로 고친다. 전체 상한을 넘어
    싣지 못한 파일은 결과에서 빠지고, 읽지 않은 파일이므로 바꿀 수도 없다.
    """
    gathered: dict[str, str] = {}
    total = 0
    for path in paths:
        target = root / path
        if not target.is_file():
            gathered[path] = "(이 자리에 파일이 없다 — 지워졌거나 경로가 바뀌었다)"
            continue
        text = target.read_text(encoding="utf-8", errors="replace")
        if len(text) > MAX_CONTEXT_CHARS:
            text = excerpt(text, [frame.line for frame in frames if frame.file == path])
        total += len(text)
        if gathered and total > MAX_TOTAL_CONTEXT_CHARS:
            break
        gathered[path] = text
    return gathered


#: 시험을 돌리는 자리. (명령) → (통과했는가, 출력).
Runner = Callable[[Sequence[str]], tuple[bool, str]]


def shell_runner(root: Path, timeout: int = 1800) -> Runner:
    """실제로 명령을 돌리는 `Runner`. 시간을 넘긴 명령은 실패로 돌려준다."""

    def run(command: Sequence[str]) -> tuple[bool, str]:
        try:
            completed = subprocess.run(
                list(command),
                cwd=root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return False, f"ERROR {' '.join(list(command)[:4])} — {timeout}초 안에 끝나지 않았다"
        return completed.returncode == 0, (completed.stdout or "") + (completed.stderr or "")

    return run


def pytest_result(run: Runner, paths: Sequence[str] = ()) -> testgen.Result:
    """색만 돌려준다. 어느 시험이 빨간지가 필요한 자리는 `pytest_report`를 쓴다."""
    return pytest_report(run, paths)[0]


def pytest_report(
    run: Runner, paths: Sequence[str] = (), *, traceback: str = "no"
) -> tuple[testgen.Result, str]:
    """pytest 한 번의 결과를 `testgen.Result`로.

    **예외를 초록으로 바꾸지 않는다.** pytest가 수집 단계에서 터지면 종료 코드가 0이 아니고,
    그것은 빨강이다 — "시험이 없어서 통과했다"로 읽으면 시험을 지우는 길이 통과가 된다.
    """
    # **이 회차를 돌리고 있는 해석기로** 돌린다. `"python"`이라고 적었더니 실제 기계에
    # 그 이름이 없어서(있는 것은 `python3`와 전용 해석기였다) 회차가 시험을 한 번도 돌리지
    # 못하고 죽었다. 그리고 이름이 맞더라도 그것이 저장소 의존성이 든 해석기라는 보장이 없다 —
    # 시험은 회차와 **같은 환경**에서 돌아야 한다.
    # **출력을 버리지 않는다.** 가장 흔한 거절이 "고치기 전부터 빨갰다"인데, 어느 시험인지
    # 적히지 않으면 사람이 그 하나를 찾으려 저장소 전체를 손으로 돌려야 한다 — 실제로 그랬다.
    # 그 상태는 대개 환경 사실이고, 사람이 할 일이 회차 거절과 전혀 다르다.
    #
    # 모형이 쓴 코드가 실행되므로 자격증명을 환경에서 뺀다.
    hidden = [
        part for name in (budget.LOOP_CREDENTIAL, budget.GITHUB_CREDENTIAL) for part in ("-u", name)
    ]
    passed, output = run(
        [
            "env",
            *hidden,
            sys.executable,
            "-X",
            "utf8",
            "-m",
            "pytest",
            "-q",
            f"--tb={traceback}",
            *paths,
        ]
    )
    return (testgen.Result.GREEN if passed else testgen.Result.RED), output


class QuotaExhausted(RuntimeError):
    """모형 한도에 막혔다. 고장이 아니므로 시도 수에 세지 않는다."""


class SuiteAlreadyRed(Exception):
    """고치기 전부터 저장소의 시험이 빨갛다. **회차의 잘못이 아니다.**

    따로 두는 이유: 이 상태는 거의 언제나 환경 사실이거나 늙은 시험이고, 사람이 할 일이 회차
    거절과 전혀 다르다. 다른 거절과 같은 모양으로 내보내면 "고리가 매일 거절한다"만 남고 원인은
    어디에도 적히지 않는다 — 실제로 그 하나를 찾으려 저장소 전체를 손으로 돌려야 했다.
    """


#: 빨간 시험의 사유로 모형에게 보여 줄 길이. 사유는 출력의 끝에 있다.
MAX_FAILURE_CHARS = 12_000


def _failing_files(output: str) -> list[str]:
    """pytest 출력에서 빨간 시험이 든 파일. 순서를 지키고 겹치지 않게 돌려준다."""
    found = [
        line.split(" ", 1)[1].split("::")[0].split(" ")[0]
        for line in output.splitlines()
        if line.startswith(("FAILED ", "ERROR "))
    ]
    return list(dict.fromkeys(path for path in found if path.startswith(fences.TEST_PREFIX)))


def _broken_test_files(root: Path, failures: str) -> dict[str, str]:
    """빨간 시험이 든 파일의 본문. 되돌린 뒤에 부르므로 고리가 새로 쓴 시험은 나오지 않는다."""
    bodies: dict[str, str] = {}
    room = MAX_TOTAL_CONTEXT_CHARS
    for path in _failing_files(failures):
        target = root / path
        if not target.is_file():
            continue
        body = target.read_text(encoding="utf-8")
        if len(body) <= room:
            bodies[path] = body
            room -= len(body)
    return bodies


def _failing_tests(output: str, limit: int = 12) -> str:
    """pytest 출력에서 **빨간 시험의 이름만** 뽑는다. 알림에 싣는 것이 목적이다."""
    names = [line.strip() for line in output.splitlines() if line.startswith(("FAILED", "ERROR"))]
    if not names:
        names = [line for line in output.splitlines() if "error" in line.lower()][-limit:]
    shown = names[:limit]
    more = f"{NEWLINE}... 그리고 {len(names) - limit}개 더" if len(names) > limit else ""
    return NEWLINE.join(shown) + more


class NoTestsProposed(RuntimeError):
    """모형이 시험 변경을 하나도 내놓지 않았다. 네 번 돌리기 전에 멈춘다."""


@dataclass(frozen=True)
class Signal:
    """고리를 깨운 것. 분류용 값과 호출 흐름을 함께 들고 있다."""

    code: str = ""
    http_status: int | None = None
    details: dict[str, object] | None = None
    exception: str = ""
    #: 오류가 남긴 문장. 분류에는 쓰지 않고(문구는 바뀐다) 모형이 원인을 찾는 데만 쓴다.
    message: str = ""
    frames: tuple[diagnose.Frame, ...] = ()
    trace_id: str = ""

    def for_classify(self) -> classify.Signal:
        return classify.Signal(
            code=self.code,
            http_status=self.http_status,
            details=self.details,
            exception=self.exception,
        )


def signal_from_event(event: dict[str, object]) -> Signal:
    """기계용 이벤트 하나를 신호로 바꾼다.

    사람용 알림 문구를 파싱하지 않는다 — 그 문구는 사람이 읽기 좋게 바뀌어야 하는 것이고,
    기계 계약으로 쓰면 문구를 다듬는 순간 고리가 **조용히** 깨진다.
    """
    frames = tuple(
        diagnose.Frame(
            file=str(frame.get("file", "")),
            line=int(frame.get("line", 0) or 0),
            function=str(frame.get("function", "")),
        )
        for frame in cast(list[dict], event.get("frames", []))
    )
    status = event.get("http_status")
    return Signal(
        code=str(event.get("code", "")),
        http_status=int(cast(int | str, status)) if status is not None else None,
        details=event.get("details"),  # type: ignore[arg-type]
        exception=str(event.get("exception", "")),
        message=str(event.get("message") or ""),
        frames=frames,
        trace_id=str(event.get("trace_id", "")),
    )


@dataclass(frozen=True)
class Refusal:
    """고리가 이 신호에 손대지 않는다는 판정과 그 사유. 실패가 아니라 **정상 종료**다."""

    reason: str
    #: 멈추게 한 판정(규칙이 코드 대상으로 봤으면 모형의 판정). 알림이 사람이 할 일을 고르는 데 쓴다.
    verdict: str = ""


def _rule_only_reason(rule: classify.Verdict) -> str:
    """규칙만으로 거절할 때의 사유.

    판정부의 두-판정 문구를 빌려 쓰지 않는다. 빌려 썼더니 "둘이 동의하지 않았다(규칙=
    environment, 모형=environment)"가 찍혔다 — 모형은 부른 적도 없는데 서로 다른 답을 냈다고
    적힌 셈이다. 사람이 읽는 사유가 틀리면 그 사유로는 아무것도 고칠 수 없다.
    """
    if rule is classify.Verdict.REFUSAL:
        return (
            "규칙이 거절로 분류했다 — 서버가 제대로 거절한 것을 고치려 들면 그 검사를 "
            "약화시키게 된다. 거절 뒤에 실제 결함이 있다면 그 판단은 사람이 한다. "
            "모형은 부르지 않았다(결론을 바꿀 수 없는 자리다)."
        )
    return (
        f"규칙이 코드 대상이 아니라고 했다({rule.value}) — 기계·한도·외부 쪽이고 저장소를 "
        f"고쳐서 낫지 않는다. 모형은 부르지 않았다: 수정으로 가려면 규칙과 모형이 둘 다 코드 "
        f"대상이라고 해야 하므로, 모형의 답이 무엇이든 결론은 같다."
    )


def refuse_before_the_model(signal: Signal) -> Refusal | None:
    """**모형을 부르기 전에** 판정할 수 있는 것. 가지 않으면 그 사유.

    신호만 보면 답이 나오는 둘을 여기 모은다: 고칠 자리가 호출 흐름에 있는가
    (`diagnose.fix_target_missing`), 그리고 그 자리들이 고리가 바꿀 수 있는 곳인가
    (`diagnose.nothing_writable`). 둘 다 **모형의 판정이 필요 없다.**

    앞으로 옮긴 이유: 뒤에 두었더니 큰 모형으로 진단까지 돌고 마지막에 거절했다 — 아끼려던
    토큰을 그대로 쓰고 결과는 "손대지 않기로 했다"뿐이었다. 배선이 죽은 신호와 의존성 안에서
    터진 신호가 매번 그 값을 먹는다.
    """
    # **규칙만으로 답이 나오는 자리가 있다.** 수정 단계로 가려면 규칙과 모형이 둘 다 코드
    # 대상이라고 해야 하므로, 규칙이 이미 코드가 아니라고 하면 모형의 의견은 결론을 바꿀 수
    # 없다 — 모형은 규칙이 너무 쉽게 "코드"라고 한 것을 **되묻는** 자리이지, 아닌 것을 코드로
    # 만드는 자리가 아니다. 그대로 두었더니 503·504처럼 분명한 환경 신호마다 큰 모형 한 번을
    # 먹었다(그 기계에서 실제로 확인했다).
    rule = classify.classify(signal.for_classify())
    if rule is not classify.Verdict.CODE:
        return Refusal(_rule_only_reason(rule), verdict=rule.value)
    missing = diagnose.fix_target_missing(list(signal.frames))
    if missing:
        return Refusal(missing)
    frozen = diagnose.nothing_writable(list(signal.frames))
    if frozen:
        return Refusal(frozen)
    return None


def should_attempt(
    signal: Signal, model_verdict: classify.Verdict, diagnosis: str = ""
) -> Refusal | None:
    """모형의 판정까지 보고 다시 묻는다. 가지 않으면 그 사유.

    여기 남는 것은 **모형이 있어야 답이 나오는 것** 하나다: 규칙과 모형이 둘 다 코드 대상으로
    봤는가(`classify.agreed`). 신호만 보면 되는 둘은 `refuse_before_the_model`이 먼저 본다.

    모형이 쓴 진단(`diagnosis`)을 사유에 싣는다. 사람이 이어서 처리할 때 필요한 원인이 거기에만 있다.
    """
    rule = classify.classify(signal.for_classify())
    agreed, why = classify.agreed(rule, model_verdict)
    if not agreed:
        stopped_by = rule if rule is not classify.Verdict.CODE else model_verdict
        reason = f"모형의 진단: {diagnosis}{NEWLINE}{why}" if diagnosis else why
        return Refusal(reason, verdict=stopped_by.value)
    return refuse_before_the_model(signal)


def steps_for_ledger(
    calls: Sequence[ModelCall], replies: Sequence[ModelReply]
) -> tuple[ledger.ModelStep, ...]:
    """모형 호출 기록을 원장의 모양으로. 단계 이름을 그대로 옮긴다 — 그 이름으로 계획을 지켰는지
    확인하므로 여기서 다듬으면 확인이 어긋난다."""
    return tuple(
        ledger.ModelStep(
            name=call.step,
            model=reply.model or call.size,
            input_tokens=reply.input_tokens,
            output_tokens=reply.output_tokens,
            # 계획과 대조하는 것은 **부른 쪽이 정한 크기**다. 모형이 돌려준 이름으로 대조하면
            # 이름과 크기를 견주는 일이 되어 늘 어긋난다.
            size=call.size,
        )
        for call, reply in zip(calls, replies, strict=False)
    )


def records_for_ledger(changes: Sequence[fences.Change]) -> tuple[ledger.ChangeRecord, ...]:
    return tuple(
        ledger.ChangeRecord(path=change.path, diff=change.diff, rationale=change.rationale or "")
        for change in changes
    )


PROPOSAL_FORMAT = """\
{"changes": [
  {"path": "<이미 있는 파일>", "edits": [{"old": "<파일에 있는 그대로의 글>", "new": "<바꿀 글>"}],
   "rationale": "<이 변경이 고친 오류와 어떻게 이어지는지>", "kind": "code" 또는 "test"},
  {"path": "<새 파일>", "content": "<전체 본문>", "rationale": "...", "kind": "test"}]}
`old`는 그 파일에 **정확히 한 번** 나와야 한다. 들여쓰기와 줄바꿈까지 그대로 옮기고, 한 번만 나오도록
앞뒤 줄을 포함한다."""


class ProposalUnusable(RuntimeError):
    """수정안을 파일에 적용할 수 없다. 사유를 붙여 다시 물으면 나을 수 있다."""


@dataclass(frozen=True)
class ProposedChange:
    """모형이 내놓은 한 변경."""

    path: str
    content: str
    rationale: str = ""
    #: `"code"` 또는 `"test"`. 네 번 돌리는 절차가 시험을 먼저 올리므로 가려야 한다.
    kind: str = "code"


def proposal_from_reply(text: str, root: Path) -> list[ProposedChange]:
    """모형의 답에서 수정안을 꺼낸다. 모양이 아니면 **예외로 멈춘다** — 빈 수정안으로 이어가면
    그 회차가 "바꾼 것이 없다"로 기록되고, 모형이 답을 못 낸 것과 구별되지 않는다."""
    try:
        payload = json.loads(_json_block(text))
    except ValueError as broken:
        raise ProposalUnusable(f"답이 올바른 JSON이 아니다: {broken}") from broken
    changes = payload.get("changes")
    if not isinstance(changes, list) or not changes:
        raise ProposalUnusable("수정안에 변경이 하나도 없다")
    proposed: dict[str, ProposedChange] = {}
    for item in changes:
        if not isinstance(item, dict) or not item.get("path"):
            raise ProposalUnusable("변경에 `path`가 없다")
        path = str(item["path"]).replace("\\", "/")
        # 한 파일의 변경을 여러 항목으로 나눠 낼 수 있다. 앞 항목을 적용한 본문에 이어서 적용한다.
        earlier = proposed.get(path)
        target = root / path
        before = (
            earlier.content
            if earlier
            else (target.read_text(encoding="utf-8") if target.is_file() else None)
        )
        reasons = [earlier.rationale if earlier else "", str(item.get("rationale", ""))]
        proposed[path] = ProposedChange(
            path=path,
            content=_content_after(path, before, item),
            rationale=NEWLINE.join(reason for reason in reasons if reason),
            # 시험인지는 경로로 정한다. 표시가 틀리면 코드가 "시험"으로 먼저 올라가 네 번 돌리는
            # 절차가 다른 것을 잰다.
            kind="test" if path.startswith(fences.TEST_PREFIX) else "code",
        )
    return list(proposed.values())


def diagnosis_from_reply(text: str) -> tuple[classify.Verdict, str]:
    """진단 답에서 판정과 근거를 읽는다. 읽을 수 없으면 `ProposalUnusable`."""
    try:
        payload = json.loads(_json_block(text))
    except json.JSONDecodeError as broken:
        raise ProposalUnusable(f"답이 올바른 JSON이 아니다: {broken}") from broken
    verdict = payload.get("verdict") if isinstance(payload, dict) else None
    if verdict not in {one.value for one in classify.Verdict}:
        raise ProposalUnusable(f"`verdict`가 정해진 세 값이 아니다: {str(verdict)[:50]}")
    return classify.Verdict(verdict), str(payload.get("why", ""))


def _content_after(path: str, before: str | None, item: dict[str, object]) -> str:
    """`before`에 변경을 적용한 본문. 파일에 쓰지 않는다."""
    edits = item.get("edits")
    if not isinstance(edits, list) or not edits:
        if "content" not in item:
            raise ProposalUnusable(f"{path}: `edits`도 `content`도 없다")
        if before is not None and len(before) > MAX_CONTEXT_CHARS:
            raise ProposalUnusable(
                f"{path}: 일부만 보여 준 파일을 통째로 바꿀 수 없다 — 보지 못한 부분이 사라진다. "
                f"`edits`로 바꿀 것"
            )
        return str(item["content"])
    if before is None:
        raise ProposalUnusable(f"{path}: 없는 파일에는 `edits`를 쓸 수 없다")
    after = before
    for edit in edits:
        old = str(edit.get("old", "")) if isinstance(edit, dict) else ""
        found = after.count(old) if old else 0
        if found != 1:
            raise ProposalUnusable(
                f"{path}: `old`가 파일에 {found}번 나온다(정확히 한 번이어야 한다): {old[:200]!r}"
            )
        after = after.replace(old, str(edit.get("new", "")))
    return after


def tidied(root: Path, change: ProposedChange) -> ProposedChange:
    """CI가 요구하는 서식으로 맞춘다. 저절로 고쳐지지 않는 지적이 남으면 수정안을 돌려보낸다.

    맞추지 않으면 시험을 모두 통과한 수정도 PR의 서식 검사에서 막혀 병합되지 않는다.
    """
    if not change.path.endswith(".py"):
        return change
    content = change.content
    for action in (["check", "--fix", "--quiet", "--output-format", "concise"], ["format"]):
        done = subprocess.run(
            [sys.executable, "-m", "ruff", *action, "--stdin-filename", change.path, "-"],
            cwd=root,
            input=content.encode("utf-8"),
            capture_output=True,
            timeout=60,
            check=False,
        )
        if done.returncode != 0:
            said = done.stderr.decode("utf-8", "replace").strip()
            raise ProposalUnusable(f"{change.path}: 서식 검사를 통과하지 못한다{NEWLINE}{said}")
        content = done.stdout.decode("utf-8")
    return replace(change, content=content)


def _json_block(text: str) -> str:
    """답에서 JSON 덩어리만. 모형이 앞뒤에 글을 붙이는 것을 실패로 만들지 않는다."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ProposalUnusable(f"답에서 JSON을 찾지 못했다: {text[:200]}")
    return text[start : end + 1]


def diff_for(root: Path, change: ProposedChange) -> tuple[str, bool]:
    """저장소의 현재 내용과 비교해 diff를 만든다. (diff, 새 파일인가).

    모형이 적은 diff를 쓰지 않는 이유는 `PROPOSAL_FORMAT`에 있다.
    """
    import difflib

    target = root / change.path
    is_new = not target.is_file()
    before = [] if is_new else target.read_text(encoding="utf-8").splitlines(keepends=True)
    after = change.content.splitlines(keepends=True)
    diff = "".join(difflib.unified_diff(before, after, fromfile=change.path, tofile=change.path))
    return diff, is_new


def as_fence_changes(root: Path, proposed: Sequence[ProposedChange]) -> list[fences.Change]:
    changes = []
    for change in proposed:
        diff, is_new = diff_for(root, change)
        changes.append(
            fences.Change(
                path=change.path,
                diff=diff,
                rationale=change.rationale or None,
                is_new=is_new,
            )
        )
    return changes


@dataclass
class Workspace:
    """고리가 일하는 작업 복사본. 쓴 것을 되돌릴 수 있게 원래 내용을 들고 있다."""

    root: Path
    _saved: dict[str, str | None] = field(default_factory=dict)

    def write(self, change: ProposedChange) -> None:
        target = self.root / change.path
        if change.path not in self._saved:
            self._saved[change.path] = (
                target.read_text(encoding="utf-8") if target.is_file() else None
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(change.content, encoding="utf-8")

    def restore(self, paths: Sequence[str] = ()) -> None:
        """쓴 것을 되돌린다. `paths`가 비면 전부.

        **네 번 돌리는 절차가 이것으로 선다** — 시험만 올린 상태에서 돌리려면 코드 쪽을 되돌릴
        수 있어야 하고, 그 되돌리기가 틀리면 "고치기 전에 빨갰다"는 관찰이 거짓이 된다.
        """
        for path in list(paths) or list(self._saved):
            if path not in self._saved:
                continue
            original = self._saved[path]
            target = self.root / path
            if original is None:
                target.unlink(missing_ok=True)
            else:
                target.write_text(original, encoding="utf-8")


def observe_four_runs(
    workspace: Workspace,
    proposed: Sequence[ProposedChange],
    run: Runner,
    *,
    suite_before: testgen.Result = testgen.Result.NOT_RUN,
) -> testgen.Observations:
    """시험을 네 번 돌린다 — 표는 `src/core/services/repair/testgen.py` 머리말에 있다.

    같은 기준선에서 이미 본 `suite_before`를 넘기면 그 한 번은 다시 돌리지 않는다.

    순서가 판정이다. **고치기 전에 새 시험이 빨간지를 먼저 본다**: 시험만 올리고 코드는 올리지
    않은 상태에서 돌린다. 코드를 함께 올린 뒤에 "되돌려 보는" 쪽으로 하면 되돌리기가 완전했는지를
    따로 믿어야 하는데, 여기서는 아직 올리지 않았으므로 믿을 것이 없다.
    """
    code = [change for change in proposed if change.kind != "test"]
    tests = [change for change in proposed if change.kind == "test"]
    if not tests:
        # 시험이 하나도 없으면 **무엇을 재야 하는지가 없다.** 빈 목록으로 pytest를 부르면 스위트
        # 전체가 "새 시험"으로 측정되고, 그 색이 `revert_went_red`로 원장에 적힌다 — 다른 것을
        # 재고 그 값을 이 회차의 증거라고 적는 상태다. 뒤의 판정이 어차피 거절하므로 여기서
        # 떨어뜨리면 네 번 돌리는 값비싼 일도 아낀다.
        raise NoTestsProposed(
            "수정안에 시험 변경이 하나도 없다 — 고친 것을 지키는 유일한 장치가 시험이고, "
            "없으면 무엇을 재야 하는지도 정해지지 않는다."
        )

    suite_before_output = ""
    if suite_before is testgen.Result.NOT_RUN:
        suite_before, suite_before_output = pytest_report(run)
    if suite_before is testgen.Result.RED:
        # 여기서 멈춘다. 네 번 돌리는 값비싼 일을 더 하지 않고, **어느 시험이 빨간지를**
        # 들고 나간다 — 뒤의 판정이 어차피 거절하고, 그때는 이 출력이 남아 있지 않다.
        raise SuiteAlreadyRed(_failing_tests(suite_before_output))
    for change in tests:
        workspace.write(change)
    new_before = pytest_result(run, [change.path for change in tests])
    for change in code:
        workspace.write(change)
    new_after, new_after_output = pytest_report(run, [change.path for change in tests])
    suite_after, suite_after_output = pytest_report(run)
    red_output = new_after_output if new_after is testgen.Result.RED else ""
    red_output += suite_after_output if suite_after is testgen.Result.RED else ""
    failures = ""
    if red_output:
        # 사유는 빨간 파일만 다시 돌려 얻는다. 전체를 자세히 돌리면 출력이 길어 사유가 묻힌다.
        files = _failing_files(red_output)
        detail = pytest_report(run, files, traceback="short")[1] if files else red_output
        failures = _failing_tests(red_output) + NEWLINE + detail[-MAX_FAILURE_CHARS:]

    return testgen.Observations(
        new_tests_before_fix=new_before,
        new_tests_after_fix=new_after,
        suite_before_fix=suite_before,
        suite_after_fix=suite_after,
        failures=failures,
    )


DIAGNOSE_PROMPT = """\
아래 오류가 **이 저장소의 코드를 고쳐서 나을 종류인지** 판정한다.

판정은 셋 중 하나다.
- code: 저장소 안에 고칠 것이 있다.
- environment: 기계·한도·외부 사이트 쪽이다. 코드를 고쳐서 낫지 않는다.
- refusal: 서버가 약속대로 거절한 것이다. 고칠 것이 아니다.

거절을 code로 보지 말 것. 거절을 "고치면" 그 검사가 약해지고, 오류와 함께 울타리가 사라진다.

메모리나 시간 상한에 걸린 것(`limit`이 memory나 time)은, 코드가 같은 일을 더 적은 메모리나 더 적은
왕복으로 할 수 있으면 code다. 그때는 무엇이 메모리나 시간을 쓰는지 자리를 집어 적는다. 상한 자체가
작거나 외부 사이트가 느려서 걸린 것이면 environment다.

`읽기 전용`이라고 적힌 파일은 고칠 수 없다. 거기를 고쳐야만 낫는 오류라면 environment로 답하고 어디를
어떻게 고쳐야 하는지 적는다 — 사람이 이어받는다. 그 파일을 **부르는 쪽**이 잘못 부른 것이면 부르는 쪽이
고칠 자리다.

신호:
{signal}

맥락으로 읽은 파일:
{context}

JSON만 돌려준다: {{"verdict": "code|environment|refusal", "why": "<한 문단>"}}"""

DIAGNOSE_AGAIN_PROMPT = """\
{prompt}

앞서 낸 답은 읽을 수 없었다. 사유:
{problem}

도구를 부르거나 설명을 붙이지 말고 위에 적은 모양의 JSON만 다시 낸다."""

EDIT_PROMPT = """\
아래 오류를 고친다. 맥락으로 읽은 파일 안에서만 고친다 — 읽지 않은 파일을 바꾸면 거부된다.

지켜야 하는 것:
- 시험을 지우거나 `skip`을 붙이거나 단정을 약하게 바꾸지 않는다. **조건이 붙은 것도 포함한다**
  — `skipif`, `xfail`, `importorskip`, `collect_ignore` 어느 것도 쓰지 않는다. 이 자리에서
  건너뛸 이유는 없다: 고친 것이 맞는지 재지 못하는 시험은 증거가 아니다. 울타리가 이것을
  막으므로, 썼다면 그 회차는 통째로 버려진다.
- 다음은 바꿀 수 없다. 하나라도 바꾸면 회차가 통째로 버려진다: {read_only}
- 메모리나 시간 상한에 걸린 오류는 **같은 결과를** 더 적은 메모리나 왕복으로 얻게 고친다. 상한을
  늘리거나, 수집하는 항목·필드를 줄이거나, 결과를 자르지 않는다.
- **진단이 짚은 주된 원인을 먼저 고친다.** 곁가지 개선만 하면 고장은 그대로 남는다. 원인을 고치는 데
  필요하지 않은 변경은 하지 않는다.
- 시험은 **그 원인을** 재현한다. 메모리면 문제의 크기와 같은 입력을 넣고 `tracemalloc`의 최고치를,
  왕복이면 호출 횟수를 잰다. 함수가 몇 번 불렸는지 같은 간접 증거로 메모리 문제를 대신하지 않는다.
- 바꾼 파일마다 그 변경이 고친 오류와 어떻게 이어지는지 적는다(스무 자 이상).
- **고치기 전에는 빨갛고 고친 뒤에는 초록인 시험**을 함께 쓴다. 고치기 전에도 통과하는 시험은
  인정되지 않는다.

신호:
{signal}

진단:
{diagnosis}

맥락으로 읽은 파일:
{context}

JSON만 돌려준다: {format}"""

RED_TESTS = """\
{reasons}

앞서 낸 수정안:
{proposal}

빨간 시험과 사유:
{failures}

기존 시험이 빨간 것이면 먼저 수정안이 지켜야 할 동작을 깼는지 본다. 깼으면 코드를 고친다. 시험이 쓰는
가짜 응답이나 준비 단계가 새 호출 순서에 맞지 않아 빨간 것이면 그 준비 단계를 맞춘다. 시험이 확인하는
값과 단정은 바꾸지 않는다.

빨간 시험의 파일:
{files}"""

RETRY_PROMPT = """\
{prompt}

앞서 낸 수정안은 받아들여지지 않았고 저장소는 고치기 전으로 되돌렸다. 사유:
{problem}

같은 조건으로 전체 수정안을 다시 낸다."""


def _rendered_context(context: dict[str, str]) -> str:
    return NEWLINE.join(
        f"--- {path}{' (읽기 전용)' if fences.is_read_only(path) else ''} ---{NEWLINE}{body}"
        for path, body in context.items()
    )


def _read_only_list() -> str:
    return ", ".join(f"`{pattern}`" for pattern, _ in (*fences.READ_ONLY, *fences.READ_ONLY_NAMES))


NEWLINE = chr(10)


@dataclass
class Round:
    """한 회차가 남긴 것. 거절이면 `refusal`만 채워진다."""

    run: ledger.RepairRun | None = None
    observations: testgen.Observations = field(default_factory=testgen.Observations)
    refusal: Refusal | None = None
    blocked_because: tuple[str, ...] = ()
    #: 그중 **울타리를 넘은 것**만. 울타리를 조정할 근거로 세는 값이므로 다른 사유와 섞지 않는다.
    crossed_fences: tuple[str, ...] = ()
    #: 고치기 전부터 빨갰던 시험들. 비어 있지 않으면 이 회차는 아무것도 재지 못했다.
    suite_already_red: str = ""


def one_round(
    signal: Signal,
    *,
    model: Model,
    workspace: Workspace,
    run_tests: Runner,
    extra_context: tuple[str, ...] = (),
) -> Round:
    """진단 → 수정 → 시험까지 한 바퀴. 병합·배포는 부르는 쪽(`dags/auto_repair.py`)이 한다.

    여기서 멈추는 세 자리를 **다른 값으로** 돌려준다: 손대지 않기로 한 것(`refusal`), 울타리에
    걸린 것(`blocked_because`), 그리고 돌아간 것(`run`). 셋을 하나로 합치면 "고리가 일을 안
    했다"와 "고리가 막혔다"가 같은 모양으로 기록되고, 그 둘은 사람이 해야 하는 일이 다르다.
    """
    # **모형을 부르기 전에** 답이 나오는 거절을 먼저 본다. 뒤에 두면 큰 모형 한 번을 쓰고
    # 나서 거절하게 되고, 그것은 이 울타리가 아끼려던 바로 그 값이다.
    early = refuse_before_the_model(signal)
    if early is not None:
        return Round(refusal=early)
    plan = diagnose.context_plan(list(signal.frames), extra=extra_context)
    context = read_context(workspace.root, plan, signal.frames)
    rendered = _rendered_context(context)
    described = json.dumps(
        {
            "code": signal.code,
            "http_status": signal.http_status,
            "details": signal.details,
            "exception": signal.exception,
            "message": signal.message,
            "frames": [f"{one.file}:{one.line} {one.function}" for one in signal.frames],
        },
        ensure_ascii=False,
    )

    diagnose_prompt = DIAGNOSE_PROMPT.format(signal=described, context=rendered)
    calls = [ModelCall("diagnose", diagnose.BIG, diagnose_prompt)]
    replies = [model(calls[0])]
    try:
        model_verdict, why = diagnosis_from_reply(replies[0].text)
    except ProposalUnusable as problem:
        # 모형은 가끔 판정 대신 다른 글을 적는다. 사유를 알려 한 번 더 묻고, 그래도 읽지 못하면
        # 회차를 깨뜨리지 않고 "손대지 않음"으로 끝내 사람에게 넘긴다.
        calls.append(
            ModelCall(
                "diagnose",
                diagnose.BIG,
                DIAGNOSE_AGAIN_PROMPT.format(prompt=diagnose_prompt, problem=problem),
            )
        )
        replies.append(model(calls[-1]))
        try:
            model_verdict, why = diagnosis_from_reply(replies[-1].text)
        except ProposalUnusable as still:
            return Round(refusal=Refusal(f"모형의 진단을 읽을 수 없다: {still}"))

    refusal = should_attempt(signal, model_verdict, why)
    if refusal is not None:
        return Round(refusal=refusal)

    edit_prompt = EDIT_PROMPT.format(
        signal=described,
        diagnosis=why,
        context=rendered,
        read_only=_read_only_list(),
        format=PROPOSAL_FORMAT,
    )
    prompt = edit_prompt
    suite_before = testgen.Result.NOT_RUN
    for attempt in range(MAX_EDIT_RETRIES + 1):
        last = attempt == MAX_EDIT_RETRIES
        calls.append(ModelCall("edit", diagnose.SMALL, prompt))
        replies.append(model(calls[-1]))
        try:
            proposed = [
                tidied(workspace.root, change)
                for change in proposal_from_reply(replies[-1].text, workspace.root)
            ]
        except ProposalUnusable as problem:
            if last:
                return Round(refusal=Refusal(f"모형의 수정안을 적용할 수 없다: {problem}"))
            prompt = RETRY_PROMPT.format(prompt=edit_prompt, problem=problem)
            continue
        changes = as_fence_changes(workspace.root, proposed)

        ok, crossed, other_reasons = diagnose.may_proceed(
            diagnose.Proposal(context_read=tuple(context), changes=tuple(changes))
        )
        if not ok:
            # 넘은 울타리와 그 밖의 사유를 **따로** 들고 간다. 섞으면 울타리 수가 울타리를 넓힐지
            # 좁힐지 정하는 근거로 쓸 수 없게 된다.
            return Round(
                blocked_because=tuple(crossed) + tuple(other_reasons), crossed_fences=tuple(crossed)
            )

        try:
            observations = observe_four_runs(
                workspace, proposed, run_tests, suite_before=suite_before
            )
        except NoTestsProposed as problem:
            workspace.restore()
            # 울타리가 아니라 증거가 없는 것이다. 울타리 수에 섞으면 울타리를 조정할 근거가 흐려진다.
            return Round(refusal=Refusal(str(problem)))
        except SuiteAlreadyRed as already:
            workspace.restore()
            # **회차의 잘못이 아니다.** 고치기 전부터 빨간 저장소를 들고 사람이 할 일은 이 회차를
            # 다시 돌리는 것이 아니라 그 시험을 보는 것이다 — 그래서 결말을 따로 둔다.
            return Round(suite_already_red=str(already))
        except BaseException:
            # **쓴 것을 반드시 되돌린다.** 거절된 회차의 수정이 디스크에 남으면 다음 회차의
            # "고치기 전 스위트"가 그 잔재 위에서 돌아 빨개지고, 그 뒤 모든 회차가 "원래 빨갰다"로
            # 거절된다 — 고리가 조용히 영구 정지한다.
            workspace.restore()
            raise
        reasons = testgen.evidence_problems(observations)
        if not reasons or last:
            break
        workspace.restore()
        suite_before = observations.suite_before_fix
        # 깨진 시험의 파일도 읽은 것으로 친다. 넣지 않으면 그 준비 단계를 고칠 수 없다.
        broken = _broken_test_files(workspace.root, observations.failures)
        context.update(broken)
        prompt = RETRY_PROMPT.format(
            prompt=edit_prompt,
            problem=RED_TESTS.format(
                reasons=NEWLINE.join(reasons),
                proposal=_json_block(replies[-1].text),
                failures=observations.failures or "(없음)",
                files=_rendered_context(broken) or "(없음)",
            ),
        )
    return Round(
        run=ledger.RepairRun(
            trace_id=signal.trace_id,
            trigger=signal.code or signal.exception,
            rule_verdict=classify.classify(signal.for_classify()).value,
            model_verdict=model_verdict.value,
            context_read=tuple(context),
            steps=steps_for_ledger(calls, replies),
            changes=records_for_ledger(changes),
            tests_passed=observations.suite_after_fix is testgen.Result.GREEN,
            revert_went_red=testgen.revert_went_red(observations),
        ),
        observations=observations,
    )


def credential_problem_now() -> str | None:
    """지금 이 프로세스의 환경으로 고리를 시작해도 되는가.

    환경을 직접 읽지 않고 `get_settings()`를 지나는 이유: 이 저장소는 환경값을 읽는 자리를
    하나로 두고, 검사기가 그것을 강제한다(`scripts/checks/env_access.py`). 처음에는
    `os.environ`을 직접 읽었는데 그 규칙을 그대로 어겼다 — 자격증명이라서 예외가 되는 것이 아니고,
    오히려 **어느 이름을 보는지가 설정에 적혀 있어야** 바꾸는 사람이 그 손잡이를 찾을 수 있다.
    """
    settings = get_settings()
    return budget.credential_problem(
        {
            budget.FORBIDDEN_CREDENTIAL: settings.anthropic_api_key,
            budget.LOOP_CREDENTIAL: settings.claude_code_oauth_token,
            budget.GITHUB_CREDENTIAL: settings.gh_token,
        }
    )


#: 회차가 갈라져 나올 자리. 지난 회차의 가지에서 갈라지면 **거절된 커밋이 다음 배포에 함께
#: 실린다** — 트리는 깨끗하고 기동 검사도 통과하므로 아무 신호가 없다.
#: 회차가 기준선으로 삼는 가지. 병합이 들어가는 가지와 **같아야** 한다 — 다르면 회차는 A를
#: 기준으로 고치고 병합은 B로 들어가, 고친 것이 배포될 자리에 없다. 손잡이로 빼 둔 이유는
#: 기본 가지 이름이 저장소마다 다르고, 틀리면 `prepare`가 실패해 모든 회차가 시작조차 못 한다는
#: 것이 그때서야 드러나기 때문이다.
DEFAULT_BRANCH = "main"


def preparation_commands(branch: str = DEFAULT_BRANCH) -> tuple[tuple[str, ...], ...]:
    """회차를 시작하기 전에 작업 복사본을 **원격의 기준선으로** 돌린다.

    파일만 되돌리는 것으로는 모자랐다: 통합이 커밋까지 간 뒤 밀기나 병합에서 실패하면 트리는
    깨끗한데 복사본은 거절된 커밋을 얹은 가지에 남는다. 다음 회차가 그 가지에서 갈라지면
    지난 회차의 거절된 변경이 함께 배포된다.

    `--force`와 `-x`를 주는 이유: 중간에 끊긴 회차가 남긴 변경과 git이 무시하는 파일까지 지워야
    사람이 정리하지 않아도 다음 회차가 깨끗한 상태에서 시작한다.
    """
    return (
        ("git", "fetch", "--prune", "origin"),
        ("git", "checkout", "--force", branch),
        ("git", "reset", "--hard", f"origin/{branch}"),
        ("git", "clean", "-fdx"),
    )


def run_in_order(run: Runner, commands: Sequence[Sequence[str]]) -> tuple[bool, str]:
    """순서대로 돌리고, 한 줄이라도 실패하면 거기서 멈춘다 — 절반만 적용된 상태에서 이어 가면
    그 결과가 무엇을 뜻하는지 알 수 없다."""
    transcript = []
    for command in commands:
        ok, output = run(command)
        transcript.append(f"$ {' '.join(command)}{NEWLINE}{output}")
        if not ok:
            return False, NEWLINE.join(transcript)
    return True, NEWLINE.join(transcript)


def prepare(run: Runner, branch: str = DEFAULT_BRANCH) -> tuple[bool, str]:
    """작업 복사본을 원격의 기준선으로 돌린다."""
    return run_in_order(run, preparation_commands(branch))


def _head(run: Runner) -> str:
    return run(("git", "rev-parse", "HEAD"))[1].strip()


def _runs_from(root: Path) -> bool:
    """이 프로그램이 작업 복사본 안의 파일로 실행됐는가."""
    return Path(__file__).resolve().is_relative_to(root)


def _restart() -> None:
    """같은 인자로 처음부터 다시 실행한다.

    기준선을 맞추면 디스크의 이 프로그램도 바뀌지만, 이미 읽어 들인 코드는 그대로다. 다시 시작하지
    않으면 배포한 뒤의 첫 회차가 고치기 전의 고리로 실행된다.
    """
    sys.stdout.flush()
    sys.stderr.flush()
    os.execv(sys.executable, [sys.executable, *sys.orig_argv[1:]])


def commit_commands(branch: str, message: str, paths: Sequence[str]) -> tuple[tuple[str, ...], ...]:
    """고친 것을 새 가지에 커밋한다.

    `git add -A`를 쓰지 않는 이유: 그것은 **선언되지 않은 파일까지** 싣는다. 울타리는 제안에
    적힌 본문만 보므로, 제안 밖에서 생긴 파일은 아무 판정도 받지 않은 채 커밋되고 배포된다.
    """
    return (
        ("git", "checkout", "-b", branch),
        ("git", "add", "--", *paths),
        ("git", "commit", "-m", message),
    )


def revert_commands(
    branch: str, commits: Sequence[str], message: str
) -> tuple[tuple[str, ...], ...]:
    """병합한 커밋들을 새 가지에서 되돌린다. 나중에 병합한 것부터 되돌려야 충돌하지 않는다."""
    return (
        ("git", "checkout", "-b", branch),
        ("git", "revert", "--no-commit", *reversed(commits)),
        ("git", "commit", "-m", message),
    )


def wait_for_checks(
    run: Runner, branch: str, *, sleep: Callable[[float], None] = time.sleep
) -> tuple[bool, str]:
    """PR의 CI가 끝날 때까지 기다린다. 전부 통과했을 때만 `True`다.

    가지를 민 직후에는 검사가 등록되지 않아 `gh`가 실패로 끝난다. 그 상태를 CI 실패와 구분해
    정해진 시간만큼 다시 묻는다.
    """
    command = ["gh", "pr", "checks", branch, "--watch", "--fail-fast", "--interval", "20"]
    for _ in range(CHECKS_APPEAR_SECONDS // CHECKS_POLL_SECONDS):
        passed, output = run(command)
        if passed or "no checks reported" not in output:
            return passed, output
        sleep(CHECKS_POLL_SECONDS)
    return False, f"{CHECKS_APPEAR_SECONDS}초 안에 PR의 CI가 등록되지 않았다"


@dataclass(frozen=True)
class Merge:
    """PR 하나가 남긴 것. `commit`이 비어 있으면 병합되지 않았다."""

    commit: str
    pull_request: str
    log: str

    def as_payload(self, done: str, undone: str) -> dict[str, object]:
        return {
            "action": done if self.commit else undone,
            "commit": self.commit,
            "pull_request": self.pull_request,
            "reason": "" if self.commit else self.log[-1500:],
        }


def _pull_request(run: Runner, branch: str) -> dict[str, object]:
    found, output = run(["gh", "pr", "view", branch, "--json", "url,state,mergeCommit"])
    return json.loads(_json_block(output)) if found else {}


def merge_through_pull_request(
    run: Runner,
    commands: Sequence[Sequence[str]],
    branch: str,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> Merge:
    """커밋을 만들고 PR을 열어, **CI가 통과했을 때만** 병합한다.

    main에 병합되면 GitHub Actions가 배포한다. CI를 기다리지 않으면 시험에 실패한 코드가 main에
    남고, 그 뒤의 모든 배포가 막힌다.

    병합 여부는 병합 명령의 종료 코드가 아니라 PR의 상태로 판단한다. 병합된 뒤 응답만 실패하면
    종료 코드로는 "병합하지 않았다"가 되고, 배포된 커밋을 아무도 확인하지 않게 된다.

    CI가 실패한 PR은 닫지 않고 남긴다 — 무엇이 실패했는지 사람이 그 화면에서 본다.
    """
    opened, log = run_in_order(
        run,
        (
            *commands,
            ("git", "push", "--set-upstream", "origin", branch),
            ("gh", "pr", "create", "--base", DEFAULT_BRANCH, "--head", branch, "--fill"),
        ),
    )
    if not opened:
        return Merge("", "", log)
    url = str(_pull_request(run, branch).get("url") or "")
    passed, checks = wait_for_checks(run, branch, sleep=sleep)
    if not passed:
        return Merge("", url, f"PR의 CI가 통과하지 않아 병합하지 않았다.{NEWLINE}{checks}")
    _, output = run(["gh", "pr", "merge", branch, "--squash"])
    merged = _pull_request(run, branch)
    commit = str(cast(dict, merged.get("mergeCommit") or {}).get("oid") or "")
    if merged.get("state") != "MERGED" or not commit:
        return Merge("", url, f"CI는 통과했는데 병합되지 않았다.{NEWLINE}{output}")
    # 가지를 지우지 못해도 병합은 끝났으므로 결과를 바꾸지 않는다.
    run(["git", "push", "origin", "--delete", branch])
    return Merge(commit, url, output)


def environment_problem(run: Runner, workspace: Path, *, needs_model: bool = True) -> str | None:
    """이 자리에서 회차를 돌릴 수 있는가. 못 하면 그 사유.

    기동 전에 본다. 돌다가 알면 그 회차는 반쯤 일한 상태로 끝나고, 그 상태는 작업 복사본에
    잔재를 남긴다. 그리고 "환경이 없어서 못 했다"가 "고칠 수 없었다"처럼 보인다 — 사람이 해야
    하는 일이 전혀 다르다.
    """
    if not (workspace / ".git").exists():
        return (
            f"{workspace}가 git 복사본이 아니다 — 고친 것을 커밋할 수 없고, 커밋되지 않은 수정은 "
            f"배포에 도달하지 못한다(배포는 커밋된 HEAD를 묶는다)."
        )
    if sys.version_info < MINIMUM_PYTHON:
        wanted = ".".join(str(part) for part in MINIMUM_PYTHON)
        return (
            f"해석기가 {sys.version.split()[0]}이다 — 이 저장소는 {wanted} 이상을 쓴다"
            f"(PEP 695 문법). 낮은 해석기에서는 **시험 수집이 통째로 터지고**, 그 빨강은 "
            f"'고치기 전부터 빨갰다'로 읽혀 모든 회차가 거절된다."
        )
    needed = [
        ("git", "고친 것을 커밋해야 배포에 도달한다"),
        ("gh", "병합이 이 고리의 통합 단계다"),
    ]
    if needs_model:
        # 모형 없이 흐름만 돌릴 때는 모형 명령줄이 필요 없다.
        needed.append(("claude", "모형을 부르지 못하면 진단이 시작되지 않는다"))
    for tool, why in needed:
        found, _ = run(["sh", "-lc", f"command -v {tool}"])
        if not found:
            return f"{tool}가 고리 이미지에 없다 — {why}."
    named, _ = run(["git", "config", "user.email"])
    if not named:
        return "git에 사용자 이름·메일이 없다 — `git commit`이 실패한다."
    # **밀 수 있는지를 실제로 묻는다.** 공개 저장소는 읽기가 인증 없이 되므로 읽어 보는 것으로는
    # 토큰이 유효한지 알 수 없고, `gh auth status`는 토큰이 만료돼도 성공으로 끝나는 판이 있다.
    # 모의 밀기는 쓰기 권한을 요구하고 원격에는 아무것도 남기지 않는다.
    pushable, output = run(
        ["git", "push", "--dry-run", "origin", "HEAD:refs/heads/repair/permission-check"]
    )
    if not pushable:
        return (
            f"{budget.GITHUB_CREDENTIAL}으로 원격에 밀 수 없다 — 토큰이 만료됐거나 쓰기 권한이 "
            f"없다. 필요한 권한은 docs/secrets-and-config.md에 있다. {output.strip()[-300:]}"
        )
    ok, _ = run([sys.executable, "-c", "import pytest"])
    if not ok:
        return (
            f"이 해석기({sys.executable})에 pytest가 없다 — 시험을 돌릴 수 없으면 고친 것이 "
            f"맞는지 확인할 길이 없고, 확인하지 못한 수정은 병합하지 않는다."
        )
    return None


def _round_payload(round_outcome: Round) -> dict[str, object]:
    """회차 결과를 오케스트레이터가 읽을 모양으로.

    셋을 **다른 열로** 적는다: 손대지 않기로 한 것, 울타리에 걸린 것, 돌아간 것. 하나로 합치면
    "고리가 일을 안 했다"와 "고리가 막혔다"가 같은 모양으로 남고, 그 둘은 사람이 해야 하는 일이
    다르다.
    """
    if round_outcome.refusal is not None:
        return {
            "action": "refused",
            "reason": round_outcome.refusal.reason,
            "verdict": round_outcome.refusal.verdict,
        }
    if round_outcome.suite_already_red:
        # 다른 거절과 **같은 칸에 넣지 않는다.** 사람이 할 일이 전혀 다르고, 어느 시험인지가
        # 여기 적혀야 그 하나를 찾으려 저장소 전체를 손으로 돌리지 않는다.
        return {
            "action": "suite_dirty",
            "reason": "고치기 전부터 저장소의 시험이 빨갛다 — 이 회차는 아무것도 재지 못했다. "
            "고리가 고칠 것이 아니라 그 시험을 사람이 봐야 한다.",
            "failing_tests": round_outcome.suite_already_red,
        }
    if round_outcome.blocked_because:
        return {
            "action": "blocked",
            "reasons": list(round_outcome.blocked_because),
            # 울타리에 걸린 사유는 **울타리 열에만** 적는다. 그 수가 울타리를 조정할 유일한
            # 데이터이고, "읽지 않고 썼다" 같은 사유가 섞이면 셀 수 없다.
            "crossed_fences": list(round_outcome.crossed_fences),
        }
    run = round_outcome.run
    assert run is not None
    ok, reasons = release.may_merge(run, round_outcome.observations)
    return {
        "action": "merge_ok" if ok else "not_merged",
        "reasons": reasons,
        "failing_tests": _failing_tests(round_outcome.observations.failures),
        "detail": ledger.as_audit_detail(run),
        "trace_id": run.trace_id,
        "plan_violations": diagnose.model_plan_violations(
            [(step.name, step.size) for step in run.steps]
        ),
    }


def workflow_runs(run: Runner, workflow: tuple[str, str]) -> list[delivery.WorkflowRun]:
    """main에서 실행된 최근 workflow 목록. 조회하지 못하면 예외로 올린다 — 빈 목록으로 두면
    조회 실패가 "아직 실행되지 않았다"로 기록된다."""
    name, event = workflow
    fields = "headSha,status,conclusion,createdAt,updatedAt,url"
    command = ["gh", "run", "list", "--workflow", name, "--branch", DEFAULT_BRANCH]
    ok, output = run([*command, "--event", event, "--limit", "30", "--json", fields])
    if not ok:
        raise RuntimeError(f"{name}의 실행 기록을 조회하지 못했다: {output.strip()[-300:]}")
    return [
        delivery.WorkflowRun(
            head_sha=item["headSha"],
            status=item["status"],
            conclusion=item["conclusion"] or "",
            created_at=datetime.fromisoformat(item["createdAt"]),
            updated_at=datetime.fromisoformat(item["updatedAt"]),
            url=item["url"],
        )
        for item in json.loads(output)
    ]


def _settle_payload(
    state: dict[str, object], run: Runner, *, now: datetime | None = None
) -> dict[str, object]:
    """병합한 커밋의 배포·검증 결과를 확인하고 다음 동작을 정한다.

    결과가 아직 없으면 기다리지 않고 `"pending"`으로 끝낸다. 오케스트레이터 배포는 실행 중인 DAG
    회차가 끝나기를 기다리므로, 여기서 기다리면 배포와 고리가 서로를 기다리게 된다.
    """
    commit = str(state["commit"])
    try:
        result = delivery.judge(
            commit,
            ci=workflow_runs(run, CI_WORKFLOW),
            deploys=workflow_runs(run, DEPLOY_WORKFLOW),
            verifications=workflow_runs(run, VERIFY_WORKFLOW),
        )
    except RuntimeError as unreadable:
        # 일시적인 조회 실패로 배포 결과를 단정하지 않는다. 계속 실패하면 기다리는 시간의
        # 상한에 걸려 사람에게 넘어간다.
        result = delivery.Delivery(pending=True, evidence=(str(unreadable),))
    evidence = list(result.evidence)
    merged_at = datetime.fromisoformat(str(state["merged_at"]))
    if result.pending and not delivery.overdue(merged_at, now or datetime.now(UTC)):
        return {"action": "pending", "reason": "배포·검증이 끝나지 않았다", "evidence": evidence}
    if result.pending:
        hours = delivery.DEADLINE.total_seconds() / 3600
        outcome = release.Outcome(
            "escalate",
            f"병합 뒤 {hours:.0f}시간이 지났는데 배포·검증 결과가 없다 — {commit[:12]}이 "
            f"배포됐는지 사람이 확인해야 한다.",
        )
    else:
        outcome = release.next_step(
            release.ReleaseState(
                revision=commit,
                healthy=result.healthy,
                verified=result.verified,
                attempts=int(cast(int | str, state.get("attempts", 0) or 0)),
                is_revert=bool(state.get("is_revert")),
            )
        )
    with audited_round("repair_settle", kind=AuditKind.REPAIR, actor=ACTOR) as detail:
        # 추적 식별자와 리비전을 **다른 열에** 적는다. 한 열에 섞으면 회차 기록과 이 기록이
        # 이어지지 않는다 — 한쪽은 회차 추적, 한쪽은 커밋이 들어가기 때문이다.
        detail["trace_id"] = state.get("trace_id", "")
        detail["revision"] = commit
        detail["deployed"] = result.healthy
        detail["verified"] = result.verified
        detail["rolled_back_because"] = (
            outcome.reason if outcome.action in ("rollback", "escalate") else ""
        )
        detail["outcome"] = outcome.action
    return {"action": outcome.action, "reason": outcome.reason, "evidence": evidence}


def _revert_payload(state: dict[str, object], run: Runner) -> dict[str, object]:
    """이 고장에 병합했던 커밋을 모두 되돌리는 PR을 만들어 병합한다."""
    commits = [str(commit) for commit in cast(list[str], state["commits"])]
    based, log = prepare(run)
    if not based:
        return {"action": "not_reverted", "reason": log[-1500:]}
    branch = f"repair/revert-{commits[-1][:12]}"
    message = (
        f"revert: 자동 수정 고리 — 배포 후 검증을 통과하지 못한 수정을 되돌린다{NEWLINE}{NEWLINE}"
        f"추적: {state.get('trace_id', '')}{NEWLINE}"
        + NEWLINE.join(f"- 되돌린 커밋: {commit}" for commit in commits)
    )
    merged = merge_through_pull_request(run, revert_commands(branch, commits, message), branch)
    return merged.as_payload("reverted", "not_reverted")


def main(argv: Sequence[str] | None = None) -> int:
    """`round`는 고쳐서 병합하고, `settle`은 배포 결과로 다음 동작을 정하고, `revert`는 되돌린다.

    셋을 한 진입점에 두는 이유: 판정부를 불러오는 자리가 하나여야 한다. 둘로 두면 한쪽이 판정부의
    새 조건을 받지 못한 채로 남는다.
    """
    import argparse

    parser = argparse.ArgumentParser(description="자동 수정 고리 한 회차")
    parser.add_argument("stage", choices=["round", "settle", "revert"])
    parser.add_argument(
        "--input",
        required=True,
        help="이벤트(round) 또는 병합 기록(settle·revert)이 담긴 JSON 파일",
    )
    parser.add_argument("--workspace", default=".", help="고리가 일하는 작업 복사본")
    parser.add_argument("--big-model", default="claude-opus-5-5")
    parser.add_argument("--small-model", default="claude-haiku-5-5")
    parser.add_argument("--model-timeout", type=int, default=900)
    parser.add_argument(
        "--scripted",
        default="",
        help="모형 대신 미리 적어 둔 답이 담긴 JSON 파일 — 모형 없이 흐름을 돌려 볼 때 쓴다",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    root = Path(args.workspace).resolve()
    run_shell = shell_runner(root, timeout=CHECKS_TIMEOUT_SECONDS)
    if args.stage != "round":
        follow = _settle_payload if args.stage == "settle" else _revert_payload
        print(json.dumps(follow(payload, run_shell), ensure_ascii=False))
        return 0

    # 자격증명과 환경을 **일 시작 전에** 본다. 모형 없이 흐름을 돌려 볼 때는 모형 자격증명을
    # 요구하지 않는다(그것이 이 모드의 목적이다) — 그 밖의 환경은 그대로 본다.
    problem = (credential_problem_now() if not args.scripted else None) or environment_problem(
        run_shell, root, needs_model=not args.scripted
    )
    if problem:
        print(json.dumps({"action": "cannot_start", "reason": problem}, ensure_ascii=False))
        return 1

    model: Model = (
        ScriptedModel(
            replies=[
                ModelReply(**item)
                for item in json.loads(Path(args.scripted).read_text(encoding="utf-8"))
            ]
        )
        if args.scripted
        else ClaudeCli(
            big_model=args.big_model,
            small_model=args.small_model,
            timeout=args.model_timeout,
        )
    )
    # **기준선으로 먼저 돌린다.** 지난 회차가 거절된 커밋을 가지에 남겼을 수 있고, 거기서
    # 갈라지면 그 변경이 이번 배포에 함께 실린다.
    before = _head(run_shell)
    based, based_log = prepare(run_shell)
    if not based:
        print(
            json.dumps(
                {
                    "action": "cannot_start",
                    "reason": "작업 복사본을 기준선으로 돌리지 못했다 — 그 상태에서 도는 회차는 "
                    "무엇을 고쳤는지 말해 주지 못한다." + NEWLINE + based_log[-600:],
                },
                ensure_ascii=False,
            )
        )
        return 1

    if _runs_from(root) and _head(run_shell) != before:
        _restart()

    trace_id = str(payload.get("trace_id", ""))
    # **되돌릴 수 있는 쪽이 이 객체를 들고 있어야 한다.** 여기서 만들지 않고 아래에서 새로
    # 만들면 그 새 객체의 저장 표는 비어 있고, 되돌리기는 아무 일도 하지 않는다 — 조용히.
    workspace = Workspace(root=root)
    try:
        outcome = one_round(
            signal_from_event(payload),
            model=model,
            workspace=workspace,
            run_tests=run_shell,
        )
    except QuotaExhausted as waiting:
        # 미룬 회차는 **고장을 소비하지 않았다**. 시도 수를 올리지 않는 쪽이 부르는 쪽이고,
        # 그 판단의 근거가 이 이름이다.
        print(json.dumps({"action": "deferred", "reason": str(waiting)}, ensure_ascii=False))
        return 0
    except ModelUnavailable as unavailable:
        # 첫 호출 뒤에 실패했으면 디스크에 쓴 수정이 있을 수 있다.
        workspace.restore()
        print(
            json.dumps({"action": "cannot_start", "reason": str(unavailable)}, ensure_ascii=False)
        )
        return 1
    result = _round_payload(outcome)
    if result["action"] == "merge_ok":
        result.update(_integrate_and_record(run_shell, trace_id, outcome))
    else:
        # 받아들이지 못한 회차의 수정은 **디스크에 남기지 않는다.**
        workspace.restore()
    try:
        _record(result, trace_id, outcome)
    except RepairLedgerIncomplete as incomplete:
        # **판정의 출력이 기록 실패보다 먼저 나가야 한다.** 여기서 죽으면 거절된 회차가
        # `crashed`로 접혀 "무엇이 왜 거절됐는지"가 알림에서 사라진다 — 울타리를 조정할
        # 유일한 데이터가 그것이다.
        result["ledger_incomplete"] = str(incomplete)
    print(json.dumps(result, ensure_ascii=False))
    return 0


def _integrate_and_record(run: Runner, trace_id: str, outcome: Round) -> dict[str, object]:
    """고친 것을 PR로 병합하고 **병합 커밋**을 돌려준다.

    배포는 main의 커밋을 기준으로 하므로, 병합되지 않은 수정은 배포되지 않는다. 배포와 검증의
    결과는 이 커밋으로 찾는다.
    """
    assert outcome.run is not None
    branch = f"repair/{trace_id or 'unknown'}"
    message = (
        f"fix: 자동 수정 고리 — {outcome.run.trigger}{NEWLINE}{NEWLINE}"
        f"추적: {trace_id}{NEWLINE}"
        + NEWLINE.join(f"- {change.path}: {change.rationale}" for change in outcome.run.changes)
    )
    paths = [change.path for change in outcome.run.changes]
    merged = merge_through_pull_request(run, commit_commands(branch, message, paths), branch)
    return merged.as_payload("integrated", "not_integrated")


def _record(result: dict[str, object], trace_id: str, outcome: Round) -> None:
    """회차를 **감사 원장에** 남긴다. 알림과 작업 로그는 보존 기간이 지나면 사라진다.

    받아들여진 회차는 `audited_repair`로 남긴다 — 그쪽이 기록이 모자란 회차를 성공으로
    받아들이지 않는 판정을 들고 있다. 손대지 않기로 한 회차와 울타리에 걸린 회차는 `RepairRun`이
    없으므로 종류와 사유만 남긴다. **그 둘도 남겨야 한다**: 울타리가 몇 번 걸렸는지가 울타리를
    조정할 유일한 데이터이고, 남기지 않으면 그 수를 셀 자리가 없다.

    원장에 적지 못하는 것이 회차를 실패시키지는 않는다(`audited_round`가 경고로 남긴다) — 다만
    기록이 모자란 회차는 `audited_repair`가 성공으로 받아들이지 않는다.
    """
    action = str(result.get("action", ""))
    if outcome.run is not None and action == "integrated":
        # `audited_repair`는 **받아들인 회차**에만 쓴다. 거절된 회차에 쓰면 "기록이 모자라다"와
        # "회차를 받아들일 수 없다"가 한 예외로 섞이고, 그 예외가 판정의 출력을 삼킨다.
        with audited_repair(f"repair_{action}") as detail:
            detail["run"] = outcome.run
            detail["trace_id"] = trace_id
            detail["commit"] = result.get("commit", "")
        return
    with audited_round(f"repair_{action}", kind=AuditKind.REPAIR, actor=ACTOR) as detail:
        detail["trace_id"] = trace_id
        detail["reason"] = result.get("reason", "")
        # 울타리에 걸린 사유와 그 밖의 거절 사유를 **다른 열에** 둔다. 한 열에 섞으면 울타리가
        # 몇 번 걸렸는지를 셀 수 없고, 그 수가 울타리를 조정할 유일한 데이터다.
        detail["crossed_fences"] = list(cast(list[str], result.get("crossed_fences") or []))
        detail["reasons"] = list(cast(list[str], result.get("reasons") or []))
        if outcome.run is not None:
            detail.update(as_audit_detail(outcome.run))


if __name__ == "__main__":
    raise SystemExit(main())
