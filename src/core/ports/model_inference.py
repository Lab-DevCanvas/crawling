"""모델 공급자의 **능력**을 종류별로 가른 Port.

역할/범위: "어떤 모델을 쓰는가"를 도메인에서 떼어내는 가장 아래 층이다. 여기 있는 Port는
도메인이 요구하는 **일**(구조화 추출, 분류 같은 것)이 아니라 공급자가 제공하는 **능력**을
나타낸다 — 그 일을 어떻게 조합할지는 역할 Port와 그것을 엮는 도메인 서비스가 정한다.

## 왜 능력을 종류별로 가르는가

모델이 돌려주는 모양이 근본적으로 다르다. 확률만 내놓는 분류 전용 모델은 글을 쓰지 못하고,
글을 쓰는 모델에 확률 분포를 요구하면 그 모델의 강점을 못 쓴다. 하나의 Port로 둘을 다 담으면
**구현 중 절반이 자기가 못 하는 메서드를 가진다** — 그러면 호출부가 "이 구현이 이걸 할 수
있는가"를 런타임에 묻게 되고, 타입으로 분리한 뜻이 사라진다.

가른 덕에 얻는 것: 싸고 빠른 분류로 **먼저 걸러내고**, 남은 것만 비싼 모델로 **확정하는** 구성을
도메인 서비스가 조립만으로 만들 수 있다. 어느 쪽 공급자를 바꾸든 다른 쪽은 건드리지 않는다.

## 왜 벡터 Port가 여기 없는가

임베딩 능력은 `src/core/ports/ai_search.py`의 `EmbeddingPort`가 이미 갖는다. 같은 능력을 두 벌
정의하면 구현이 어느 쪽을 만족해야 하는지 흐려지므로 그쪽을 쓴다.

## 호출 관례

모두 async다. 모델 호출은 네트워크를 타고, 여러 단계를 **동시에** 돌리는 구성이 이 설계의
목적이기 때문이다. 저장소의 Port 관례도 그쪽에 맞춰져 있다.
"""

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class ModelChoice:
    """분류 결과 하나. 고른 값과 그 확신도를 함께 갖는다.

    확신도를 함께 돌려주는 이유: 단계를 엮는 구성에서 **다음 단계로 넘길지**를 그 값으로 정한다.
    확신도 없이 선택만 받으면 "애매한 것만 비싼 모델에 넘긴다"는 판단을 할 수 없다.
    """

    label: str
    confidence: float


@dataclass
class ClassificationOutcome:
    """분류 한 건의 결과 전체.

    `choices`는 확신도 내림차순이다 — 호출부가 정렬을 다시 하지 않게 한다. 비어 있을 수 있다
    (모델이 어느 것도 고르지 못한 경우). 그 경우를 `None`이 아니라 빈 목록으로 두는 이유:
    "호출이 실패함"과 "판단을 못 함"은 다른 사건이고, 전자는 예외로 올라온다.
    """

    choices: list[ModelChoice] = field(default_factory=list)

    @property
    def top(self) -> ModelChoice | None:
        return self.choices[0] if self.choices else None


@dataclass
class GenerationOutcome:
    """글을 쓰거나 구조화된 값을 돌려주는 모델의 결과.

    `structured`가 있으면 모델이 요구한 스키마대로 값을 채운 것이고, 없으면 `text`만 있다.
    둘 중 무엇이 오는지는 호출 시 스키마를 줬는지에 달렸다.
    """

    text: str | None = None
    structured: dict[str, Any] | None = None


class ClassificationPort(Protocol):
    """정해진 선택지 중에서 고르고 확신도를 돌려주는 모델.

    글을 쓰지 않는다. 분류 전용 모델이 이 자리에 들어오고, 일반 모델로도 구현할 수 있다 —
    도메인은 어느 쪽인지 알지 못한다.
    """

    async def classify(
        self, text: str, labels: list[str], *, instruction: str | None = None
    ) -> ClassificationOutcome: ...


class TextGenerationPort(Protocol):
    """글 또는 주어진 스키마에 맞는 값을 돌려주는 모델.

    `schema`를 주면 그 모양으로 채워 달라는 뜻이다. 그것을 도구 호출로 구현하든 다른 방식으로
    하든 공급자 구현의 몫이고, 도메인은 결과 모양만 안다.
    """

    async def generate(
        self,
        prompt: str,
        *,
        schema: dict[str, Any] | None = None,
        system: str | None = None,
    ) -> GenerationOutcome: ...
