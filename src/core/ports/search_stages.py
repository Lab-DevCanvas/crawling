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


class SearchCallRecorderPort(Protocol):
    """공급자 호출 하나의 **걸린 시간**을 적는 자리.

    `SearchStageRecorderPort`와 왜 따로인가: 그쪽은 **후보를 떨구는** 단계를 재고 이쪽은
    **공급자를 부르는** 자리를 잰다. 둘은 겹치지 않는다 — 질의 해석과 답 생성은 후보를
    떨구지 않아 관측 단계 목록에 없는데, 시간이 가장 많이 드는 곳이 바로 거기다. 한 Port로
    합치면 "들어온 것 = 나간 것"인 관측만 늘고 시간은 여전히 안 보인다.

    왜 Port인가: 이 시간은 이미 요청별 진단 기록에 남고 있다. 그것을 평가 회차가 쓰려면
    **내보내는 자리**가 있어야 하는데, 검색 경로가 평가의 저장 기술을 알게 하면 안 된다.
    평가 회차만 이것을 끼우고, 운영 조립은 끼우지 않는다.
    """

    def observe_call(
        self,
        *,
        request_id: str,
        stage: str,
        attempt: int,
        elapsed_ms: float,
    ) -> None:
        """호출 하나를 적는다.

        `stage`는 그 호출을 **감싸고 있던** 파이프라인 단계다 — 공급자 어댑터는 자기가 어느
        단계에서 불렸는지 모르므로, 적는 쪽이 그 맥락을 붙인다.

        `attempt`는 1부터 센다. 지금 공급자 어댑터는 호출 안에서 재시도하지 않으므로 늘 1이고,
        재시도를 하게 되면 그 자리에서 이 값을 올린다 — 합치면 "한 번에 느렸다"와 "두 번
        시도했다"가 같은 숫자가 되는데 고칠 곳이 다르다.

        **적는 일이 실패해도 검색은 성공한다.** 평가를 위해 둔 장치가 사용자의 검색을 깨뜨리면
        쓸모와 대가가 맞지 않는다.
        """
        ...
