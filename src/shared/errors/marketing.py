"""마케팅 발행 도중의 실패.

요청 경로 밖(회차)에서만 난다 — 올리는 쪽이 잡아 사유 글로 바꾸고, 회차는 그 플랫폼을 실패로
적은 뒤 다음 플랫폼으로 넘어간다.
"""

from __future__ import annotations

from src.shared.errors.base import ServiceUnavailableError


class MarketingContainerNotReadyError(ServiceUnavailableError):
    """플랫폼이 담은 글·그림을 정해진 횟수 안에 준비하지 못했다(또는 식별자를 돌려주지 않았다)."""

    code = "MARKETING_CONTAINER_NOT_READY"
