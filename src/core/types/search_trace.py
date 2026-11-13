"""검색 한 건의 기록 — 단계마다 들어온·나간 후보와 식별자와 조합 이름.

## 왜 평가의 관측과 따로 두는가

같은 "단계 관측"을 담지만 쓰임이 반대다. 평가의 수집기는 **회차 동안만** 메모리에 쌓여 증거
파일로 나가고, 이 기록은 **운영 요청마다** 나와 저장소로 간다. 수명·보존·실패 정책이 전부
다르다(그쪽은 증거를 꺼낼 때 순서가 틀리면 올리고, 이쪽은 어떤 실패도 검색을 깨뜨리지 않는다).
그래서 계약을 합치지 않고 담는 모양만 따로 둔다.

## 왜 바꿀 수 없는 값인가

기록은 **나중에** 쓰인다 — 부르는 쪽은 넘기고 돌아서고, 받는 쪽은 묶어서 저장소에 쓴다. 그
사이에 내용이 바뀌면 "요청이 끝난 뒤의 모습"이 기록된다. 넘긴 시점의 모습으로 얼어 있어야
기록이 재현의 근거가 된다.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class StageTrace:
    """단계 하나가 받은 후보와 내보낸 후보.

    **떨어진 후보를 따로 담지 않는다** — 들어온 것에서 나간 것을 뺀 것이라, 두 벌로 담으면
    한쪽만 고쳐질 수 있다(평가 쪽 관측과 같은 이유다).
    """

    name: str
    entered: tuple[str, ...]
    left: tuple[str, ...]
    elapsed_ms: float | None


@dataclass(frozen=True)
class SearchTrace:
    """요청 하나. 단계 목록은 **부른 순서**이고 그것이 파이프라인 순서다."""

    request_id: str
    #: 오류 응답에 실려 나가는 식별자. 둘이 함께 있어야 신고된 오류에서 이 기록을 찾는다.
    correlation_id: str
    #: 이 요청이 쓴 조합의 이름. 조합을 갈아끼우는 것이 목적이므로, **무엇이 돌았는지**가
    #: 기록에 없으면 기록을 비교에 쓸 수 없다.
    variant: str
    status: str
    retrieval_mode: str
    total_ms: float
    stages: tuple[StageTrace, ...]
