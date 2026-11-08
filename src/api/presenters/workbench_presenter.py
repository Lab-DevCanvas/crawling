"""작업대 응답 조립.

역할/범위: 서비스 결과를 응답 모델로 옮기는 순수 함수만 둔다. 라우터가 모델을 직접 만들지
않는 이유는 그것이 이 저장소의 규칙이고(`scripts/checks/router_rules.py`), 규칙의 근거는 응답
모양이 바뀔 때 고칠 자리가 한 곳이어야 한다는 것이다.
"""

from src.api.schemas.workbench import WorkbenchHealthResponse


def to_workbench_health_response(app: str) -> WorkbenchHealthResponse:
    """컨테이너가 살아 있다는 답. 어느 앱이 답했는지 함께 적는다 — 한 기계에 앱이 둘이다."""
    return WorkbenchHealthResponse(status="ok", app=app)
