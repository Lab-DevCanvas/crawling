"""작업대 응답 스키마.

역할/범위: 작업대 앱이 돌려주는 모양만 담는다. 운영 API의 공개 스펙에는 실리지 않는다(작업대는
별도 앱이고 그 앱은 자기 스펙 경로를 끈다 — `src/api/workbench.py`).
"""

from pydantic import BaseModel, Field


class WorkbenchHealthResponse(BaseModel):
    """작업대 컨테이너가 살아 있는가.

    배포 검증과 상시 검증이 컨테이너마다 이 경로를 두드린다 — 운영 API와 같은 모양으로 답해야
    두 곳이 같은 방식으로 확인할 수 있다.
    """

    status: str = Field(description="`ok` 하나뿐. 다른 값은 돌려주지 않는다")
    app: str = Field(description="어느 앱이 답했는가 — 두 컨테이너를 헷갈리지 않기 위해")


class VariantRoundScore(BaseModel):
    """조합 하나의 지표. **기대 답이 붙은 질문만** 센 값이다."""

    labelled_questions: int = Field(description="기대 답이 붙어 있던 질문 수")
    expected_total: int = Field(description="기대한 공고 수의 합")
    found: int = Field(description="그중 실제로 나온 수")
    empty_expected: int = Field(description="아무것도 나오지 않아야 하는 질문 수")
    correctly_empty: int = Field(description="그중 실제로 비어 있던 수")


class VariantRoundRead(BaseModel):
    """조합 시험 회차 하나."""

    id: str = Field(description="회차 식별자")
    created_at: str = Field(description="돌린 시각(KST)")
    dataset: str = Field(description="어떤 질문 묶음으로 물었는가")
    variants: list[str] = Field(description="돌린 조합")
    questions: int = Field(description="물은 질문 수")
    scored: bool = Field(description="지표를 쟀는가. 거짓은 '기대 답이 없었다'이고 '0점'이 아니다")
    scores: dict[str, VariantRoundScore] = Field(description="조합별 지표. 재지 않았으면 빈 표")
    problem: str = Field(description="의심할 이유. 없으면 빈 문자열")


class VariantRoundListResponse(BaseModel):
    """최근 회차 목록 — 새것부터."""

    rounds: list[VariantRoundRead]


class MetricReadingRead(BaseModel):
    """지표 하나를 한 회차에서 잰 값."""

    name: str = Field(description="지표 이름")
    value: float = Field(description="잰 값")
    sample_size: int = Field(description="몇 개의 관측에서 나왔는가. 덮개가 판정의 일부다")
    gating: bool = Field(
        description=(
            "이 회차의 판정에 쓰였는가. 거짓이면 지표판에만 올랐다 —"
            " 기계가 만든 라벨에서 나온 지표이고, 그 라벨이 채점의 기준이 되면 평가가 자기를"
            " 채점한다"
        )
    )
    detail: dict[str, object] = Field(description="지표판이 읽는 설명. 판정에는 쓰지 않는다")


class MetricRoundRead(BaseModel):
    """판정 한 회차."""

    id: str = Field(description="회차 식별자")
    created_at: str = Field(description="판정한 시각")
    pipeline: str = Field(description="어느 파이프라인을 쟀는가")
    variant: str = Field(description="어느 조합의 증거였는가. 비어 있으면 증거가 적지 않았다")
    status: str = Field(description="통과·경고·실패")
    budget_enabled: bool = Field(description="예산 경로로 돌았는가")
    commit: str = Field(description="어느 코드에서 나온 숫자인가")
    readings: list[MetricReadingRead] = Field(description="지표판")
    failures: list[str] = Field(description="회차를 실패시킨 사유")
    warnings: list[str] = Field(description="실패시키지 않는 사유")
    golden_set: dict[str, object] = Field(description="어느 정답집으로 쟀는가")


class MetricRoundListResponse(BaseModel):
    """최근 판정 회차 — 새것부터."""

    rounds: list[MetricRoundRead]
