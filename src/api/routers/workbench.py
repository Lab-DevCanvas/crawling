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

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from src.api.presenters.workbench_page import render_page
from src.api.presenters.workbench_presenter import to_workbench_health_response
from src.api.schemas.workbench import WorkbenchHealthResponse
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
