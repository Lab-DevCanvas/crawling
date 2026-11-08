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

import tomllib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

#: 질문 집합 파일의 기본 위치.
DEFAULT_QUESTIONS_PATH: Final = Path("pipelines") / "evaluation_questions.toml"


class EvaluationError(Exception):
    """질문 집합을 읽을 수 없거나 비교할 수 없다."""


@dataclass(frozen=True)
class Question:
    """물을 것 하나."""

    id: str
    text: str


def load_questions(path: Path) -> list[Question]:
    """고정 질문 집합을 읽는다.

    빈 집합을 **거절한다** — 질문이 없으면 비교가 "차이 없음"을 말하고, 그것은 두 변형이 같다는
    뜻으로 읽힌다. 아무것도 묻지 않은 것과 물었더니 같은 것은 다른 사실이다.
    """
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise EvaluationError(f"질문 집합 파일이 없다: {path}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise EvaluationError(f"질문 집합을 읽을 수 없다({path}): {exc}") from exc

    rows = raw.get("questions")
    if not isinstance(rows, list) or not rows:
        raise EvaluationError(f"{path}에 질문이 하나도 없다")

    questions: list[Question] = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise EvaluationError(f"{path}의 질문이 표 형태가 아니다: {row!r}")
        identifier, text = row.get("id"), row.get("text")
        if not isinstance(identifier, str) or not identifier.strip():
            raise EvaluationError(f"{path}의 질문에 `id`가 없다: {row!r}")
        if not isinstance(text, str) or not text.strip():
            raise EvaluationError(f"{path}의 질문 '{identifier}'에 `text`가 없다")
        if identifier in seen:
            # 같은 id가 둘이면 비교표에서 한 쪽이 다른 쪽을 덮는다.
            raise EvaluationError(f"{path}에 같은 질문 id가 둘 있다: {identifier}")
        seen.add(identifier)
        questions.append(Question(id=identifier.strip(), text=text.strip()))
    return questions


#: 검색 한 번. 변형 이름과 질문을 받아 사람이 읽을 결과를 돌려준다.
#:
#: 실패도 **값으로** 돌려준다 — 예외로 두면 변형 하나의 실패가 나머지 질문의 결과까지 가져간다.
SearchRunner = Callable[[str, Question], dict[str, object]]


def compare(
    variants: Sequence[str], questions: Sequence[Question], search: SearchRunner
) -> dict[str, object]:
    """두 변형을 같은 질문으로 돌려 **질문별로 짝지어** 담는다."""
    if len(variants) < 2:
        raise EvaluationError("비교할 변형이 둘 미만이다 — 하나만으로는 비교가 되지 않는다")
    if len(set(variants)) != len(variants):
        # 같은 변형을 두 번 돌리면 "차이 없음"이 나오는데, 그것은 조합이 같다는 뜻이 아니다.
        raise EvaluationError(f"같은 변형이 두 번 적혀 있다: {', '.join(variants)}")

    rows = []
    for question in questions:
        rows.append(
            {
                "question_id": question.id,
                "question": question.text,
                "answers": {name: search(name, question) for name in variants},
            }
        )
    return {"variants": list(variants), "questions": len(questions), "comparisons": rows}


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
