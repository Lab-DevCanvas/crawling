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
