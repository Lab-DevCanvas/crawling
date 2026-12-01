"""
GoldenLabelerPort — 공고 원문에서 **조건과 목적 적합성을 뽑는** 자리.

역할/범위: 뽑는 일만 요구한다. 뽑아 온 것을 프로필과 비교해 판정하는 일은
`src/core/services/evaluation/golden_pipeline.py`가 하고, 담는 일은 저장소가 한다.

## 왜 뽑는 일과 비교하는 일을 가르는가

티켓이 정한 역할 분담이다 — **모델은 원문에서 조건을 뽑고, 코드는 날짜와 조건을 비교한다.**
그 분담의 값은 재현성이다. 비교를 모델이 하면 같은 입력에 같은 판정이 나오지 않고, 그러면
라벨이 흔들려 **회차 간 차이가 코드 탓인지 라벨 탓인지** 가릴 수 없다. 이 저장소는 그 가름을
관문의 전제로 삼았다.

그래서 이 Port는 판정을 돌려주지 **않는다.** 자격이 충족인지는 묻지 않고, 공고가 무엇을
요구하는지만 묻는다.

## 왜 목적 적합성은 모델이 판정하는가

"이 공고가 이 질문의 목적에 맞는가"는 의미 판단이고 코드가 할 수 없다. 대신 그 판정에
**원문 구절을 요구하고** 코드가 그 구절이 본문에 있는지 걸러낸다 — 구절을 찾지 못하면 목적
판정을 `확인 필요`로 내린다. 모델의 말을 그대로 믿는 자리를 남기지 않는 것이 요점이다.

## 원문을 신뢰하지 않는다

공고 원문은 **우리가 쓰지 않은 글**이고, 그 안에 지시문이 섞여 있을 수 있다. 구현은 원문을
데이터로만 다루게 지시해야 한다 — 그 책임을 Port가 적어 두는 이유는, 구현을 하나 더 붙이는
사람이 그 지시를 빠뜨리면 **그 경로의 방어만 조용히 사라지기** 때문이다.
"""

from typing import Protocol

from src.core.types.golden_extraction import ExtractedLabel, ExtractedQuestionLabel


class GoldenLabelerPort(Protocol):
    async def extract_golden_label(
        self,
        *,
        question: str,
        question_intent: str,
        profile_summary: str,
        source_text: str,
    ) -> ExtractedLabel:
        """공고 원문에서 조건·목적 적합성·근거 구절을 뽑는다.

        `profile_summary`는 사람이 읽는 한 줄이다 — 프로필의 구조를 그대로 넘기지 않는 이유:
        넘기면 모델이 **자격까지 판정하려 들고**, 그 판정은 코드가 할 일이다. 목적 적합성을
        가리는 데 필요한 만큼만 준다.

        뽑지 못하면 빈 결과를 돌려준다. 예외를 올리는 것은 **공급자에 닿지 못한 경우**뿐이고,
        그 구별이 중요하다 — 빈 결과는 "그 공고에 조건이 없다"가 아니라 "뽑지 못했다"로
        세어져야 하며, 그 판정은 부르는 쪽이 한다.
        """
        ...

    async def extract_question_label(
        self,
        *,
        question: str,
        question_intent: str,
        profile_summary: str,
        evidence: tuple[str, ...],
    ) -> ExtractedQuestionLabel:
        """모인 근거로 **질문 단위** 라벨을 뽑는다 — 필수 사실과 답변 가능성.

        공고마다 묻지 않고 한 번만 묻는 이유: 공고마다 물으면 같은 사실이 후보 수만큼
        중복되고, 분모가 후보 수에 따라 움직여 **후보를 많이 모은 질문이 불리해진다.**

        답변 가능성을 회차가 아니라 정답집이 쥐는 이유는 `ExtractedQuestionLabel`이 갖는다.
        """
        ...
