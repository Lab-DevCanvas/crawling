"""조합 시험 회차 하나 — **남겨서 견주는** 모양.

## 왜 남기는가

회차 결과가 파일과 알림으로만 나가면, 어제 돌린 회차와 오늘 돌린 회차를 견줄 수 없다. 조합을
갈아끼워 최적을 찾는 일은 **여러 회차를 쌓아 비교하는 일**이라, 쌓이는 자리가 없으면 사람이
파일을 모아 두는 것에 의존하게 된다.

## 무엇을 남기고 무엇을 남기지 않는가

남기는 것: 어느 조합을 어느 묶음으로 몇 질문 돌렸는지, 지표가 있으면 그 지표, 그리고 질문별
답(고른 공고 식별자). 남기지 않는 것: **답변 본문과 공고 원문.** 그것은 양이 크고, 두 조합의
차이는 "무엇을 골랐는가"에서 먼저 드러난다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class VariantRound:
    """회차 하나."""

    id: str
    created_at: datetime
    #: 어떤 묶음으로 물었는가. 이것이 없으면 두 회차의 숫자를 견줄 수 없다 — 묶음이 다르면
    #: 숫자도 다른 것을 재고 있다.
    dataset: str
    variants: tuple[str, ...]
    questions: int
    #: 조합별 지표. 기대 답이 붙은 질문이 없으면 빈 표다(지표를 재지 않았다는 뜻이고,
    #: 0점이라는 뜻이 아니다).
    scores: dict[str, dict[str, int]] = field(default_factory=dict)
    #: 의심할 이유. "모든 질문에서 답이 같다" 같은 것 — 조합이 실제로 갈리지 않았을 수 있다.
    problem: str = ""
    #: 질문별 답. 화면이 펼쳐 보여 주는 값이다.
    comparisons: tuple[dict[str, object], ...] = ()

    @property
    def is_scored(self) -> bool:
        """지표를 쟀는가. 재지 않은 회차를 0점으로 보여 주지 않기 위한 구분이다."""
        return bool(self.scores)
