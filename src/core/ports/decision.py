"""
DecisionPort — 글을 쓰지 않고 **정해진 선택지와 확률만** 답하는 모델의 계약.

왜 생성 모델과 따로인가: 이 모델은 문장을 지어내지 않는다. 묻는 쪽이 선택지를 주고, 답은 그
선택지 중 하나와 확률이다. 그래서 "모델이 답을 만들어 오고 서버가 검증한다"는 기존 계약으로는
쓸 수 없고, 반대로 그 제약이 이점이다 — 서버가 검증할 수 있는 모양으로만 답이 온다.

## 질문을 묶어 보내는 것이 1급이다

이 모델의 이점은 **이름 붙인 질문 여러 개를 한 번에** 묻는 것이다. 후보 열 건의 관련성을
한 번의 호출로 판정할 수 있고, 거기서 비용과 지연의 이득이 나온다. 한 건씩 묻는 계약을
만들면 그 이득이 사라지므로, 이 Port의 유일한 연산이 **묶음**이다.

## 확률은 기록만 한다

독립 평가에서 **틀린 답에도 확신이 높게 나온다**는 보고가 있다. 그래서 확률을 임계값으로 써서
"자동 통과/사람 확인"을 가르지 않는다. 담아 두는 이유는 나중에 우리 자료로 그 분포를 재기
위해서다 — 재 보기 전에 그 값을 믿고 분기하면, 틀린 답을 확신과 함께 통과시킨다.
"""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Choice:
    """선택지 중 하나를 고르게 하는 질문."""

    #: 답을 받을 때 쓰는 이름. 묶어 보낸 질문들을 구별한다.
    name: str
    #: 판단 기준(모델에게 주는 지시).
    instructions: str
    #: 고를 수 있는 값들. **서버가 정한 목록**이고, 답이 이 안에 없으면 거절한다.
    options: tuple[str, ...]


@dataclass(frozen=True)
class Verdict:
    """질문 하나의 답."""

    value: str
    #: 모델이 말한 확신. **분기에 쓰지 않는다**(위 docstring).
    confidence: float | None = None


class DecisionPort(Protocol):
    async def decide(self, state: str, questions: tuple[Choice, ...]) -> dict[str, Verdict]:
        """상태 하나를 주고 질문들을 **한 번에** 묻는다.

        답에 없는 질문 이름이나 선택지 밖의 값은 구현이 거절한다 — 모델이 고르지 않은 것을
        서버가 추측하면, 그 추측이 판정 결과가 된다.
        """
        ...
