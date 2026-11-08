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
