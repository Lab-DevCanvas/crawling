"""
외부 평가 도구를 끼우는 경계 — 증거를 도구의 입력 모양으로 바꾸는 자리.

역할/범위: 이 모듈은 **모양만** 정한다. 도구의 구현은 두지 않는다. 설계 근거는
docs/evaluation-platform.md 6절.

## 어댑터는 무엇을 위한 것인가

외부 평가 도구는 공통으로 질문·답변 본문·검색된 맥락 구절·(선택) 정답을 요구한다. 어댑터는
`QuestionOutcome`과 정답집을 `AnswerSample`로 바꿔 도구에 넘기고, 돌아온 질문별 점수를 보통의
지표 값으로 돌려주는 얇은 함수다.

## 지표를 쓰는 쪽은 어느 도구가 낸 숫자인지 몰라야 한다

관문·보고서·기준선이 도구를 알면 도구를 바꿀 때 그 전부가 함께 바뀐다. 그래서 도구를 아는 코드는
등록표 밖의 어댑터 하나에만 있고, 등록표 안에서는 다른 지표와 똑같이 보인다.

## 예산이 드는 지표에는 구현을 붙이지 않는다

`needs_budget = true`인 지표는 기본 묶음에 구현이 생기면 안 된다. 붙이면 예산 없는 회차가
공급자를 부른다 — 검사기가 이것을 막는다. 이 모듈의 `ExternalJudge`는 그 자리를 위한 계약일
뿐이고, 만족하는 구현을 이 저장소의 기본 경로에 두지 않는다.

## 정답은 정답집에서만 온다

증거는 회차가 만들고 정답은 사람이 만든다. 회차가 정답을 실어 보내게 두면 회차가 자기를
채점한다.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from src.core.services.evaluation.rag import QuestionOutcome
from src.shared.config.golden_set import GoldenQuestion


@dataclass(frozen=True)
class AnswerSample:
    """외부 도구가 먹는 입력 하나 — 질문 하나의 답변과 그 근거."""

    question: str
    answer: str | None
    contexts: tuple[str, ...]
    #: 사람이 O로 표시한 항목에서 온 것만 들어간다. 정답집에 없으면 None.
    ground_truth: tuple[str, ...] | None


def build_samples(
    outcomes: Sequence[QuestionOutcome],
    golden: Mapping[str, GoldenQuestion],
    *,
    item_texts: Mapping[str, str] | None = None,
) -> list[AnswerSample]:
    """결과와 정답집을 합쳐 표본으로 만든다.

    정답은 `outcome`이 아니라 `golden`에서만 읽는다. 질문 문장이 정답집에 없으면 질문 id를
    대신 쓴다 — 표본을 버리면 그 질문이 조용히 평가에서 빠진다. `item_texts`는 정답 식별자를
    본문으로 바꾸는 표이고, 없으면 식별자를 그대로 둔다.
    """
    texts = item_texts or {}
    samples = []
    for outcome in outcomes:
        gold = golden.get(outcome.question_id)
        truth = (
            tuple(texts.get(item, item) for item in sorted(gold.relevant))
            if gold and gold.relevant
            else None
        )
        samples.append(
            AnswerSample(
                question=gold.text if gold else outcome.question_id,
                answer=outcome.answer_text,
                contexts=outcome.contexts,
                ground_truth=truth,
            )
        )
    return samples


class ExternalJudge(Protocol):
    """외부 평가 도구를 감싸는 계약. 구현은 이 저장소의 기본 경로에 두지 않는다.

    `score`는 표본과 같은 길이·같은 순서로 질문별 점수를 돌려준다. 점수를 매기지 못한 표본은
    None이다 — 0으로 채우면 "나쁘다"로 읽힌다.
    """

    def score(self, samples: Sequence[AnswerSample]) -> Sequence[float | None]: ...
