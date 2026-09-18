"""
`/health` 응답 스키마.

역할/범위: 서버가 살아 있는지와 어떤 실행 환경으로 떠 있는지를 알리는 최소 응답만 정의한다.
배포 검증(`scripts/verify_deployment.py`)과 상시 감시 워크플로가 이 엔드포인트를 호출한다.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """서버 생존 확인 응답."""

    status: str = Field(description="서버가 요청을 처리할 수 있으면 `ok`.")
    env: str = Field(description="실행 환경 이름(`API_ENV` 설정값).")
