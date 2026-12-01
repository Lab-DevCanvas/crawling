"""
모델이 공고 원문에서 **뽑아 온 것**의 모양.

역할/범위: 추출 결과만 담는다. 그것을 프로필과 비교해 판정하는 일은
`src/core/services/evaluation/golden_pipeline.py`가, 담는 모양은
`src/core/types/evaluation_label.py`가 소유한다.

## 역할 분담이 이 파일의 이유다

티켓이 정한 것은 **모델은 원문에서 조건을 뽑고, 코드는 날짜와 조건을 비교한다**는 것이다.
그 분담이 성립하려면 뽑아 온 것이 **비교 가능한 모양**이어야 한다 — 모델이 "만 19~34세
청년"이라는 글만 돌려주면 코드가 비교할 수 있는 것이 없고, 그러면 판정도 모델이 하게 된다.
그래서 조건마다 **코드가 읽을 수 있는 칸**(나이 범위, 지역 코드, 소득 상한)을 함께 받는다.

## 구절을 반드시 받는다

조건 하나하나에 원문 구절을 붙인다. 구절이 없으면 **그 조건이 원문에 실제로 있는지 확인할
방법이 없고**, 확인할 수 없는 조건으로 내린 판정은 모델의 말을 그대로 믿은 것이다. 코드가
그 구절이 본문에 있는지 먼저 걸러내므로, 없는 조건을 지어낸 추출은 판정에 닿지 못한다.

## 모르는 것을 모른다고 적을 자리를 둔다

"상세 자격은 첨부 PDF 참조"처럼 **원문에 조건이 없는** 경우가 흔하다. 그것을 조건 없음으로
처리하면 자격이 충족으로 판정되고, 사용자는 신청할 수 없는 공고를 신청 가능으로 본다.
그래서 `source_incomplete`를 따로 받는다 — 프로필 정보 부족과 가르는 자리는
`ItemLabelRecord`가 갖는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

#: 코드가 비교할 수 있는 조건의 종류. `other`는 비교하지 않고 `확인 필요`로 남긴다 —
#: 비교할 수 없는 것을 비교한 척하면 그 조건의 판정이 늘 충족이 된다.
ConditionKind = Literal["age", "region", "education", "employment", "income", "other"]


@dataclass(frozen=True)
class ExtractedCondition:
    """공고가 요구하는 조건 하나.

    `required`가 거짓이면 **우대 조건**이다. 우대를 필수로 세면 자격이 과도하게 불충족으로
    판정되고, 그러면 맞는 공고가 제외된다 — 티켓이 필수와 우대를 구별하라고 적은 이유다.
    """

    kind: ConditionKind
    #: 원문 그대로의 조건 서술. 사람이 표에서 읽는다.
    text: str
    #: 그 조건이 적힌 원문 구절. 코드가 본문에 있는지 걸러낸다.
    quote: str
    required: bool = True
    #: 나이 조건의 경계. 포함이다(`min_age=19`는 만 19세를 포함).
    min_age: int | None = None
    max_age: int | None = None
    #: 거주·활동 지역. 행정구역 코드이거나 이름이고, 비교는 둘 다 받아들인다.
    regions: tuple[str, ...] = field(default_factory=tuple)
    #: 기준 중위소득 비율의 상한. `60`이면 "중위 60% 이하".
    max_income_ratio: int | None = None
    #: 학력·고용 조건이 요구하는 낱말. 하나라도 맞으면 충족이다(한 조건 안의 대안은 OR).
    education_words: tuple[str, ...] = field(default_factory=tuple)
    employment_words: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class ExtractedLabel:
    """질문 하나 × 공고 하나에 대한 추출 결과."""

    #: 이 공고가 질문의 **목적**에 맞는가. 주거 지원을 찾는 질문에 취업 교육 공고가 오면 불일치다.
    purpose_match: Literal["match", "mismatch", "unknown"] = "unknown"
    #: 왜 그 목적 판정인가. 사람이 표에서 읽는다.
    purpose_reason: str = ""
    #: 그 판정을 뒷받침하는 원문 구절.
    purpose_quote: str = ""
    conditions: tuple[ExtractedCondition, ...] = field(default_factory=tuple)
    #: 원문에서 확인할 수 없었던 조건의 이름(예: "소득 기준 — 첨부파일 참조").
    source_incomplete: tuple[str, ...] = field(default_factory=tuple)
    #: 답하려면 있어야 하는 근거 구절. 질문 단위의 필수 근거를 모으는 재료다.
    evidence_quotes: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class ExtractedFact:
    """최종 답변이 정확하게 답해야 하는 **사실 항목** 하나.

    `expected`가 비어 있으면 채점되지 않는다 — 그래서 모델에게 "대조할 수 있는 값이 없으면
    그 항목을 만들지 말 것"을 지시한다. 만들게 두면 분모만 늘고 분자에는 영원히 들어가지
    못해, 정답률이 라벨의 빈칸을 따라 떨어진다.
    """

    fact_id: str
    description: str
    expected: str | None = None


@dataclass(frozen=True)
class ExtractedQuestionLabel:
    """질문 하나에 대한 **질문 단위** 추출 결과.

    공고 단위 추출(`ExtractedLabel`)과 가르는 이유: 이쪽의 입력은 공고 하나가 아니라 그
    질문에 모인 근거 전체다. 공고마다 묻게 두면 같은 사실이 공고 수만큼 중복되고, 분모가
    후보 수에 따라 움직인다 — 후보를 많이 모은 질문이 정답률에서 불리해진다.

    ## 답변 가능성을 여기서 받는 이유

    "답할 수 있는데 보류했다"의 분모는 답변 가능 질문이고, "근거 없이 단정했다"의 분모는
    그 나머지다. 둘은 서로를 막는 짝이라, 분모를 가르는 값이 **회차가 아니라 정답집**에
    있어야 한다. 회차가 정하면 보류가 많은 회차가 "원래 답할 수 없는 질문이었다"고 말할 수
    있게 된다.
    """

    facts: tuple[ExtractedFact, ...] = field(default_factory=tuple)
    #: 모인 근거로 이 질문에 얼마나 답할 수 있는가.
    answerability: Literal["answerable", "partial", "unanswerable"] = "answerable"
    #: 왜 그 분류인가. 사람이 표에서 읽는다.
    answerability_reason: str = ""
