"""
변형 둘을 같은 질문으로 돌려 나란히 놓는다 — **판정은 사람이 한다.**

## 무엇을 하고 무엇을 하지 않는가

하는 것: 고정 질문 집합을 읽고, 변형마다 한 번씩 검색을 돌리고, 결과를 질문별로 나란히 담는다.

하지 않는 것: **어느 쪽이 좋은지 말하지 않는다.** 검색 품질은 "정답과 같은가"로 재지 않는다 —
사람이 쓸 만한가의 문제이고, 그 판단은 사람이 한다. 점수를 매기면 그 점수에 맞추는 평가가
되고, 맞춰서 올라간 점수는 아무것도 뜻하지 않는다.

## 왜 비교표의 모양을 여기서 정하는가

두 변형의 답이 **질문별로 짝지어** 있어야 사람이 읽을 수 있다. 변형별로 따로 쌓으면 읽는 사람이
머릿속에서 짝을 맞춰야 하고, 질문이 다섯이면 그게 안 된다.

## 호출은 비용이다

이 모듈은 검색을 직접 하지 않는다 — **부르는 쪽이 검색 함수를 넘긴다.** 그래야 테스트가 공급자를
부르지 않고 모양을 확인할 수 있고, 실제 호출은 사람이 결정한 자리에서만 일어난다.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from scripts.orchestration.containers import ContainerSpec, no_machine_hint, run_entrypoint
from src.core.services.evaluation.ranking import ndcg

#: 순위를 볼 깊이. 검색 한 번이 보여 주는 가장 많은 공고 수다.
RANKING_DEPTH: Final = 10


class EvaluationError(Exception):
    """질문 집합을 읽을 수 없거나 비교할 수 없다."""


@dataclass(frozen=True)
class Question:
    """물을 것 하나와, 있으면 기대하는 답."""

    id: str
    text: str
    #: 이 질문에 **나와야 하는** 공고 식별자. `None`은 "아직 모른다"이고 빈 튜플은 "하나도
    #: 나오지 않아야 한다"다 — 그 둘을 합치면 빈 결과가 정답인 질문을 잴 수 없다.
    expected_ids: tuple[str, ...] | None = None
    #: 공고별 등급(0~3). 있으면 순위까지 잰다.
    grades: Mapping[str, int] | None = None


#: 검색 한 번. 변형 이름과 질문을 받아 사람이 읽을 결과를 돌려준다.
#:
#: 실패도 **값으로** 돌려준다 — 예외로 두면 변형 하나의 실패가 나머지 질문의 결과까지 가져간다.
SearchRunner = Callable[[str, Question], dict[str, object]]


def run_variants(
    variants: Sequence[str], questions: Sequence[Question], search: SearchRunner
) -> dict[str, object]:
    """조합 **하나 이상**을 같은 질문으로 돌려 질문별로 짝지어 담는다.

    하나와 여럿을 같은 함수로 두는 이유: 아래쪽(파일·요약·화면)이 받는 모양이 같아야 한다.
    갈라 두면 "한 조합을 돌렸을 때만 화면이 비는" 부류의 실패가 생기고, 그것은 조합을 바꿔
    돌려 보려는 바로 그 순간에 드러난다.

    같은 이름을 두 번 적는 것은 거절한다 — 그러면 "차이 없음"이 나오는데, 그것은 조합이 같다는
    뜻이 아니라 같은 것을 두 번 돌렸다는 뜻이다.
    """
    if not variants:
        raise EvaluationError("돌릴 조합이 없다")
    if len(set(variants)) != len(variants):
        raise EvaluationError(f"같은 변형이 두 번 적혀 있다: {', '.join(variants)}")

    answered = [
        _Answered(question, {name: search(name, question) for name in variants})
        for question in questions
    ]
    record: dict[str, object] = {
        "variants": list(variants),
        "questions": len(questions),
        "comparisons": [row.as_record() for row in answered],
    }
    scores = score_rows(variants, answered)
    if scores:
        record["scores"] = scores
    return record


@dataclass(frozen=True)
class _Answered:
    """질문 하나와 조합별 답 — **타입이 있는 중간 모양.**

    바로 사전으로 만들지 않는 이유: 지표를 재는 쪽이 사전을 다시 뜯으면 칸 이름이 두 곳에
    생기고, 한쪽을 고칠 때 다른 쪽이 조용히 어긋난다.
    """

    question: Question
    answers: dict[str, dict[str, object]]

    def as_record(self) -> dict[str, object]:
        record: dict[str, object] = {
            "question_id": self.question.id,
            "question": self.question.text,
            "answers": self.answers,
        }
        if self.question.expected_ids is not None:
            record["expected"] = list(self.question.expected_ids)
        return record

    def selected(self, variant: str) -> list[str]:
        """그 조합이 고른 공고 식별자(순위순). 실패한 답은 아무것도 고르지 않은 것으로 센다."""
        answer = self.answers.get(variant, {})
        chosen = answer.get("selected", [])
        return chosen if isinstance(chosen, list) else []


def compare(
    variants: Sequence[str], questions: Sequence[Question], search: SearchRunner
) -> dict[str, object]:
    """둘 이상을 견준다 — 하나만 돌릴 때는 `run_variants`를 쓴다."""
    if len(variants) < 2:
        raise EvaluationError("비교할 변형이 둘 미만이다 — 하나만으로는 비교가 되지 않는다")
    return run_variants(variants, questions, search)


def score_rows(
    variants: Sequence[str], rows: Sequence[_Answered]
) -> dict[str, dict[str, int | float | None]]:
    """기대 답이 적힌 질문만으로 조합별 지표를 센다. 하나도 없으면 빈 표.

    **라벨이 없는 질문을 0점으로 세지 않는다.** 그렇게 하면 "아직 라벨을 안 붙였다"가 "그 조합이
    틀렸다"로 보이고, 라벨을 붙이는 동안 모든 조합이 나빠 보인다.

    재는 것은 셋이다 — 기대한 것 중 몇 개가 나왔는가, 기대가 빈 질문에서 정말 비었는가, 등급이 적힌
    질문에서 좋은 것이 위에 있는가(`ndcg`). 그 이상은 사람이 표를 보고 판단한다.
    """
    labelled = [row for row in rows if row.question.expected_ids is not None]
    if not labelled:
        return {}
    scores: dict[str, dict[str, int | float | None]] = {}
    for name in variants:
        found = expected_total = empty_expected = empty_correct = 0
        for row in labelled:
            expected = set(row.question.expected_ids or ())
            selected = set(row.selected(name))
            if expected:
                expected_total += len(expected)
                found += len(expected & selected)
            else:
                empty_expected += 1
                empty_correct += int(not selected)
        scores[name] = {
            "labelled_questions": len(labelled),
            "expected_total": expected_total,
            "found": found,
            "empty_expected": empty_expected,
            "correctly_empty": empty_correct,
            "ndcg": _ranking_score(name, labelled),
        }
    return scores


def _ranking_score(variant: str, rows: Sequence[_Answered]) -> float | None:
    """등급이 적힌 질문의 순위 점수 평균. 등급이 없으면 `None`이고 0점이 아니다."""
    values = [
        value
        for row in rows
        if row.question.grades
        and (value := ndcg(row.selected(variant), row.question.grades, depth=RANKING_DEPTH))
        is not None
    ]
    return round(sum(values) / len(values), 4) if values else None


def evaluation_failure_reason(record: dict[str, object]) -> str:
    """비교가 돌지 못한 이유. 없으면 빈 문자열.

    **어느 쪽이 좋은지는 말하지 않는다** — 돌았는지만 본다. 품질 판정은 사람이 한다.
    """
    exit_code = record.get("exit_code")
    if exit_code:
        return f"변형 비교가 종료 코드 {exit_code}로 끝났다"
    return ""


def comparison_problem(comparison: dict[str, object]) -> str:
    """비교 결과를 믿을 수 없는 이유. 없으면 빈 문자열.

    **모든 질문에서 두 변형의 답이 똑같으면 의심한다.** 조합이 실제로 갈리지 않았을 때 그 모양이
    나오고, 그것이 이 작업에서 가장 알아채기 어려운 실패다 — 비교표는 정상으로 보이면서 "차이
    없음"이라는 틀린 결론을 자신 있게 내놓는다.

    차이가 없는 것이 사실일 수도 있다. 그래서 실패로 단정하지 않고 **의심할 이유로** 돌려준다.
    """
    rows = comparison.get("comparisons")
    if not isinstance(rows, list) or not rows:
        return "비교한 질문이 없다"
    identical = 0
    for row in rows:
        answers = row.get("answers") if isinstance(row, dict) else None
        if not isinstance(answers, dict) or len(answers) < 2:
            return "질문 하나의 답이 변형별로 짝지어지지 않았다"
        values = list(answers.values())
        if all(value == values[0] for value in values[1:]):
            identical += 1
    if identical == len(rows):
        return (
            f"모든 질문({len(rows)}개)에서 두 변형의 답이 같다 — 조합이 실제로 갈렸는지 확인할 것"
        )
    return ""


# ---------------------------------------------------------------------------
# 파이프라인 평가 DAG — 파이프라인마다 진입점을 한 번씩 돈다
# ---------------------------------------------------------------------------

#: 파이프라인 평가 진입점. 인자 이름은 그 파일의 `add_argument`가 소유하고, 테스트가 대조한다.
PIPELINE_ENTRYPOINT: Final = ("python", "scripts/evaluate_pipelines.py")

#: 선언된 파이프라인 이름을 한 줄에 하나씩 내보내는 명령.
#:
#: 목록을 오케스트레이터가 직접 읽지 않고 컨테이너에 묻는 이유: 단일 출처는 이미지 안의 선언
#: 파일을 읽는 코드이고, 오케스트레이터 환경에는 그 코드를 불러올 의존성이 없다. 양쪽에서 각자
#: 읽으면 목록이 갈라진다.
PIPELINE_LIST_COMMAND: Final = (
    "python",
    "-c",
    "from src.shared.config.evaluation_metrics import get_declaration;"
    "print(*get_declaration().pipeline_order, sep=chr(10))",
)

#: 실행 인자의 기본값. **비어 있으면 선언된 파이프라인 전부**다.
#:
#: 기본이 "전부"인 이유: 버튼 한 번이 일부만 돌리면 나머지가 평가되지 않은 채 "돌렸다"로
#: 읽힌다. 일부만 돌리는 것은 사람이 골랐을 때만 일어나야 한다.
DEFAULT_PIPELINES: Final[list[str]] = []

#: 예산 경로 기본값은 **꺼짐**이다. 공급자 호출은 비용이고, 버튼 한 번이 그것을 파이프라인
#: 수만큼 쓰면 안 된다. 켜는 것은 사람이 그 회차에서 결정한다.
DEFAULT_BUDGET: Final = False

#: 평가 진입점의 종료 코드. 1은 관문 실패(숫자가 나빠졌다), 2는 증거를 읽지 못해 판정 자체를
#: 못 한 것이다 — 손 쓸 곳이 달라 따로 말한다.
GATE_FAILED_EXIT_CODE: Final = 1
EVIDENCE_UNREADABLE_EXIT_CODE: Final = 2


def declared_pipelines(stdout: str) -> list[str]:
    """선언된 파이프라인 이름. 비면 실패로 본다.

    빈 목록을 성공으로 넘기면 아무것도 평가하지 않은 회차가 초록이 된다.
    """
    names = [line.strip() for line in stdout.splitlines() if line.strip()]
    if not names:
        raise EvaluationError("선언된 파이프라인이 없다 — 이미지나 선언 파일을 확인할 것")
    return names


def select_pipelines(declared: Sequence[str], requested: Sequence[str]) -> list[str]:
    """돌릴 파이프라인. 요청이 비면 선언된 전부를 **선언 순서대로** 돌린다.

    선언에 없는 이름은 거절한다. 오타를 조용히 건너뛰면 사람은 골라서 돌렸다고 믿는데 그
    파이프라인은 평가되지 않았다.
    """
    unknown = [name for name in requested if name not in declared]
    if unknown:
        raise EvaluationError(f"선언되지 않은 파이프라인: {', '.join(unknown)}")
    return [name for name in declared if name in requested] if requested else list(declared)


def pipeline_command(pipeline: str, observations_dir: str, *, budget: bool) -> tuple[str, ...]:
    """파이프라인 하나를 평가하는 명령."""
    command: tuple[str, ...] = (*PIPELINE_ENTRYPOINT, "--pipeline", pipeline)
    command += ("--observations", f"{observations_dir.rstrip('/')}/{pipeline}.json")
    return (*command, "--budget") if budget else command


def pipeline_record(pipeline: str, exit_code: int, stdout: str, kept: int) -> dict[str, object]:
    """한 파이프라인의 결과를 **값으로** 만든다 — 실패해도 다음 파이프라인을 막지 않게."""
    return {"pipeline": pipeline, "exit_code": exit_code, "output": stdout[-kept:]}


def pipelines_failure_reason(records: Sequence[dict[str, object]], expected: Sequence[str]) -> str:
    """돌지 못했거나 실패한 파이프라인을 **이름으로** 말한다. 없으면 빈 문자열.

    기대 목록과 결과를 견주는 이유: 매핑된 작업이 결과를 남기지 못하고 죽으면 그 파이프라인은
    결과 목록에서 **사라지고**, 남은 것만 보면 전부 성공으로 읽힌다.
    """
    # 실패한 매핑 작업의 자리는 값이 아닌 것으로 올 수 있다 — 그 자리는 "결과 없음"이 된다.
    by_name = {
        str(record.get("pipeline")): record.get("exit_code")
        for record in records
        if isinstance(record, dict)
    }
    problems = []
    for name in expected:
        code = by_name.get(name)
        if code is None:
            problems.append(f"{name}: 결과를 남기지 못했다")
        elif code == GATE_FAILED_EXIT_CODE:
            problems.append(f"{name}: 관문 실패")
        elif code == EVIDENCE_UNREADABLE_EXIT_CODE:
            problems.append(f"{name}: 증거 파일을 읽지 못했다")
        elif code != 0:
            problems.append(f"{name}: 종료 코드 {code}")
    return "; ".join(problems)


#: 조합 시험 진입점. DAG는 이 이름을 모른다 — 배선이 여기서 조립한다.
VARIANT_ENTRYPOINT: Final = ("python", "scripts/evaluate_variants.py")


def build_variant_command(
    variants: Sequence[str],
    *,
    dataset: str = "",
    limit: int = 0,
    summary: bool = True,
) -> tuple[str, ...]:
    """회차가 고른 것을 컨테이너 명령으로 조립한다.

    **여기 있는 이유**: 값만 갖는 설정 모듈(`dags/_config.py`)에 분기를 쌓으면 그 모듈이
    판단하는 모듈이 된다 — 이 저장소는 그것을 검사로 막는다(`tests/unit/test_dag_thinness.py`).
    조립은 판단이다: 무엇을 붙이고 무엇을 생략하는가.

    한도 0을 **생략으로** 읽는 이유: "질문 0개"로 읽으면 회차가 아무것도 묻지 않고 성공한다.
    """
    command = [*VARIANT_ENTRYPOINT, "--variants", *variants]
    if dataset:
        command += ["--dataset", dataset]
    if limit > 0:
        command += ["--limit", str(limit)]
    if summary:
        command.append("--summary")
    return tuple(command)


# --- 골든셋 생성과 RAG 증거 수집 -------------------------------------------------
#
# 이 둘과 파이프라인 평가가 **파이프라인 3단**이다. 셋을 한 진입점에 합치지 않는 이유는
# 평가 진입점의 머리말이 이미 적어 둔 것과 같다: 증거를 **모으는 일**과 **재는 일**을 가르면
# 같은 증거에서 같은 판정이 다시 나온다. 생성까지 합치면 "골든셋이 바뀌어서 숫자가 움직인 것"과
# "검색이 바뀌어서 움직인 것"을 가릴 수 없다.

#: 골든셋 생성 진입점. 인자 이름은 그 파일의 `add_argument`가 소유한다.
GOLDEN_ENTRYPOINT: Final = ("python", "scripts/build_golden_set.py")

#: RAG 증거 수집 진입점.
RAG_EVIDENCE_ENTRYPOINT: Final = ("python", "scripts/gather_rag_evidence.py")

#: 증거 수집이 **일부 질문을 빼고** 끝났을 때의 종료 코드. 회차를 실패로 보되 그 사유가
#: "아무것도 못 했다"와 다르다는 것을 배선이 말할 수 있어야 한다.
EVIDENCE_PARTIAL_EXIT_CODE: Final = 1


def build_golden_command(
    *,
    limit: int = 0,
    candidates: int = 0,
    questions_only: bool = False,
    dry_run: bool = False,
) -> tuple[str, ...]:
    """골든셋 생성 명령을 조립한다.

    한도 0을 **생략으로** 읽는 이유는 `build_variant_command`와 같다 — "질문 0개"로 읽으면
    회차가 아무것도 만들지 않고 성공한다.

    `questions_only`와 `dry_run`을 함께 넘기면 `dry_run`이 이긴다. 둘 다 담으면 진입점이
    어느 쪽을 따를지 그 파일의 순서에 달리게 되고, 배선을 읽는 사람이 그것을 알 수 없다.
    """
    command = [*GOLDEN_ENTRYPOINT]
    if dry_run:
        return (*command, "--dry-run")
    if limit > 0:
        command += ["--limit", str(limit)]
    if candidates > 0:
        command += ["--candidates", str(candidates)]
    if questions_only:
        command.append("--questions-only")
    return tuple(command)


def build_rag_evidence_command(
    *,
    variant: str = "",
    limit: int = 0,
    gating_only: bool = False,
) -> tuple[str, ...]:
    """RAG 증거 수집 명령을 조립한다.

    조합 이름이 비어도 **넘기지 않는다** — 빈 값을 넘기면 그 기계의 설정이 가려지고, 가려진
    자리에서 배치가 읽는 것은 그 기계의 값이 아니라 코드 기본값이다. 생략하면 진입점이 그
    기계의 설정을, 그것도 비어 있으면 선언의 기본 조합을 쓴다.
    """
    command = [*RAG_EVIDENCE_ENTRYPOINT]
    if variant.strip():
        command += ["--variant", variant.strip()]
    if limit > 0:
        command += ["--limit", str(limit)]
    if gating_only:
        command.append("--gating-only")
    return tuple(command)


def stage_failure_reason(stage: str, record: dict[str, object]) -> str:
    """한 단계가 실패했는지 판정한다. 통과면 빈 문자열이다.

    종료 코드를 뜻으로 바꿔 돌려주는 이유: 알림을 받는 사람이 **무엇을 해야 하는지**가
    코드마다 다르다. 2는 증거를 읽지 못한 것이라 앞 단계를 봐야 하고, 1은 그 단계가 일부만
    했다는 뜻이라 사유 목록을 봐야 한다.
    """
    exit_code = int(str(record.get("exit_code", 0) or 0))
    if exit_code == 0:
        return ""
    output = str(record.get("output", "")).strip()
    hint = no_machine_hint(output)
    if hint:
        return f"{stage}: {hint}"
    if exit_code == EVIDENCE_UNREADABLE_EXIT_CODE:
        return f"{stage}: 증거를 읽지 못했다(종료 {exit_code}) — 앞 단계를 먼저 본다\n{output}"
    return f"{stage}: 종료 {exit_code}\n{output}"


# --- 묶음 회차: 세 단계를 이어서 돌릴 때의 판단 ----------------------------------
#
# 이 판단이 DAG가 아니라 여기 있는 이유는 `build_variant_command`의 머리말과 같다 — 배선에
# 분기를 쌓으면 그 파일이 판단하는 파일이 되고, 이 저장소는 그것을 검사로 막는다
# (`tests/unit/test_dag_thinness.py`).

#: 묶음이 돌릴 수 있는 단계 이름. 화면에서 고르는 값이다.
GOLDEN_STAGE: Final = "golden"
EVIDENCE_STAGE: Final = "evidence"
JUDGE_STAGE: Final = "judge"
SUITE_STAGES: Final = (GOLDEN_STAGE, EVIDENCE_STAGE, JUDGE_STAGE)

#: 건너뛴 단계의 기록. 종료 코드 0이라 판정이 통과로 보되, `skipped`가 그 사실을 남긴다 —
#: 남기지 않으면 "돌아서 성공한 것"과 "돌지 않은 것"이 같은 모양이 된다.
SKIPPED_RECORD: Final[dict[str, object]] = {
    "exit_code": 0,
    "output": "건너뛰었다 — 회차가 이 단계를 고르지 않았다",
    "skipped": True,
}


def selected_stages(requested: Sequence[object]) -> tuple[str, ...]:
    """이번 회차가 돌릴 단계. 비어 있으면 전부다.

    모르는 이름은 **거절한다.** 조용히 건너뛰면 사람은 돌렸다고 믿는데 그 단계는 돌지 않고,
    그 회차의 숫자는 옛 증거에서 나온다 — 정상으로 보이면서 지금을 보지 않은 회차다.
    """
    names = [str(name).strip() for name in requested]
    names = [name for name in names if name]
    unknown = sorted(set(names) - set(SUITE_STAGES))
    if unknown:
        raise ValueError(
            f"모르는 단계 이름: {', '.join(unknown)} — 쓸 수 있는 단계: {', '.join(SUITE_STAGES)}"
        )
    return (
        tuple(SUITE_STAGES)
        if not names
        else tuple(stage for stage in SUITE_STAGES if stage in names)
    )


def suite_failure_reason(records: Sequence[dict[str, object]]) -> str:
    """묶음 회차에서 실패한 단계를 **이름으로** 모은다. 전부 통과면 빈 문자열이다."""
    names = ("골든셋 생성", "RAG 증거 수집", "지표 측정")
    reasons = [
        reason
        for name, record in zip(names, records, strict=False)
        if (reason := stage_failure_reason(name, record))
    ]
    return "\n\n".join(reasons)


def run_suite_stage(
    spec: ContainerSpec,
    command: Sequence[str],
    *,
    stage: str,
    requested: Sequence[object],
    kept: int,
) -> dict[str, object]:
    """묶음 회차의 한 단계를 돌리거나 건너뛴다.

    **분기가 배선에 있지 않게** 하려고 이 자리를 둔다. 배선에 분기를 쌓으면 그 파일이 판단하는
    파일이 되고, 이 저장소는 그것을 검사로 막는다(`tests/unit/test_dag_thinness.py`) — 그 검사가
    있는 이유는 오케스트레이터 환경에서는 그 판단을 시험할 수 없다는 것이다.

    건너뛴 단계도 **기록을 돌려준다.** 돌려주지 않으면 요약이 단계 수를 세지 못하고, 어느
    단계가 돌지 않았는지 말할 수 없다.
    """
    if stage not in selected_stages(requested):
        return dict(SKIPPED_RECORD)
    result = run_entrypoint(spec, tuple(command))
    return {"exit_code": result.exit_code, "output": result.stdout[-kept:]}
