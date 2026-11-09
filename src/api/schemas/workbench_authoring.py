"""작업대의 질문·후보·판정 요청·응답 스키마.

역할/범위: 작업대 앱이 주고받는 모양만 담는다. 값의 허용 범위는 `src/core/types/golden.py`가,
전이 규칙은 `src/core/services/evaluation/questions.py`가 소유한다 — 여기서 그 규칙을 다시 적지
않는다(두 곳에 적으면 한쪽만 바뀐다).
"""

from pydantic import BaseModel, Field

#: 사람이 적는 글의 길이 상한. 상한을 두는 이유: 인증이 없는 화면이라 **누구나 쓸 수 있고**,
#: 상한이 없으면 한 사람이 문서 하나로 저장소를 채울 수 있다.
TEXT_LIMIT = 500
NAME_LIMIT = 100


class QuestionCreateRequest(BaseModel):
    text: str = Field(min_length=1, max_length=TEXT_LIMIT, description="사람이 쓴 질문 문구")
    intent: str = Field(
        min_length=1,
        max_length=TEXT_LIMIT,
        description="이 질문으로 무엇을 드러내려 했는가 — 판정이 갈릴 때 질문의 모호함인지 판단의 차이인지 가르는 근거",
    )
    author: str = Field(min_length=1, max_length=NAME_LIMIT, description="쓴 사람(자기 신고)")
    gating: bool = Field(default=True, description="거짓이면 지표판 전용 — 관문의 값에 안 들어간다")
    expects_empty: bool = Field(default=False, description="빈 결과가 정답인 질문인가")


class QuestionActorRequest(BaseModel):
    """누가 하는 일인지만 필요한 요청(올리기)."""

    by: str = Field(min_length=1, max_length=NAME_LIMIT, description="하는 사람(자기 신고)")


class QuestionRetireRequest(QuestionActorRequest):
    reason: str = Field(
        min_length=1, max_length=TEXT_LIMIT, description="왜 버리는가 — 없으면 되짚을 수 없다"
    )


class IntentAmendRequest(BaseModel):
    """의도만 고친다 — 올라간 질문에도 쓸 수 있다(문구는 그대로다)."""

    by: str = Field(min_length=1, max_length=NAME_LIMIT, description="고치는 사람(자기 신고)")
    intent: str = Field(
        min_length=1, max_length=TEXT_LIMIT, description="이 질문으로 드러내려는 것"
    )


class QuestionRewriteRequest(QuestionActorRequest):
    text: str = Field(min_length=1, max_length=TEXT_LIMIT)
    intent: str = Field(min_length=1, max_length=TEXT_LIMIT)


class CandidateAddRequest(QuestionActorRequest):
    item_id: str = Field(
        min_length=1, max_length=200, description="`{source}:{source_native_id}` 꼴"
    )
    title: str = Field(default="", max_length=TEXT_LIMIT)
    source: str = Field(default="", max_length=100)


class JudgementRequest(BaseModel):
    item_id: str = Field(min_length=1, max_length=200)
    value: str = Field(min_length=1, max_length=20, description="활성 척도가 허용하는 값")
    rationale: str = Field(
        min_length=1, max_length=TEXT_LIMIT, description="왜 그렇게 판정했는가 — 필수"
    )
    judged_by: str = Field(min_length=1, max_length=NAME_LIMIT)


class QuestionRowResponse(BaseModel):
    question_id: str
    text: str
    intent: str
    status: str
    author: str
    gating: bool
    expects_empty: bool
    candidates: int
    settled: int
    conflicted: int
    unmarked: int
    promotable: bool = Field(description="보는 사람이 이 질문을 올릴 수 있는가")


class QuestionListResponse(BaseModel):
    questions: list[QuestionRowResponse]


class OverviewResponse(BaseModel):
    gating_approved: int
    panel_only_approved: int
    drafts: int
    promotion_queue: int
    conflicts: int
    target: int = Field(description="정답집의 목표 규모")


class QuestionCreatedResponse(BaseModel):
    question_id: str
    status: str


class CandidateJudgementResponse(BaseModel):
    value: str
    rationale: str
    judged_by: str


class CandidateResponse(BaseModel):
    item_id: str
    source: str
    title: str
    state: str = Field(description="unmarked · settled · conflicted")
    judgements: list[CandidateJudgementResponse]


class QuestionDetailResponse(BaseModel):
    question_id: str
    text: str
    scale_values: list[str] = Field(description="화면이 그릴 값 버튼 — 선언에서 온다")
    positive_values: list[str] = Field(description="그 척도에서 적합으로 세는 값")
    candidates: list[CandidateResponse]


class ProposalResponse(BaseModel):
    added: int = Field(description="이번 제안으로 새로 담긴 후보 수")
