"""조합을 시험할 때 **무엇을 묻고 무엇을 기대하는가.**

## 왜 따로 둔 타입인가

질문의 출처가 하나가 아니다. 지금은 작업대에서 사람이 올린 정답집이고, 앞으로는 외부에서 받은
데이터셋(GT)이 올 수 있다. 그 둘은 담긴 자리와 모양이 다르지만 **시험이 쓰는 모양은 같아야**
한다 — 같지 않으면 출처마다 시험 코드가 갈라지고, 그러면 "어느 출처로 쟀는가"에 따라 결과를
견줄 수 없다.

## 기대 답은 **없을 수도 있다**

없으면 지표를 재지 않고 나란히 놓기만 한다. 비어 있는 기대를 0점으로 세면 "라벨을 아직 안
붙였다"가 "그 조합이 틀렸다"로 보인다 — 가장 틀리기 쉬운 자리다.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class DatasetQuestion:
    """물을 것 하나와, 있으면 기대하는 답."""

    id: str
    text: str
    #: 이 질문에 **나와야 하는** 공고 식별자. `None`은 "아직 모른다"이고 빈 튜플은 "하나도
    #: 나오지 않아야 한다"다 — 그 둘을 합치면 빈 결과가 정답인 질문을 잴 수 없다.
    expected_ids: tuple[str, ...] | None = None
    #: 공고별 등급(0~3). 있으면 순위까지 잰다. 적지 않은 공고는 아직 보지 않은 것이다.
    grades: Mapping[str, int] | None = None

    @property
    def is_labelled(self) -> bool:
        """기대 답이 적혀 있는가. 적혀 있을 때만 지표를 잰다."""
        return self.expected_ids is not None


@dataclass(frozen=True)
class DatasetDeclaration:
    """질문 묶음 하나의 선언 — 어디서 읽고 무엇이라 부르는가."""

    name: str
    #: 읽는 방식. 등록표에 있는 이름이어야 한다(`src/core/services/evaluation/datasets.py`).
    kind: str
    description: str
    #: 파일에서 읽는 묶음의 경로. 저장소 안의 상대 경로다. 저장소에서 읽는 묶음은 비어 있다.
    path: str = ""
