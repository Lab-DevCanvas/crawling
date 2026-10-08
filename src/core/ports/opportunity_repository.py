"""
`OpportunityRepositoryPort` — 정제 결과를 구조화 저장소에 쓰는 경로의 추상 인터페이스.

역할/범위: 도메인 계층이 "Opportunity를 저장한다"를 표현하는 유일한 수단이다. 구현체는
`src/infra/postgres/`에 있고, 도메인은 그것이 관계형인지 무엇인지 모른다 — 레이어 검사기가
그 무지를 강제한다.

## 왜 upsert 하나뿐인가

정제 배치가 이 저장소에 하는 일은 "이 기회의 현재 모습을 써 둔다" 하나다. 부분 갱신 메서드를
여럿 두면 호출부가 "무엇을 어느 순서로 저장해야 하는가"를 알아야 하고, 그 지식이 도메인과 저장
계층 양쪽에 흩어진다. 기회 하나를 통째로 넘기면 그 판단이 구현체 안으로 들어간다.

옛 구조의 저장 포트(`activity_refinement_repository.py`)는 필드별 갱신 메서드를 여럿 갖는데,
그것은 그쪽이 "이미 있는 문서에 정제 결과를 덧칠"하는 모델이기 때문이다. 새 구조는 정제가 끝난
결과만 저장하므로 덧칠할 일이 없다.

## 재수집 때 같은 기회를 어떻게 찾는가

기회 식별자는 서비스가 발급한 값이라 원본에서 유도되지 않는다. 그래서 찾는 열쇠는 출처
쌍(소스, 원본 ID)이고, 그것으로 이미 있는 기회를 찾아 갱신한다 — 없으면 새로 만든다.
그 판정은 구현체가 하고, 호출부는 결과로 식별자만 받는다.
"""

from typing import Protocol

from src.core.types.opportunity.models import Opportunity


class OpportunityRepositoryPort(Protocol):
    def upsert(self, opportunity: Opportunity) -> str:
        """기회 하나를 저장하고 그 식별자를 반환한다.

        출처 쌍(소스, 원본 ID)으로 이미 있는 기회를 찾으면 그것을 갱신하고, 없으면 새로 만든다.
        반환값이 새 식별자인지 기존 것인지는 호출부가 알 필요가 없다 — 알아야 한다면 그 사실이
        저장 계층 밖으로 새는 것이다.
        """
        ...

    def find_by_source(self, source: str, source_native_id: str) -> Opportunity | None:
        """출처 쌍으로 기회를 찾는다. 없으면 `None`.

        정제 배치가 "이 출처를 이미 정제했는가"를 판단할 때 쓴다 — 그 판정에 필요한 값
        (마지막 정제 시점의 원문 해시, 처리 파이프라인 버전)이 반환되는 기회에 들어 있다.
        """
        ...
