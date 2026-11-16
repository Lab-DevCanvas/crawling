"""
`/health` 라우터 — 서버 생존 확인 API.

역할/범위: 배포된 서버가 요청을 받을 수 있는 상태인지 확인하는 엔드포인트 하나만 제공한다.
데이터베이스나 외부 API를 건드리지 않으므로, 저장소 연결이 끊겨도 프로세스가 살아 있으면
성공으로 응답한다 — 데이터 신선도 검증은 `scripts/verify_deployment.py`가 별도로 한다.
"""

from __future__ import annotations

from fastapi import APIRouter
from starlette.requests import Request

from src.api.presenters.meta_presenter import to_health_response
from src.api.schemas.meta import HealthResponse
from src.shared.config import get_settings
from src.shared.errors.ai_search import SearchVariantSetupError

router = APIRouter(tags=["meta"])


@router.get("/health", response_model=HealthResponse)
def health(request: Request) -> HealthResponse:
    """서버가 요청을 처리할 수 있는 상태인지와 실행 환경 이름을 반환한다.

    **검색 조합을 조립할 수 없으면 실패한다.** 그 확인은 기동 때 한 번 돌고 결과만 여기서 읽는다
    (이 경로는 여전히 데이터베이스·외부 API를 건드리지 않는다). 이 자리에서 실패시키는 이유:
    배포 판정이 health를 보기 때문이다 — 설정이 깨진 배포가 "성공"으로 남으면 아무도 모른다.
    프로세스를 죽이지 않는 이유는 그 반대쪽이다(`src/api/main.py`의 수명 훅 주석).
    """
    error = getattr(request.app.state, "search_variant_error", None)
    if error:
        raise SearchVariantSetupError(error)
    return to_health_response(get_settings().api_env)
