"""조합 시험 회차를 담고 꺼내는 계약.

쌓는 쪽은 배치(오케스트레이터가 깨우는 회차)이고 읽는 쪽은 작업대 화면이다. 둘이 같은 저장소를
보지만 **서로를 모른다** — 그래서 담는 자리를 바꿀 때 어느 쪽도 고치지 않는다.

**담기 실패가 회차를 실패시키지 않는다.** 회차는 이미 돌았고 호출 비용도 이미 썼다. 남기지
못한 것은 사유를 말하고 넘어간다 — 그러지 않으면 "담지 못해서" 그 회차를 다시 돌리게 되고,
그것은 비용을 두 번 쓰는 일이다.
"""

from typing import Protocol

from src.core.types.variant_round import VariantRound


class VariantRoundRepositoryPort(Protocol):
    def save(self, round_: VariantRound) -> None:
        """회차 하나를 담는다."""
        ...

    def recent(self, limit: int) -> tuple[VariantRound, ...]:
        """최근 회차를 새것부터 돌려준다."""
        ...
