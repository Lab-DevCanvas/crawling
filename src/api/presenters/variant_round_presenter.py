"""조합 시험 회차를 화면이 쓰는 모양으로 바꾼다.

질문별 답은 **여기서 내보내지 않는다.** 목록 화면이 필요한 것은 "어느 회차가 무엇을 쟀는가"이고,
질문별 답까지 실으면 회차 스무 개를 그리는 데 수 MB가 오간다. 자세한 것은 파일이 갖는다.
"""

from __future__ import annotations

from collections.abc import Sequence

from src.api.schemas.workbench import (
    VariantRoundListResponse,
    VariantRoundRead,
    VariantRoundScore,
)
from src.core.types.variant_round import VariantRound


def to_variant_round_list(rounds: Sequence[VariantRound]) -> VariantRoundListResponse:
    return VariantRoundListResponse(
        rounds=[
            VariantRoundRead(
                id=one.id,
                # 사람이 읽는 시각이다. 초까지만 — 밀리초는 화면에서 아무 뜻이 없다.
                created_at=one.created_at.isoformat(timespec="seconds"),
                dataset=one.dataset,
                variants=list(one.variants),
                questions=one.questions,
                scored=one.is_scored,
                scores={name: VariantRoundScore(**value) for name, value in one.scores.items()},
                problem=one.problem,
            )
            for one in rounds
        ]
    )
