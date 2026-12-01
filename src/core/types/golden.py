"""
정답집을 **만드는 쪽**의 값 타입 — 질문과 후보.

역할/범위: 값과 그 허용 범위만 담는다. 어디에 담는지는 저장소가, 누가 무엇을 바꿀 수 있는지는
규칙(`src/core/services/evaluation/questions.py`)이, 화면은 표시가 소유한다. 설계는
docs/evaluation-workbench-plan.md 4.2·4.4절.

## 왜 상태 값이 여기 있는가

`draft`·`approved`·`retired`와 `machine`·`human`은 저장소·규칙·화면·회차가 모두 읽는 값이다.
그 글자를 각자 적으면 한쪽만 바뀐다 — 선례는 판정 화면의 `State`이고, 같은 이유로 여기 한 곳에
둔다.

## 왜 질문에 의도를 적는가

판정이 갈릴 때 그 갈림이 **질문의 모호함인지 판단의 차이인지** 가려야 한다. 의도가 없으면 그
구별이 불가능하고, 그러면 갈린 질문을 고칠 수도 버릴 수도 없다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Final, Literal

#: 질문의 상태. 쓴 즉시 기준이 되면 한 사람의 편견이 그대로 정답집이 된다 — 그래서 `draft`가
#: 기본이고, 다른 사람이 보고 나서야 `approved`가 된다.
QuestionStatus = Literal["draft", "approved", "retired"]

#: 후보를 누가 담았는가. 기계만이면 기계가 못 찾는 정답이 영원히 빠지고, 사람만이면 사람이
#: 찾기 쉬운 것만 남는다 — 그래서 둘 다 받고 **출처를 적는다.**
CandidateOrigin = Literal["machine", "human"]

#: 평가가 읽는 상태. 초안은 아직 아무도 보지 않은 것이고, 폐기는 지표에서 빠진다.
GATING_STATUS: Final[QuestionStatus] = "approved"

#: 정답집의 **목표 규모**. 화면의 진행도가 이 수를 기준으로 보인다.
#:
#: 왜 이 수인가는 docs/evaluation-design.md 2.1절이 소유한다 — 질문이 적으면 임계가 아예 안
#: 울리거나 늘 울리고, 늘 울리는 관문은 한 달 안에 꺼진다. 관문이 서기 위한 **최소 표본**은
#: 이것과 다른 수이고 지표 선언이 소유한다(지표마다 다르다).
GOLDEN_SET_TARGET: Final = 100


@dataclass(frozen=True)
class Question:
    """사람이 쓴 평가 질문 하나."""

    question_id: str
    text: str
    #: 이 질문으로 무엇을 드러내려 했는가(머리말 참고).
    intent: str
    author: str
    status: QuestionStatus = "draft"
    #: 관문의 판정에 쓰는 질문인가. 거짓이면 지표판에만 오른다.
    gating: bool = True
    #: 빈 결과가 정답인 질문인가(없는 것을 묻는 질문).
    expects_empty: bool = False
    created_at: datetime | None = None
    updated_at: datetime | None = None
    updated_by: str | None = None
    promoted_by: str | None = None
    promoted_at: datetime | None = None
    #: 왜 버렸는가. 적지 않으면 석 달 뒤에 그 판단을 되짚을 수 없다.
    retired_reason: str | None = None

    # --- 아래는 생성 파이프라인이 채우는 라벨이다. 사람이 표에서 고칠 수 있고, 고친 사실은
    # --- `verified_by`가 남긴다.

    #: 이 질문을 어느 가상 사용자 프로필로 묻는가. 없으면 프로필 없이 묻는다.
    profile_id: str | None = None
    #: 답하려면 있어야 하는 근거 구절.
    required_evidence: tuple[RequiredEvidence, ...] = ()
    #: 최종 답변이 정확하게 답해야 하는 사실.
    required_facts: tuple[RequiredFact, ...] = ()
    #: 원문에 답할 근거가 얼마나 있는가.
    answerability: Answerability = "answerable"
    #: 이 질문이 어디서 왔는가. 기계가 만든 것과 사람이 쓴 것을 가른다 — 가르지 않으면
    #: "사람이 쓴 질문과 기계가 만든 질문의 결과가 다른가"를 나중에 물을 수 없다.
    origin: CandidateOrigin = "human"
    #: **사람이 이 행을 직접 보고 확인했는가.** 이름이 적혀 있으면 확인된 것이다.
    #:
    #: 왜 "적합 여부"가 아니라 "봤는가"인가: 생성 파이프라인의 목적이 전수 확인이 불가능한
    #: 규모를 다루는 것이라, 사람이 할 일은 적합 여부를 처음부터 매기는 것이 아니라 **틀린
    #: 행을 보고 고치는 것**이다. 고치면 그 자체가 판정이고, 고칠 것이 없으면 확인으로 끝난다.
    verified_by: str | None = None
    verified_at: datetime | None = None


#: 이 질문이 정답집 기준으로 **답할 수 있는 질문인가**.
#:
#: 셋으로 가르는 이유: "답할 수 있는데 보류했다"의 분모는 `answerable`이고, "근거 없이
#: 단정했다"의 분모는 `partial`과 `unanswerable`이다. 둘로만 가르면 한쪽 분모가 섞여, 두
#: 지표가 서로를 막는 짝으로 서지 못한다.
#:
#: `expects_empty`와 다르다 — 그쪽은 "맞는 공고가 없다"이고 이쪽은 "원문에 답할 근거가
#: 얼마나 있다"다. 첨부 PDF를 수집하지 않아 자격을 알 수 없는 공고는 맞는 공고가 **있는데**
#: 부분만 답할 수 있는 경우이고, 한 값으로 합치면 그 구별이 사라진다.
Answerability = Literal["answerable", "partial", "unanswerable"]


@dataclass(frozen=True)
class RequiredEvidence:
    """이 질문에 답하려면 있어야 하는 **근거 구절** 하나.

    `item_id`를 함께 담는 이유: 같은 구절이 여러 공고에 거의 같은 글로 나타난다("지원 대상:
    만 19~34세"). 어느 공고의 근거인지 적지 않으면 다른 공고의 같은 문장이 포함으로 세어진다.

    `quote`를 담는 이유: 포함 여부를 **원문 대조로** 판정해야 한다. 식별자만 담으면 그
    판정이 라벨을 만든 모델의 말에만 의존하고, 코드가 확인할 것이 없어진다.
    """

    evidence_id: str
    item_id: str
    quote: str


@dataclass(frozen=True)
class RequiredFact:
    """최종 답변이 **정확하게 답해야** 하는 사실 항목 하나.

    `expected`를 담는 이유: 금액·단위·적용 조건은 문자열 대조로 채점할 수 있는 것이 많고,
    그만큼 모델 심판에 맡기지 않아도 된다. 대조가 불가능한 항목(예외 조건의 해석)만 심판이
    맡는다 — 결정적으로 잴 수 있는 것을 심판에 넘기면 비용이 들면서 재현성이 떨어진다.
    """

    fact_id: str
    description: str
    #: 기대값. 비어 있으면 문자열 대조로 채점하지 않는다는 뜻이다.
    expected: str | None = None


@dataclass(frozen=True)
class Candidate:
    """질문 하나에 붙은 판정 대상 항목."""

    question_id: str
    #: `"{source}:{source_native_id}"` — 판정과 기계 후보가 이미 쓰는 꼴이다. 다른 키를 쓰면
    #: 판정이 후보를 못 찾는다.
    item_id: str
    origin: CandidateOrigin
    added_by: str
    #: 화면에 보일 만큼의 설명. 없으면 사람이 무엇을 매기는지 알 수 없다.
    title: str | None = None
    source: str | None = None
    added_at: datetime | None = None


#: 정답집 파일이 쓰던 표. 파일은 사라지지만 **뜻은 남는다** — 판정을 접은 결과가 세 갈래이기
#: 때문이다: 적합·부적합·정해지지 않음(아직 안 봤거나, 봤는데 갈렸다).
LABEL_RELEVANT: Final = "O"
LABEL_IRRELEVANT: Final = "X"
LABEL_UNJUDGED: Final = "unjudged"
LABELS: Final = frozenset({LABEL_RELEVANT, LABEL_IRRELEVANT, LABEL_UNJUDGED})


@dataclass(frozen=True)
class GoldenQuestion:
    """질문 하나와 그 질문에 대한 사람의 판정 — **평가가 읽는** 모양.

    `Question`과 가르는 이유: 그쪽은 **만드는 쪽**의 값(상태·작성자·의도)이고 이쪽은 **재는
    쪽**의 값(표)이다. 하나로 합치면 회차가 상태 전이를 알게 되고, 화면이 지표의 입력을 알게 된다.
    """

    id: str
    text: str
    #: 맞는 답이 없는 것이 정답인 질문. 빈 결과를 내놓는지 보는 자리다.
    expects_empty: bool
    #: 관문의 판정에 쓰는 질문인가. 거짓이면 **지표판에만** 오른다.
    #:
    #: 왜 가르는가: 집합 전부를 관문에 쓰면 관문을 통과시키는 모든 변경이 채택된다 — 정답을
    #: 코드에 박는 것까지. 지표판 전용 질문을 조합 선택에 쓰지 않으면, 관문용에 맞춰 조정한
    #: 변경이 둘의 간격으로 드러난다.
    gating: bool
    relevant: frozenset[str]
    irrelevant: frozenset[str]
    #: **의견이 갈린 항목.** 아직 아무도 안 본 항목은 여기 들어오지 않는다 — 그것을 알려면 후보
    #: 목록을 읽어야 하는데, 정답집을 만드는 쪽은 후보를 **일부러 읽지 않는다**(기계가 낸 후보가
    #: 정답의 입력이 되면 평가가 자기 출력을 자기 정답으로 채점한다).
    #:
    #: 지표는 이 집합을 직접 읽지 않는다. 상위 k의 미판정 수는 지표가 스스로 센다(상위 k에서
    #: 적합·부적합 집합을 뺀 나머지). 그래서 갈린 항목은 적합에서 빠지면서 미판정으로 세어진다.
    unjudged: frozenset[str]

    # --- 아래는 티켓이 요구한 지표의 **분모**다. 회차가 아니라 정답집이 소유한다 — 회차가
    # --- 자기 분모를 들고 오면 적게 요구하는 회차가 높은 점수를 받는다.

    #: 이 질문에 답하려면 있어야 하는 필수 근거. 포함률 두 지표의 분모다.
    required_evidence: tuple[RequiredEvidence, ...] = ()
    #: 최종 답변이 정확하게 답해야 하는 필수 사실.
    required_facts: tuple[RequiredFact, ...] = ()
    #: 원문에 답할 근거가 얼마나 있는가. 단정률·보류율의 분모를 가른다.
    answerability: Answerability = "answerable"
    #: 이 질문을 어느 가상 사용자 프로필로 물었는가. 같은 질문이 프로필마다 다른 답을 요구하므로
    #: (서울 거주자에게 맞는 공고가 부산 거주자에게는 제외다) 프로필이 질문의 일부다.
    #: 비어 있으면 프로필 없이 물은 질문이다 — 그것도 재야 하는 경우다.
    profile_id: str | None = None
