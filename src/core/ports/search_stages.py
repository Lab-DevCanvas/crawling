"""
SearchStageRecorderPort — 검색이 단계마다 받은 후보와 내보낸 후보를 적는 추상 인터페이스.

왜 남기는가: "재현율이 떨어졌다"까지만 아는 상태로는 고칠 곳을 찾지 못한다. 추적 플랫폼을
들이지 않기로 했으므로(docs/evaluation-platform.md 4절) 그 일을 단계별 관측이 한다 — 정답이
어느 단계에서 떨어졌는지, 후보가 어느 단계에서 무너지는지를 지표가 지목한다.

왜 Port인가: 평가 기록의 저장 기술을 검색 서비스가 몰라야 한다. 평가 회차만 이 Port를 끼우며,
운영 요청의 원인 추적은 별도 `src/core/ports/search_trace.py` 계약을 사용한다.

단계 이름의 단일 출처는 변형 선언(`src/shared/config/variants.py`)이다.
"""

from collections.abc import Sequence
from typing import Protocol


class SearchStageRecorderPort(Protocol):
    def observe(
        self,
        *,
        request_id: str,
        name: str,
        entered: Sequence[str],
        left: Sequence[str],
        elapsed_ms: float | None,
    ) -> None:
        """단계 하나의 관측을 적는다.

        **떨어진 후보를 넘기지 않는다** — 들어온 것에서 나간 것을 뺀 것이라, 두 벌로 담으면
        한쪽만 고쳐질 수 있다. 부른 순서가 파이프라인 순서다: 담는 쪽은 순서를 보존해야 한다.
        """
        ...
