"""
지표 회차 하나 — **쌓아서 견주는** 모양.

역할/범위: 한 번의 판정이 낸 지표판과 판정 결과를 담는다. 지표의 정의는 선언이, 판정의 규칙은
`src/core/services/evaluation/gate.py`가, 커밋되는 문서의 모양은
`src/core/services/evaluation/records.py`가 소유한다.

## 왜 파일만으로는 부족한가

회차 결과는 이미 `evaluation/runs/`에 커밋된다. 그것은 **재현의 근거**로는 맞지만 화면이 읽기에는
맞지 않다 — 작업대는 저장소를 들고 있지 않고, 사람이 "지난주보다 나아졌나"를 보려면 파일을
받아 열어야 한다. 그래서 같은 사실을 데이터베이스에도 쌓는다.

**두 벌이 되는 대가를 안다.** 그래서 어느 쪽이 원본인지 정한다: 판정의 근거는 **파일**이고
(커밋되므로 누가 언제 무엇을 바꿨는지가 이력에 남는다), 데이터베이스는 **보기**다. 숫자가
갈리면 파일이 이긴다. 담기에 실패해도 회차는 성공이다 — 이미 재고 판정했고, 그 결과는 파일에
있다.

## 무엇을 담고 무엇을 담지 않는가

담는 것: 어느 파이프라인·어느 조합·어느 커밋에서, 어떤 지표가 얼마였고, 판정이 무엇이었는지.
담지 않는 것: **질문별 원본 출력.** 그것은 회차마다 수백 킬로바이트이고, 화면이 보여 줄 것은
지표판이다. 같은 판단이 커밋되는 문서에도 적혀 있다.

## 지표판 전용으로 밀린 지표를 가려 담는다

기계가 만든 라벨에서 나온 지표는 관문에 들어가지 않는다(`gate.panel_only_metrics`). 화면이
그 사실을 보이지 않으면 사람이 임계를 보고 **그 지표가 회차를 막는다고 읽는다.** 그래서
회차마다 어느 지표가 판정에 쓰였는지를 함께 담는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class MetricReading:
    """지표 하나를 한 회차에서 잰 값."""

    name: str
    value: float
    sample_size: int
    #: 지표판이 읽는 설명. 판정에는 쓰지 않는다 — 쓰면 설명을 늘릴 때마다 판정이 바뀐다.
    detail: dict[str, object] = field(default_factory=dict)
    #: 이 지표가 이 회차의 **판정에 쓰였는가.** 거짓이면 지표판에만 올랐다.
    gating: bool = True


@dataclass(frozen=True)
class MetricRound:
    """판정 한 회차."""

    id: str
    created_at: datetime
    pipeline: str
    #: 어느 조합으로 쟀는가. 지표 판정은 조합을 모르지만(증거만 받는다) **증거가 조합을 안다** —
    #: 그 이름을 함께 담지 않으면 두 회차의 숫자를 견줄 때 무엇이 달랐는지 말할 수 없다.
    variant: str = ""
    #: 통과·경고·실패.
    status: str = "pass"
    readings: tuple[MetricReading, ...] = ()
    #: 회차를 실패시킨 사유.
    failures: tuple[str, ...] = ()
    #: 지표판에 표시하지만 회차를 실패시키지 않는 사유.
    warnings: tuple[str, ...] = ()
    #: 어느 코드에서 나온 숫자인가. 없으면 `unknown`.
    commit: str = "unknown"
    #: 예산 경로로 돌았는가.
    budget_enabled: bool = False
    #: 어느 정답집으로 쟀는가(읽은 시각·질문 수·판정 수). 적지 않으면 월요일의 정답집으로 만든
    #: 기준선과 금요일의 회차가 비교되고, **그 차이가 코드 탓으로 읽힌다.**
    golden_set: dict[str, object] = field(default_factory=dict)

    @property
    def gated(self) -> tuple[MetricReading, ...]:
        """판정에 쓰인 지표."""
        return tuple(reading for reading in self.readings if reading.gating)

    @property
    def panel_only(self) -> tuple[MetricReading, ...]:
        """지표판에만 오른 지표 — 기계가 만든 라벨에서 나온 것들이다."""
        return tuple(reading for reading in self.readings if not reading.gating)
