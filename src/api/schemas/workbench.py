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
    ndcg: float | None = Field(
        default=None, description="상위 10건의 순위 점수(0~1). 등급이 적힌 묶음에서만 잰다"
    )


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


class QuestionGridRow(BaseModel):
    """표의 질문 행 하나."""

    question_id: str = Field(description="행을 가리키는 값. 고칠 수 없다")
    text: str = Field(description="질문 문구")
    intent: str = Field(description="이 질문으로 무엇을 드러내려는가")
    profile_id: str = Field(description="어느 가상 사용자로 묻는가")
    answerability: str = Field(description="원문에 답할 근거가 얼마나 있는가")
    gating: bool = Field(description="합격·불합격 판정에 쓰는가")
    expects_empty: bool = Field(description="빈 결과가 정답인 질문인가")
    origin: str = Field(description="기계가 만들었는가, 사람이 썼는가")
    verified_by: str = Field(description="사람이 이 행을 보았는가. 이름이 있으면 본 것이다")
    required_evidence: int = Field(
        description="필수 근거 수. 0이면 그 질문은 포함률 지표의 표본에서 빠진다"
    )
    required_facts: int = Field(description="필수 사실 수. 0이면 정답률 지표의 표본에서 빠진다")
    labels: int = Field(description="이 질문에 붙은 공고 라벨 수")
    labels_verified: int = Field(description="그중 사람이 본 수")


class LabelGridRow(BaseModel):
    """표의 라벨 행 하나 — 질문 하나 x 공고 하나."""

    question_id: str = Field(description="행을 가리키는 값의 하나. 고칠 수 없다")
    item_id: str = Field(description="행을 가리키는 값의 하나. 고칠 수 없다")
    purpose_match: str = Field(description="질문의 목적과 맞는가")
    eligibility: str = Field(description="이 사용자가 자격을 충족하는가")
    reason: str = Field(description="왜 그 판정인가")
    quotes: list[str] = Field(description="판정을 뒷받침하는 원문 구절")
    missing_in_source: list[str] = Field(description="원문에서 확인할 수 없었던 조건")
    missing_in_profile: list[str] = Field(description="프로필에 값이 없어 판정하지 못한 조건")
    origin: str = Field(description="기계가 만들었는가, 사람이 고쳤는가")
    verified_by: str = Field(description="사람이 이 행을 보았는가")


class QuestionGridResponse(BaseModel):
    """질문 표 전체."""

    rows: list[QuestionGridRow]


class LabelGridResponse(BaseModel):
    """라벨 표 전체."""

    rows: list[LabelGridRow]


class GridEditRequest(BaseModel):
    """셀 하나 이상을 고친다."""

    by: str = Field(min_length=1, max_length=100, description="고치는 사람(자기 신고)")
    changes: dict[str, object] = Field(description="고칠 열과 값. 고칠 수 없는 열 이름은 거절한다")


class LabelEditRequest(GridEditRequest):
    """라벨 행 하나를 고친다. 행을 가리키는 값을 본문에 담는다 —
    공고 식별자에 콜론이 들어 있어 경로에 두면 읽는 쪽마다 다르게 쪼갠다."""

    question_id: str = Field(min_length=1, description="어느 질문의 라벨인가")
    item_id: str = Field(min_length=1, description="어느 공고의 라벨인가")


class GridConfirmRequest(BaseModel):
    """고칠 것이 없다 — 보았다는 사실만 적는다."""

    by: str = Field(min_length=1, max_length=100, description="본 사람(자기 신고)")


class GridImportResponse(BaseModel):
    """되읽은 결과, 그리고 이어서 깨운 회차가 있으면 그것."""

    applied: int = Field(description="반영한 행 수")
    scope: str = Field(description="질문인가 라벨인가")
    triggered_dag: str = Field(
        default="", description="이어서 깨운 회차. 깨우지 않았으면 빈 문자열"
    )
    triggered_run: str = Field(
        default="", description="그 회차의 식별자. 오케스트레이터 화면에서 이 이름을 찾는다"
    )
    trigger_problem: str = Field(
        default="",
        description=(
            "깨우지 못한 사유. **되읽기는 이미 끝났다** — 둘을 한 숫자로 합치지 않는 이유는,"
            " 깨우지 못한 것을 되읽기 실패로 읽으면 사람이 같은 파일을 다시 올리게 되고 그"
            " 되읽기가 행마다 저장소에 다시 쓴다"
        ),
    )


class RunnableDagRead(BaseModel):
    """작업대에서 깨울 수 있는 회차 하나."""

    dag_id: str = Field(description="회차의 이름")
    label: str = Field(description="사람이 읽는 이름")
    params: list[str] = Field(description="이 회차가 받는 값의 이름. 여기 없는 열을 넘기면 버린다")
    why: str = Field(description="왜 이 회차를 화면에서 깨울 수 있게 두는가")


class RunnableDagListResponse(BaseModel):
    """깨울 수 있는 회차 목록. **평가만** 있다 — 수집·전수 재색인은 없다."""

    dags: list[RunnableDagRead]
    available: bool = Field(
        description=(
            "오케스트레이터를 끼웠는가. 거짓이면 깨울 수 없고, 사람은 오케스트레이터 화면에서"
            " 직접 누른다 — 조용히 성공을 돌려주지 않는다"
        )
    )
    reason: str = Field(description="끼우지 못한 사유. 끼웠으면 빈 문자열")


class RunTriggerRequest(BaseModel):
    """회차 하나를 깨운다."""

    dag_id: str = Field(min_length=1, description="깨울 회차의 이름")
    conf: dict[str, object] = Field(
        default_factory=dict, description="그 회차가 받는 값. 선언에 없는 열은 버린다"
    )


class RunTriggeredResponse(BaseModel):
    """깨운 결과."""

    dag_id: str = Field(description="깨운 회차")
    run_id: str = Field(description="그 회차의 식별자. 오케스트레이터 화면에서 이 이름을 찾는다")
    conf: dict[str, object] = Field(description="실제로 넘긴 값. 버려진 열은 여기 없다")
