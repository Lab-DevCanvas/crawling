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
