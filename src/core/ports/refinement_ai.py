"""정제가 AI에 요구하는 것을 나타내는 Port.

역할/범위: 정제 모듈은 여기 선언된 계약만 알고, 어느 공급자가 어떤 방식으로 그 일을 하는지는
모른다. 공급자 구현은 `src/infra/`에 있고 조립은 `scripts/`에서만 한다.

## 두 겹으로 나눈 이유

- **작업 Port**(`StructuredExtractorPort`): 도메인이 요구하는 일 — "이 원문에서 이 스키마에 맞는
  값을 뽑아라". 정제 모듈이 의존하는 쪽이다.
- **능력 Port**(`SchemaGuidedTextPort`): 공급자가 할 수 있는 일 — "이 지시와 이 입력으로 이 스키마를
  지키는 결과를 내라". 공급자 구현이 만족시키는 쪽이다.

작업 Port 하나만 두면, 프롬프트 인젝션 방어와 프롬프트 조립이 공급자 구현 안으로 들어간다.
그러면 공급자를 더할 때마다 방어를 다시 구현해야 하고, 한 번 빠뜨리면 **그 경로의 방어만 조용히
사라진다**. 두 겹으로 나누면 방어는 도메인 한 곳에 남고 공급자는 받은 것을 실어 보내기만 한다.

이 구분이 단계 구성(싸고 빠른 분류로 먼저 걸러낸 뒤 남은 것만 비싼 모델로 확정하는 식)의 자리도
만든다 — 여러 능력 Port를 엮어 작업 Port 하나를 만족시키면 되고, 정제 모듈은 그 사실을 모른다.

## 왜 동기인가

정제는 **배치 전용**이다(`scripts/run_refinement.py`). HTTP 요청 경로에서 호출되지 않으므로
비동기로 얻을 것이 없는데, 비동기로 만들면 호출부와 그 테스트 전체를 함께 바꿔야 한다 —
동작이 같다는 것을 보장해야 하는 상황에서 이득 없이 위험만 늘린다.

검색 경로(`src/core/ports/ai_search.py`)가 비동기인 것은 그쪽이 요청을 받아 응답하는 경로라서다.
두 경로의 사정이 다르므로 계약도 다르다 — 한쪽에 맞추려고 다른 쪽을 바꾸지 않는다.
"""

from dataclasses import dataclass
from typing import Any, Protocol

#: 한 번의 추출에 허용하는 출력 길이의 기본값.
#:
#: 한 곳에 둔다 — 같은 기본값이 계약과 구현 여러 곳에 흩어져 있으면 한쪽만 바뀌어도
#: 아무 검사도 걸리지 않고, 경로에 따라 다른 한도로 요청이 나간다.
DEFAULT_MAX_OUTPUT_TOKENS = 4096


@dataclass
class ExtractionResult:
    """구조화 추출 한 건의 결과.

    `data`만 갖는다 — 지금 호출부 세 곳이 그것만 읽는다. 응답한 모델 식별자나 종료 사유 같은
    공급자별 정보를 계약에 넣지 않은 이유: 쓰지 않는 값을 계약에 두면 새 공급자 구현이 없는
    개념을 흉내내야 한다.
    """

    data: dict[str, Any]


class SchemaGuidedTextPort(Protocol):
    """지시와 입력을 받아 **주어진 스키마를 지키는** 결과를 낸다.

    공급자가 스키마를 어떻게 강제하는지는 구현의 몫이다 — 이름 붙인 도구를 강제하는 공급자도
    있고 응답 스키마만 받는 공급자도 있다. `task_name`은 전자를 위한 것이고 후자는 무시한다.

    `system`과 `user`는 **이미 완성된 문장**이다. 구현은 그것을 고치지 않는다 — 거기에 인젝션
    방어가 들어 있고, 구현이 손대면 그 방어가 공급자마다 달라진다.

    `task_instructions`는 방어 문구가 붙지 않은 작업 지시다. 공급자가 작업 설명을 따로 요구할 때
    쓴다. `system`에서 잘라 쓰지 않고 따로 받는 이유: 지시문에 빈 줄이 하나 들어가는 순간 잘라낸
    값이 조용히 달라진다. 그런 함정은 두지 않는다.
    """

    def complete(
        self,
        *,
        task_name: str,
        task_instructions: str,
        system: str,
        user: str,
        output_schema: dict[str, Any],
        max_output_tokens: int,
    ) -> dict[str, Any]: ...


class StructuredExtractorPort(Protocol):
    """신뢰할 수 없는 원문에서 주어진 스키마에 맞는 값을 뽑는다.

    "신뢰할 수 없는"이 계약의 일부다 — 구현은 원문을 지시문이 아니라 **데이터로** 다뤄야 한다.
    """

    def extract(
        self,
        *,
        task_name: str,
        task_instructions: str,
        untrusted_document: str,
        output_schema: dict[str, Any],
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
    ) -> ExtractionResult: ...
