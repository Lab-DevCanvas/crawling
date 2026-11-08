"""
SearchQueryLogPort — 실제로 들어온 검색 질문을 남기는 추상 인터페이스.

왜 남기는가: 평가의 질문 집합은 **사람이 전부 쓴다**(기계 파생을 하면 수집하지 않는 영역이
질문이 되지 못해, "그 영역을 안 모은다"는 결함이 평가에서 구조적으로 보이지 않는다). 그래도
실사용 질문을 남겨 두면 **"사람이 쓴 질문이 실사용과 얼마나 닮았나"**를 나중에 대조할 수 있다.
닮지 않았다면 평가가 아무도 하지 않는 질문을 재고 있다는 뜻이고, 그 사실은 기록이 없으면 알 수
없다. 설계는 docs/evaluation-platform.md 7절.

제품 분석(별개 트랙)이 아니라 **이 저장소의 기록**이다 — 평가가 읽을 수 있어야 하므로 우리
저장소에 있어야 한다.

왜 Port인가: 기록이 실패해도 검색은 성공해야 한다. 그 판단(실패를 삼킨다)을 부르는 쪽에 두려면
부르는 쪽이 구체 저장 기술을 몰라야 한다.
"""

from datetime import datetime
from typing import Protocol


class SearchQueryLogPort(Protocol):
    def record(
        self,
        *,
        message: str,
        result_count: int,
        status: str,
        asked_at: datetime | None = None,
    ) -> None:
        """질문 하나를 남긴다.

        **본문 말고는 남기지 않는다.** 프로필·필터·이력에는 사용자가 자기에 대해 적은 것이 들어
        있고, 이 기록의 쓸모는 "무엇을 물었나"에만 있다. 쓸모 없는 개인 정보를 들고 있으면
        지켜야 할 것만 늘어난다.
        """
        ...
