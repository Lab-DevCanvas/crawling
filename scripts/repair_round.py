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
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

# 이 파일을 `python scripts/repair_round.py`로 직접 부르면 sys.path[0]이 `scripts/`가 되어
# `from src...`가 실패한다 — 이 저장소의 다른 스크립트와 같은 관례로 뿌리를 맨 앞에 넣는다.
CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from src.shared.config import get_settings  # noqa: E402
from src.core.services.repair import (  # noqa: E402
    budget,
    classify,
    diagnose,
    fences,
    ledger,
    release,
    testgen,
)

#: 한 파일에서 맥락으로 읽을 글자 수의 상한.
MAX_CONTEXT_CHARS = 8000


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
                call.prompt,
                "--model",
                model,
                "--output-format",
                "json",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=self.timeout,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(
                f"모형 호출이 종료 코드 {completed.returncode}로 끝났다: "
                f"{(completed.stderr or '').strip()[:400]}"
            )
        return _reply_from_cli(completed.stdout, model)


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
        input_tokens=int(usage.get("input_tokens", 0)),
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


def read_context(root: Path, paths: Sequence[str]) -> dict[str, str]:
    """맥락으로 읽는다. 없는 파일은 **조용히 건너뛰지 않고 그 사실을 값으로 남긴다.**

    사라진 파일이 그냥 빠지면 모형은 그 자리가 원래 없다고 보고 짐작으로 고친다.
    """
    gathered: dict[str, str] = {}
    for path in paths:
        target = root / path
        if not target.is_file():
            gathered[path] = "(이 자리에 파일이 없다 — 지워졌거나 경로가 바뀌었다)"
            continue
        gathered[path] = target.read_text(encoding="utf-8", errors="replace")[
            :MAX_CONTEXT_CHARS
        ]
    return gathered


#: 시험을 돌리는 자리. (명령) → (통과했는가, 출력).
Runner = Callable[[Sequence[str]], tuple[bool, str]]


def shell_runner(root: Path, timeout: int = 1800) -> Runner:
    """실제로 명령을 돌리는 `Runner`."""

    def run(command: Sequence[str]) -> tuple[bool, str]:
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
        return completed.returncode == 0, (completed.stdout or "") + (completed.stderr or "")

    return run


def pytest_result(run: Runner, paths: Sequence[str] = ()) -> testgen.Result:
    """pytest 한 번의 결과를 `testgen.Result`로.

    **예외를 초록으로 바꾸지 않는다.** pytest가 수집 단계에서 터지면 종료 코드가 0이 아니고,
    그것은 빨강이다 — "시험이 없어서 통과했다"로 읽으면 시험을 지우는 길이 통과가 된다.
    """
    passed, _ = run(["python", "-X", "utf8", "-m", "pytest", "-q", *paths])
    return testgen.Result.GREEN if passed else testgen.Result.RED


@dataclass(frozen=True)
class Signal:
    """고리를 깨운 것. 분류용 값과 호출 흐름을 함께 들고 있다."""

    code: str = ""
    http_status: int | None = None
    details: dict[str, object] | None = None
    exception: str = ""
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
        for frame in event.get("frames", [])  # type: ignore[union-attr]
    )
    status = event.get("http_status")
    return Signal(
        code=str(event.get("code", "")),
        http_status=int(status) if status is not None else None,
        details=event.get("details"),  # type: ignore[arg-type]
        exception=str(event.get("exception", "")),
        frames=frames,
        trace_id=str(event.get("trace_id", "")),
    )


@dataclass(frozen=True)
class Refusal:
    """고리가 이 신호에 손대지 않는다는 판정과 그 사유. 실패가 아니라 **정상 종료**다."""

    reason: str


def should_attempt(signal: Signal, model_verdict: classify.Verdict) -> Refusal | None:
    """이 신호를 고치러 갈 것인가. 가지 않으면 그 사유.

    둘을 본다: 규칙과 모형이 **둘 다** 코드 대상으로 봤는가(`classify.agreed`), 그리고 고칠
    자리가 호출 흐름에 있는가(`diagnose.fix_target_missing`). 후자가 없으면 분류가 코드
    대상이어도 가지 않는다 — 의존성 안에서 터진 것이고, 감싸서 가리는 변경은 고장과 이어지지
    않는다.
    """
    rule = classify.classify(signal.for_classify())
    agreed, why = classify.agreed(rule, model_verdict)
    if not agreed:
        return Refusal(why)
    missing = diagnose.fix_target_missing(list(signal.frames))
    if missing:
        return Refusal(missing)
    return None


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
        )
        for call, reply in zip(calls, replies)
    )


def records_for_ledger(changes: Sequence[fences.Change]) -> tuple[ledger.ChangeRecord, ...]:
    return tuple(
        ledger.ChangeRecord(
            path=change.path, diff=change.diff, rationale=change.rationale or ""
        )
        for change in changes
    )


def deploy_outcome(
    state: release.ReleaseState,
) -> tuple[str, str]:
    """배포 뒤 다음 걸음과 그 사유. `release.next_step`을 그대로 쓴다 — 두 번째 판정을 여기
    두지 않는다(길이 둘이면 한쪽에 조건을 더하는 날 다른 쪽이 그대로 남는다)."""
    outcome = release.next_step(state)
    return outcome.action, outcome.reason


#: 모형이 수정안을 돌려주는 모양. 한 변경은 **바꾼 뒤의 전체 본문**이다.
#:
#: diff를 모형에게 받지 않고 여기서 계산하는 이유: 울타리가 diff를 보고 판정한다
#: (`fences._test_evidence`는 지운 단정과 더한 단정을 센다). diff를 모형이 적으면 본문과 다른
#: diff를 적는 것이 그 울타리를 넘는 가장 싼 길이 된다. 본문만 받고 diff를 저장소의 현재
#: 내용과 비교해 만들면 그 길이 없다.
PROPOSAL_FORMAT = """\
{"changes": [{"path": "src/...", "content": "<바꾼 뒤의 전체 본문>",
  "rationale": "<이 변경이 고친 오류와 어떻게 이어지는지>", "kind": "code" 또는 "test"}]}"""


@dataclass(frozen=True)
class ProposedChange:
    """모형이 내놓은 한 변경."""

    path: str
    content: str
    rationale: str = ""
    #: `"code"` 또는 `"test"`. 네 번 돌리는 절차가 시험을 먼저 올리므로 가려야 한다.
    kind: str = "code"


def proposal_from_reply(text: str) -> list[ProposedChange]:
    """모형의 답에서 수정안을 꺼낸다. 모양이 아니면 **예외로 멈춘다** — 빈 수정안으로 이어가면
    그 회차가 "바꾼 것이 없다"로 기록되고, 모형이 답을 못 낸 것과 구별되지 않는다."""
    payload = json.loads(_json_block(text))
    changes = payload.get("changes")
    if not isinstance(changes, list) or not changes:
        raise RuntimeError("수정안에 변경이 하나도 없다")
    return [
        ProposedChange(
            path=str(item["path"]).replace("\\", "/"),
            content=str(item["content"]),
            rationale=str(item.get("rationale", "")),
            kind=str(item.get("kind", "code")),
        )
        for item in changes
    ]


def _json_block(text: str) -> str:
    """답에서 JSON 덩어리만. 모형이 앞뒤에 글을 붙이는 것을 실패로 만들지 않는다."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise RuntimeError(f"답에서 JSON을 찾지 못했다: {text[:200]}")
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
    diff = "".join(
        difflib.unified_diff(before, after, fromfile=change.path, tofile=change.path)
    )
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
    test_paths: Sequence[str] = (),
) -> testgen.Observations:
    """시험을 네 번 돌린다 — 표는 `src/core/services/repair/testgen.py` 머리말에 있다.

    순서가 판정이다. **고치기 전에 새 시험이 빨간지를 먼저 본다**: 시험만 올리고 코드는 올리지
    않은 상태에서 돌린다. 코드를 함께 올린 뒤에 "되돌려 보는" 쪽으로 하면 되돌리기가 완전했는지를
    따로 믿어야 하는데, 여기서는 아직 올리지 않았으므로 믿을 것이 없다.
    """
    code = [change for change in proposed if change.kind != "test"]
    tests = [change for change in proposed if change.kind == "test"]

    suite_before = pytest_result(run)
    for change in tests:
        workspace.write(change)
    new_before = pytest_result(run, test_paths or [change.path for change in tests])
    for change in code:
        workspace.write(change)
    new_after = pytest_result(run, test_paths or [change.path for change in tests])
    suite_after = pytest_result(run)
    return testgen.Observations(
        new_tests_before_fix=new_before,
        new_tests_after_fix=new_after,
        suite_before_fix=suite_before,
        suite_after_fix=suite_after,
    )


DIAGNOSE_PROMPT = """\
아래 오류가 **이 저장소의 코드를 고쳐서 나을 종류인지** 판정한다.

판정은 셋 중 하나다.
- code: 저장소 안에 고칠 것이 있다.
- environment: 기계·한도·외부 사이트 쪽이다. 코드를 고쳐서 낫지 않는다.
- refusal: 서버가 약속대로 거절한 것이다. 고칠 것이 아니다.

거절을 code로 보지 말 것. 거절을 "고치면" 그 검사가 약해지고, 오류와 함께 울타리가 사라진다.

신호:
{signal}

맥락으로 읽은 파일:
{context}

JSON만 돌려준다: {{"verdict": "code|environment|refusal", "why": "<한 문단>"}}"""

EDIT_PROMPT = """\
아래 오류를 고친다. 맥락으로 읽은 파일 안에서만 고친다 — 읽지 않은 파일을 바꾸면 거부된다.

지켜야 하는 것:
- 시험을 지우거나 `skip`을 붙이거나 단정을 약하게 바꾸지 않는다.
- 검사기(`scripts/check_*`), CI 설정, 배포, 배포 검증기는 바꿀 수 없다.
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


def _rendered_context(context: dict[str, str]) -> str:
    return NEWLINE.join(
        f"--- {path} ---{NEWLINE}{body}" for path, body in context.items()
    )


NEWLINE = chr(10)


@dataclass
class Round:
    """한 회차가 남긴 것. 거절이면 `refusal`만 채워진다."""

    run: ledger.RepairRun | None = None
    observations: testgen.Observations = field(default_factory=testgen.Observations)
    refusal: Refusal | None = None
    blocked_because: tuple[str, ...] = ()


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
    plan = diagnose.context_plan(list(signal.frames), extra=extra_context)
    context = read_context(workspace.root, plan)
    rendered = _rendered_context(context)
    described = json.dumps(
        {
            "code": signal.code,
            "http_status": signal.http_status,
            "details": signal.details,
            "exception": signal.exception,
        },
        ensure_ascii=False,
    )

    calls = [
        ModelCall(
            "diagnose",
            diagnose.BIG,
            DIAGNOSE_PROMPT.format(signal=described, context=rendered),
        )
    ]
    replies = [model(calls[0])]
    verdict_text = json.loads(_json_block(replies[0].text))
    model_verdict = classify.Verdict(verdict_text["verdict"])

    refusal = should_attempt(signal, model_verdict)
    if refusal is not None:
        return Round(refusal=refusal)

    calls.append(
        ModelCall(
            "edit",
            diagnose.SMALL,
            EDIT_PROMPT.format(
                signal=described,
                diagnosis=verdict_text.get("why", ""),
                context=rendered,
                format=PROPOSAL_FORMAT,
            ),
        )
    )
    replies.append(model(calls[-1]))
    proposed = proposal_from_reply(replies[-1].text)
    changes = as_fence_changes(workspace.root, proposed)

    ok, reasons = diagnose.may_proceed(
        diagnose.Proposal(context_read=tuple(context), changes=tuple(changes))
    )
    if not ok:
        return Round(blocked_because=tuple(reasons))

    observations = observe_four_runs(workspace, proposed, run_tests)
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
        }
    )


def integration_commands(branch: str, message: str) -> tuple[tuple[str, ...], ...]:
    """통합 절차. 순서를 값으로 두는 이유는 `release.rollback_commands`와 같다 — 고리가 죽은
    날에도 사람이 같은 줄을 손으로 돌릴 수 있어야 한다.

    `--squash`로 병합하는 이유: 한 고장에 한 커밋이면 되돌릴 단위와 기록 단위가 같아진다.
    """
    return (
        ("git", "checkout", "-b", branch),
        ("git", "add", "-A"),
        ("git", "commit", "-m", message),
        ("git", "push", "-u", "origin", branch),
        ("gh", "pr", "create", "--fill"),
        ("gh", "pr", "merge", "--squash", "--delete-branch"),
    )


def integrate(run: Runner, branch: str, message: str) -> tuple[bool, str]:
    """통합한다. 한 줄이라도 실패하면 **거기서 멈추고** 그 출력을 돌려준다 — 이어서 돌리면
    절반 통합된 상태가 남고, 그 상태는 되돌릴 자리가 어디인지 말해 주지 않는다."""
    transcript = []
    for command in integration_commands(branch, message):
        ok, output = run(command)
        transcript.append(f"$ {' '.join(command)}{NEWLINE}{output}")
        if not ok:
            return False, NEWLINE.join(transcript)
    return True, NEWLINE.join(transcript)


def verify_deployment(run: Runner) -> tuple[bool, str]:
    """배포 뒤 검증. **고리의 성공 조건이다** — 컨테이너가 떴는지가 아니라 이것이 통과하는 것이다."""
    return run(["python", "-X", "utf8", "scripts/verify_deployment.py"])


def rollback(run: Runner, container: str, image: str) -> tuple[bool, str]:
    """되돌린다. 절차는 `release.rollback_commands`가 소유한다 — 여기서 다시 적으면 두 벌이 되고,
    한쪽만 고쳐지는 날 배포가 아는 되돌리기와 고리가 아는 되돌리기가 어긋난다."""
    transcript = []
    for line in release.rollback_commands(container, image):
        ok, output = run(["bash", "-lc", line])
        transcript.append(f"$ {line}{NEWLINE}{output}")
        if not ok:
            return False, NEWLINE.join(transcript)
    return True, NEWLINE.join(transcript)


def _round_payload(round_outcome: Round) -> dict[str, object]:
    """회차 결과를 오케스트레이터가 읽을 모양으로.

    셋을 **다른 열로** 적는다: 손대지 않기로 한 것, 울타리에 걸린 것, 돌아간 것. 하나로 합치면
    "고리가 일을 안 했다"와 "고리가 막혔다"가 같은 모양으로 남고, 그 둘은 사람이 해야 하는 일이
    다르다.
    """
    if round_outcome.refusal is not None:
        return {"action": "refused", "reason": round_outcome.refusal.reason}
    if round_outcome.blocked_because:
        return {"action": "blocked", "reasons": list(round_outcome.blocked_because)}
    run = round_outcome.run
    assert run is not None
    ok, reasons = release.may_merge(run, round_outcome.observations)
    return {
        "action": "ready" if ok else "not_merged",
        "reasons": reasons,
        "detail": ledger.as_audit_detail(run),
        "trace_id": run.trace_id,
        "plan_violations": diagnose.model_plan_violations(
            [(step.name, step.model) for step in run.steps]
        ),
    }


def _settle_payload(state: dict[str, object]) -> dict[str, object]:
    """배포·검증 결과를 받아 다음 걸음과 되돌리기 절차를 적는다.

    되돌리기 절차를 **값으로 함께 내보내는** 이유: 오케스트레이터는 `src.*`를 불러올 수 없으므로
    그 순서를 스스로 알 수 없다. 저쪽에 글자로 적으면 배포가 아는 되돌리기와 고리가 아는
    되돌리기가 둘이 되고, 한쪽만 고쳐지는 날 어느 쪽이 돌고 있는지 아무도 모른다.
    """
    verified = state.get("verified")
    outcome = release.next_step(
        release.ReleaseState(
            revision=str(state.get("revision", "")),
            healthy=bool(state.get("healthy")),
            verified=None if verified is None else bool(verified),
            rollback_available=bool(state.get("rollback_available", True)),
            rollback_verified=(
                None
                if state.get("rollback_verified") is None
                else bool(state.get("rollback_verified"))
            ),
            attempts=int(state.get("attempts", 0) or 0),
            last_accepted=state.get("last_accepted") or None,  # type: ignore[arg-type]
        )
    )
    return {
        "action": outcome.action,
        "reason": outcome.reason,
        "rollback_commands": list(
            release.rollback_commands(
                str(state.get("container", "")), str(state.get("image", ""))
            )
        ),
    }


def main(argv: Sequence[str] | None = None) -> int:
    """`round`는 한 바퀴를 돌고, `settle`은 배포 결과로 다음 걸음을 정한다.

    둘을 한 진입점에 두는 이유: 판정부를 불러오는 자리가 하나여야 한다. 둘로 두면 한쪽이 판정부의
    새 조건을 받지 못한 채로 남는다.
    """
    import argparse

    parser = argparse.ArgumentParser(description="자동 수정 고리 한 회차")
    parser.add_argument("stage", choices=["round", "settle"])
    parser.add_argument(
        "--input", required=True, help="이벤트(round) 또는 배포 상태(settle)가 담긴 JSON 파일"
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
    if args.stage == "settle":
        print(json.dumps(_settle_payload(payload), ensure_ascii=False))
        return 0

    problem = credential_problem_now() if not args.scripted else None
    if problem:
        print(json.dumps({"action": "cannot_start", "reason": problem}, ensure_ascii=False))
        return 1

    root = Path(args.workspace).resolve()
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
    outcome = one_round(
        signal_from_event(payload),
        model=model,
        workspace=Workspace(root=root),
        run_tests=shell_runner(root),
    )
    print(json.dumps(_round_payload(outcome), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
