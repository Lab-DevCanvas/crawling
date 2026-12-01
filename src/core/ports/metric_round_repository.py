"""지표 회차를 담고 꺼내는 계약.

쌓는 쪽은 판정 진입점이고 읽는 쪽은 작업대 화면이다. 둘이 같은 저장소를 보지만 **서로를
모른다** — 그래서 담는 자리를 바꿀 때 어느 쪽도 고치지 않는다. 같은 모양과 근거가
`src/core/ports/variant_round_repository.py`에 있다.

**담기 실패가 회차를 실패시키지 않는다.** 회차는 이미 재고 판정했고 그 결과는 커밋되는 파일에
있다 — 담지 못한 것은 사유를 말하고 넘어간다. 그러지 않으면 "담지 못해서" 판정을 다시 돌리게
되고, RAG 회차에서 그것은 질문마다 공급자를 다시 부르는 일이다.
"""

from typing import Protocol

from src.core.types.metric_round import MetricRound


class MetricRoundRepositoryPort(Protocol):
    def save(self, round_: MetricRound) -> None:
        """회차 하나를 담는다."""
        ...

    def recent(self, limit: int, *, pipeline: str = "") -> tuple[MetricRound, ...]:
        """최근 회차를 새것부터. 파이프라인 이름을 주면 그것만 돌려준다."""
        ...
