"""
`/workbench` 라우터 — 팀이 함께 데이터를 보고 질문을 쓰고 정답을 매기는 작업대의 화면.

## 의도적으로 열려 있다

**이 라우터는 인증이 없다.** 주소를 아는 누구나 원장을 훑고, 뒤 단계에서는 질문과 정답집에 쓸
수 있다. 실수가 아니라 선택이다 — 지금 단계에서 권한 분리에 들이는 비용이 그 위험보다 크다고
판단했다(docs/evaluation-workbench-plan.md 3·9절이 그 대가까지 소유한다).

판단이 뒤집히면 바꿀 자리는 하나다: `src/api/workbench.py`의 `include_router` 줄에
`dependencies=`를 붙인다. 운영 API의 인증 구조를 그대로 재사용하는 일이고 이 파일은 고치지 않는다.

## 원장을 읽는 길을 여기서 다시 만들지 않는다

항목 목록·상세·원본 수집문서·버전 이력은 **이미 인증 없이 열린 운영 API 경로**다. 화면이 그것을
브라우저에서 직접 부른다 — 같은 도메인 아래이고, nginx가 `/workbench/`만 이 앱으로 넘긴다.
필터·쪽 넘기기·판별 유니온 응답을 작업대에 복제하면 **같은 사실이 두 곳에 생기고 한쪽만
고쳐진다.** 작업대가 자기 경로로 내놓는 것은 운영 API에서 **운영자 전용인 것**(수집 현황)과
이후 단계의 질문·후보·판정뿐이다.

원장에 **쓰지 않는다.** 그 사실은 쓰기를 기록하는 시험이 지킨다(`tests/unit/test_workbench.py`).
"""

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from fastapi.responses import HTMLResponse

from src.api.deps import (
    get_metric_round_repository,
    get_orchestrator,
    get_variant_round_repository,
    get_workbench_grid_service,
    get_workbench_service,
)
from src.api.presenters.metric_round_presenter import to_metric_round_list
from src.api.presenters.variant_round_presenter import to_variant_round_list
from src.api.presenters.workbench_authoring_presenter import (
    to_overview_response,
    to_proposal_response,
    to_question_created_response,
    to_question_detail_response,
    to_question_list_response,
)
from src.api.presenters.workbench_grid_presenter import (
    to_grid_import,
    to_label_grid,
    to_label_row,
    to_question_grid,
    to_question_row,
)
from src.api.presenters.workbench_page import render_page
from src.api.presenters.workbench_presenter import to_workbench_health_response
from src.api.presenters.workbench_runs_presenter import to_run_triggered, to_runnable_list
from src.api.responses.common import problem_response
from src.api.responses.spreadsheet import SpreadsheetResponse
from src.api.schemas.workbench import (
    GridConfirmRequest,
    GridEditRequest,
    GridImportResponse,
    LabelEditRequest,
    LabelGridResponse,
    LabelGridRow,
    MetricRoundListResponse,
    QuestionGridResponse,
    QuestionGridRow,
    RunnableDagListResponse,
    RunTriggeredResponse,
    RunTriggerRequest,
    VariantRoundListResponse,
    WorkbenchHealthResponse,
)
from src.api.schemas.workbench_authoring import (
    CandidateAddRequest,
    IntentAmendRequest,
    JudgementRequest,
    OverviewResponse,
    ProposalResponse,
    QuestionActorRequest,
    QuestionCreatedResponse,
    QuestionCreateRequest,
    QuestionDetailResponse,
    QuestionListResponse,
    QuestionRetireRequest,
    QuestionRewriteRequest,
)
from src.api.services.workbench_grid_service import WorkbenchGridService
from src.api.services.workbench_service import WorkbenchService
from src.core.services.evaluation.runs import (
    RUNNABLE,
    OrchestratorUnavailable,
    RunNotAllowed,
    allowed,
    clean_conf,
)
from src.shared.config.containers import CONTAINERS

_CONTAINER = next(container for container in CONTAINERS if container.app == "src.api.workbench:app")
_PREFIX = (_CONTAINER.public_path or "/workbench").rstrip("/")

router = APIRouter(prefix=_PREFIX, tags=["workbench"], include_in_schema=False)


@router.get("", response_class=HTMLResponse)
def workbench_page() -> HTMLResponse:
    """작업대 화면 한 장. 데이터는 브라우저가 공개 경로에서 가져온다(머리말 참고)."""
    return HTMLResponse(render_page(prefix=_PREFIX))


@router.get("/health", response_model=WorkbenchHealthResponse)
def workbench_health() -> WorkbenchHealthResponse:
    """컨테이너가 살아 있는가. 배포 검증과 상시 검증이 컨테이너마다 두드린다."""
    return to_workbench_health_response("workbench")


#: 거절의 모양. 규칙이 거절한 이유를 사람이 읽을 수 있게 돌려준다 — 화면이 그 글을 그대로 보인다.
REJECTED = problem_response(status.HTTP_400_BAD_REQUEST, "요청을 받을 수 없다")


@router.get("/api/overview", response_model=OverviewResponse)
def overview(
    viewer: str = Query(default="", max_length=100, description="보는 사람(자기 신고)"),
    service: WorkbenchService = Depends(get_workbench_service),
) -> OverviewResponse:
    """첫 화면의 진행도 — 목표 대비 어디까지 왔고 무엇이 남았는가."""
    return to_overview_response(service.overview(viewer=viewer))


@router.get("/api/variant-rounds", response_model=VariantRoundListResponse)
def list_variant_rounds(
    limit: int = Query(default=20, ge=1, le=100, description="새것부터 이만큼"),
    repository=Depends(get_variant_round_repository),
) -> VariantRoundListResponse:
    """조합 시험 회차 목록 — 새것부터.

    여기서 돌리지는 않는다. 회차는 오케스트레이터가 깨우고(호출이 비용이라 사람이 누른다), 이
    화면은 **쌓인 것을 견주는** 자리다. 돌리는 길까지 화면에 두면 "눌렀는데 돈이 나가는" 버튼이
    인증 없는 앱에 생긴다.
    """
    return to_variant_round_list(repository.recent(limit))


@router.get("/api/metric-rounds", response_model=MetricRoundListResponse)
def list_metric_rounds(
    limit: int = Query(default=20, ge=1, le=100, description="새것부터 이만큼"),
    pipeline: str = Query(default="", description="파이프라인 이름. 비우면 전부"),
    repository=Depends(get_metric_round_repository),
) -> MetricRoundListResponse:
    """판정 회차 목록 — 새것부터. 티켓이 요구한 지표 세 축이 여기서 보인다.

    여기서 돌리지는 않는다. 그 이유는 조합 회차 목록과 같다 — 회차는 공급자 호출이 비용이고,
    돌리는 길을 인증 없는 화면에 두면 "눌렀는데 돈이 나가는" 버튼이 생긴다.

    **판정에 쓰인 지표와 지표판에만 오른 지표를 가려 돌려준다.** 가리지 않으면 사람이 임계를
    보고 그 지표가 회차를 막는다고 읽는다 — 기계가 만든 라벨에서 나온 지표는 지금 아무것도
    막지 않는다.
    """
    return to_metric_round_list(repository.recent(limit, pipeline=pipeline.strip()))


@router.get("/api/grid/export.xlsx", response_class=SpreadsheetResponse)
def export_grid(
    service: WorkbenchGridService = Depends(get_workbench_grid_service),
) -> SpreadsheetResponse:
    """골든셋을 엑셀 **두 장**(질문·라벨)으로 내려받는다.

    사람이 손에 익은 도구에서 고치고 되올리는 것이 이 체계의 확인 수단이다 — 행이 수백 개일 때
    화면에서 한 셀씩 고치는 것보다 빠르고, 그 속도가 전수 확인이 불가능한 규모를 다루는 방법이다.
    """
    return SpreadsheetResponse(service.export(), filename="golden-set.xlsx")


@router.post("/api/grid/import", response_model=GridImportResponse, responses=REJECTED)
async def import_grid(
    by: str = Form(min_length=1, max_length=100, description="올린 사람(자기 신고)"),
    scope: str = Form(default="questions", description="questions 또는 labels"),
    then_run: str = Form(
        default="",
        description="되읽은 뒤 이어서 깨울 회차. 비우면 깨우지 않는다",
    ),
    upload: UploadFile = File(description="내려받은 엑셀을 고쳐서 올린다"),
    service: WorkbenchGridService = Depends(get_workbench_grid_service),
    orchestrator=Depends(get_orchestrator),
) -> GridImportResponse:
    """고친 엑셀을 되읽어 반영한다.

    **바뀌지 않은 행도 확인으로 적는다.** 그 행을 내보내고 다시 올린 사람은 그것을 **본
    사람**이고, 그 사실이 진도의 분자다 — 바뀐 것만 세면 "전부 맞아서 고칠 것이 없었던" 날의
    확인이 0으로 남는다.

    크기·행 상한은 도메인이 갖는다(`golden_grid.check_import_size`). 인증이 없는 입구라
    상한이 없으면 큰 파일 하나가 같은 기계의 운영 조회까지 멈춘다.
    """
    data = await upload.read()
    applied = (
        service.import_labels(data, by=by)
        if scope.strip() == "labels"
        else service.import_questions(data, by=by)
    )
    # **되읽기가 끝난 뒤에 깨운다.** 먼저 깨우면 그 회차가 고치기 전의 골든셋으로 돌고, 사람은
    # 고친 것으로 잰 숫자라고 믿는다.
    dag_id = then_run.strip()
    if not dag_id:
        return to_grid_import(applied, scope=scope.strip() or "questions")
    try:
        if orchestrator is None:
            raise OrchestratorUnavailable(
                "오케스트레이터 주소나 자격증명이 설정에 없습니다 — 그 화면에서 직접 누르십시오"
            )
        run_id = orchestrator.trigger(allowed(dag_id).dag_id, clean_conf(dag_id, {}))
    except (OrchestratorUnavailable, RunNotAllowed) as problem:
        # **되읽기 실패로 올리지 않는다.** 행은 이미 들어갔고, 실패로 돌려주면 사람이 같은
        # 파일을 다시 올려 행마다 저장소에 다시 쓴다.
        return to_grid_import(
            applied, scope=scope.strip() or "questions", trigger_problem=str(problem)
        )
    return to_grid_import(
        applied,
        scope=scope.strip() or "questions",
        triggered_dag=dag_id,
        triggered_run=run_id,
    )


# ---------------------------------------------------------------------------
# 회차 깨우기 — 작업대에서 실험을 돌리고 결과를 같은 화면에서 본다
#
# **평가 회차만** 깨울 수 있다(`runs.RUNNABLE`). 이 화면에는 인증이 없어서 어느 회차든 깨울 수
# 있게 두면 주소를 아는 누구나 전수 재색인과 수집을 돌릴 수 있고, 그것은 이 화면이 하기로 한
# 일이 아니다.
# ---------------------------------------------------------------------------


@router.get("/api/runs", response_model=RunnableDagListResponse)
def runnable_dags(
    orchestrator=Depends(get_orchestrator),
) -> RunnableDagListResponse:
    """깨울 수 있는 회차와, 지금 깨울 수 있는 상태인가.

    끼우지 못했어도 **목록은 돌려준다** — 무엇을 돌릴 수 있는지는 설정과 무관한 사실이고,
    목록까지 감추면 사람이 오케스트레이터 화면에서 무엇을 찾아야 하는지 모른다.
    """
    return to_runnable_list(
        RUNNABLE,
        available=orchestrator is not None,
        reason=""
        if orchestrator is not None
        else "오케스트레이터 주소나 자격증명이 설정에 없다 — 그 화면에서 직접 누른다",
    )


@router.post(
    "/api/runs",
    response_model=RunTriggeredResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses=REJECTED,
)
def trigger_run(
    body: RunTriggerRequest,
    orchestrator=Depends(get_orchestrator),
) -> RunTriggeredResponse:
    """회차 하나를 깨운다.

    선언에 없는 값은 **버린다**(`runs.clean_conf`). 실제로 넘긴 값을 그대로 돌려주는 이유:
    돌려주지 않으면 사람이 한도를 줄여 돌렸다고 믿는데 그 열이 버려진 상태를 알 수 없고,
    공급자 호출이 비용인 회차에서 그 오해는 바로 돈이다.
    """
    if orchestrator is None:
        raise OrchestratorUnavailable(
            "오케스트레이터 주소나 자격증명이 설정에 없습니다 — 그 화면에서 직접 누르십시오"
        )
    conf = clean_conf(body.dag_id, dict(body.conf))
    run_id = orchestrator.trigger(allowed(body.dag_id).dag_id, conf)
    return to_run_triggered(body.dag_id, run_id, conf)


# ---------------------------------------------------------------------------
# 골든셋 표 — 사람이 행을 보고 **직접 고치는** 자리
#
# 생성 파이프라인의 목적이 전수 확인이 불가능한 규모를 다루는 것이라, 사람이 할 일은 적합 여부를
# 처음부터 매기는 것이 아니라 틀린 행을 보고 고치는 것이다. 그래서 필요한 열은 "적합 여부"가
# 아니라 **"사람이 이 행을 보았는가"**이고, 고치는 것 자체가 확인으로 세어진다.
# ---------------------------------------------------------------------------


@router.get("/api/grid/questions", response_model=QuestionGridResponse)
def question_grid(
    service: WorkbenchGridService = Depends(get_workbench_grid_service),
) -> QuestionGridResponse:
    """질문 표. 폐기된 질문도 보인다 — 숨기면 사람이 같은 질문을 다시 쓴다."""
    return to_question_grid(service.questions_grid())


@router.get("/api/grid/labels", response_model=LabelGridResponse)
def label_grid(
    question_id: str = Query(default="", max_length=200, description="질문 하나만. 비우면 전부"),
    service: WorkbenchGridService = Depends(get_workbench_grid_service),
) -> LabelGridResponse:
    """라벨 표 — 질문 하나 x 공고 하나."""
    return to_label_grid(service.labels_grid(question_id=question_id.strip()))


@router.patch(
    "/api/grid/questions/{question_id}",
    response_model=QuestionGridRow,
    responses=REJECTED,
)
def edit_question_row(
    question_id: str,
    body: GridEditRequest,
    service: WorkbenchGridService = Depends(get_workbench_grid_service),
) -> QuestionGridRow:
    """질문 행 하나를 고친다. 고친 사람을 **확인한 사람으로** 적는다."""
    return to_question_row(service.edit_question(question_id, dict(body.changes), by=body.by))


@router.post(
    "/api/grid/questions/{question_id}/confirm",
    response_model=QuestionGridRow,
    responses=REJECTED,
)
def confirm_question_row(
    question_id: str,
    body: GridConfirmRequest,
    service: WorkbenchGridService = Depends(get_workbench_grid_service),
) -> QuestionGridRow:
    """고칠 것이 없다 — 보았다는 사실만 적는다."""
    return to_question_row(service.confirm_question(question_id, by=body.by))


@router.patch("/api/grid/labels", response_model=LabelGridRow, responses=REJECTED)
def edit_label_row(
    body: LabelEditRequest,
    service: WorkbenchGridService = Depends(get_workbench_grid_service),
) -> LabelGridRow:
    """라벨 행 하나를 고친다. 고치면 출처가 사람이 되어 다음 생성 회차가 덮지 않는다."""
    return to_label_row(
        service.edit_label(body.question_id, body.item_id, dict(body.changes), by=body.by)
    )


@router.get("/api/questions", response_model=QuestionListResponse)
def list_questions(
    viewer: str = Query(default="", max_length=100),
    service: WorkbenchService = Depends(get_workbench_service),
) -> QuestionListResponse:
    """질문 전부. 폐기된 것도 보인다 — 왜 버렸는지 되짚을 수 있어야 한다."""
    return to_question_list_response(service.list_questions(viewer=viewer))


@router.post(
    "/api/questions",
    response_model=QuestionCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    responses=REJECTED,
)
def create_question(
    body: QuestionCreateRequest,
    service: WorkbenchService = Depends(get_workbench_service),
) -> QuestionCreatedResponse:
    """초안을 만든다. 올리는 일은 **다른 사람**이 한다."""
    return to_question_created_response(
        service.create_question(
            text=body.text,
            intent=body.intent,
            author=body.author,
            gating=body.gating,
            expects_empty=body.expects_empty,
        )
    )


@router.post(
    "/api/questions/{question_id}/promote",
    response_model=QuestionCreatedResponse,
    responses=REJECTED,
)
def promote_question(
    question_id: str,
    body: QuestionActorRequest,
    service: WorkbenchService = Depends(get_workbench_service),
) -> QuestionCreatedResponse:
    """초안을 품질로 올린다. 작성자는 자기 질문을 올릴 수 없다."""
    return to_question_created_response(service.promote_question(question_id, by=body.by))


@router.post(
    "/api/questions/{question_id}/retire",
    response_model=QuestionCreatedResponse,
    responses=REJECTED,
)
def retire_question(
    question_id: str,
    body: QuestionRetireRequest,
    service: WorkbenchService = Depends(get_workbench_service),
) -> QuestionCreatedResponse:
    """질문을 버린다. 사유가 필수다 — 판정은 지우지 않고 지표에서만 빠진다."""
    return to_question_created_response(
        service.retire_question(question_id, by=body.by, reason=body.reason)
    )


@router.post(
    "/api/questions/{question_id}/intent",
    response_model=QuestionCreatedResponse,
    responses=REJECTED,
)
def amend_intent(
    question_id: str,
    body: IntentAmendRequest,
    service: WorkbenchService = Depends(get_workbench_service),
) -> QuestionCreatedResponse:
    """의도만 고친다. 올라간 질문에도 쓸 수 있다 — 문구는 그대로다."""
    return to_question_created_response(
        service.amend_intent(question_id, by=body.by, intent=body.intent)
    )


@router.post(
    "/api/questions/{question_id}/rewrite",
    response_model=QuestionCreatedResponse,
    responses=REJECTED,
)
def rewrite_question(
    question_id: str,
    body: QuestionRewriteRequest,
    service: WorkbenchService = Depends(get_workbench_service),
) -> QuestionCreatedResponse:
    """초안의 문구와 의도를 고친다. 올라간 질문은 고치지 못한다."""
    return to_question_created_response(
        service.rewrite_question(question_id, by=body.by, text=body.text, intent=body.intent)
    )


@router.get(
    "/api/questions/{question_id}",
    response_model=QuestionDetailResponse,
    responses=REJECTED,
)
def question_detail(
    question_id: str,
    service: WorkbenchService = Depends(get_workbench_service),
) -> QuestionDetailResponse:
    """질문 하나와 그 후보들의 상태. 값 버튼은 척도 선언에서 온다."""
    return to_question_detail_response(service.question_detail(question_id), service.scale)


@router.post(
    "/api/questions/{question_id}/propose",
    response_model=ProposalResponse,
    responses=REJECTED,
)
def propose_candidates(
    question_id: str,
    service: WorkbenchService = Depends(get_workbench_service),
) -> ProposalResponse:
    """질문의 낱말로 **원본 원장**을 훑어 후보를 담는다(색인이 아니다)."""
    return to_proposal_response(service.propose_candidates(question_id))


@router.post(
    "/api/questions/{question_id}/candidates",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=REJECTED,
)
def add_candidate(
    question_id: str,
    body: CandidateAddRequest,
    service: WorkbenchService = Depends(get_workbench_service),
) -> None:
    """사람이 데이터를 보다가 담는다 — 기계가 못 찾는 정답이 들어오는 유일한 길이다."""
    service.add_candidate(
        question_id,
        item_id=body.item_id,
        title=body.title,
        source=body.source,
        by=body.by,
    )


@router.post(
    "/api/questions/{question_id}/judgements",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=REJECTED,
)
def judge(
    question_id: str,
    body: JudgementRequest,
    service: WorkbenchService = Depends(get_workbench_service),
) -> None:
    """후보 하나에 값과 사유를 매긴다. 덮어쓰지 않는다 — 갈리면 충돌로 남는다."""
    service.judge(
        question_id,
        item_id=body.item_id,
        value=body.value,
        rationale=body.rationale,
        judged_by=body.judged_by,
    )
