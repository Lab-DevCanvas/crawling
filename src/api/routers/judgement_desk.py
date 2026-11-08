"""
`/judge` 라우터 — 팀원이 각자의 컴퓨터에서 정답집 후보에 O/X와 사유를 매기는 화면.

## 의도적으로 열려 있다

**이 라우터는 인증이 없다.** 주소를 아는 누구나 정답집에 쓸 수 있고, 정답집은 모든 지표의
밑바닥이다. 판정자 이름도 쓴 사람이 적는 값이라 검증되지 않는다. 이것은 실수가 아니라 선택이다 —
지금 단계에서 권한 분리에 들이는 비용이 그 위험보다 크다고 판단했다(`docs/evaluation-platform.md`
5절이 그 대가까지 소유한다).

판단이 뒤집히면 바꿀 자리는 하나다: `src/api/main.py`의 `app.include_router(judgement_desk.router)`
줄에 `dependencies=`를 붙인다. 운영 API의 인증 구조를 그대로 재사용하는 일이고, 이 파일과 화면은
고치지 않는다. 운영 API와 섞이지 않게 경로 접두사(`/judge`)를 따로 두고 의존성도 따로 받는다.

공개 스펙과 SDK에는 싣지 않는다(`include_in_schema=False`): 제품 표면이 아닌 개발자 도구이고,
SDK 사용자에게 정답집 쓰기 경로를 알릴 이유가 없다.

지표는 여기서 계산하지 않는다. 지표가 화면과 회차 두 곳에서 계산되면 숫자가 어긋나기 시작하므로
계산은 사람이 누르는 회차만 한다. 목록의 세 개수(확정·충돌·미표시)는 일이 남은 곳을 보이는
진행 표시다.
"""

from fastapi import APIRouter, Depends, status
from fastapi.responses import HTMLResponse

from src.api.deps import get_judgement_desk_service
from src.api.presenters.judgement_desk_page import render_page
from src.api.presenters.judgement_desk_presenter import (
    to_created_response,
    to_question_detail_response,
    to_question_list_response,
)
from src.api.responses.common import problem_response
from src.api.schemas.judgement_desk import (
    JudgementCreatedResponse,
    JudgementCreateRequest,
    QuestionDetailResponse,
    QuestionListResponse,
)
from src.api.services.judgement_desk_service import JudgementDeskService

router = APIRouter(prefix="/judge", tags=["judgement-desk"], include_in_schema=False)


@router.get("", response_class=HTMLResponse)
def judgement_page(
    service: JudgementDeskService = Depends(get_judgement_desk_service),
) -> HTMLResponse:
    """판정 화면. 값 버튼은 활성 척도 선언에서 그린다."""
    return HTMLResponse(render_page(service.scale))


@router.get("/api/questions", response_model=QuestionListResponse)
def list_questions(
    service: JudgementDeskService = Depends(get_judgement_desk_service),
) -> QuestionListResponse:
    return to_question_list_response(service.scale, service.list_questions())


@router.get(
    "/api/questions/{question_id}",
    response_model=QuestionDetailResponse,
    responses=problem_response(404, "질문을 찾을 수 없다."),
)
def get_question(
    question_id: str,
    service: JudgementDeskService = Depends(get_judgement_desk_service),
) -> QuestionDetailResponse:
    return to_question_detail_response(service.scale, service.get_question(question_id))


@router.post(
    "/api/judgements",
    response_model=JudgementCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        **problem_response(404, "질문을 찾을 수 없다."),
        **problem_response(422, "척도 밖의 값, 빈 사유·판정자, 질문에 속하지 않는 항목."),
    },
)
def add_judgement(
    body: JudgementCreateRequest,
    service: JudgementDeskService = Depends(get_judgement_desk_service),
) -> JudgementCreatedResponse:
    state = service.add_judgement(
        question_id=body.question_id,
        item_id=body.item_id,
        value=body.value,
        rationale=body.rationale,
        judged_by=body.judged_by,
    )
    return to_created_response(body.question_id, body.item_id, state)
