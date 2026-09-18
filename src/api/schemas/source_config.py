"""
`/source-configs` 소스 운영 관리 API의 Pydantic 스키마.

역할/범위: 요청/응답 바디의 유효성 검사·직렬화만 담당한다. 문서 구조 자체의 유일 진실은
`src/core/types/persistence/source_config.py`의 `SourceConfig` dataclass다 — 필드를 추가/삭제할 때는
두 파일을 같은 작업에서 함께 고친다(ActivityBase/CommonActivity와 동일한 관례,
tests/unit/test_source_config_dto.py가 필드명 집합 정합성을 자동 검증한다).
"""

from datetime import datetime

from pydantic import BaseModel, Field

from src.core.types.persistence.source_config import COLLECTION_TYPES, POLICY_STATUSES


class SourceConfigCreate(BaseModel):
    """PUT 요청 바디 — 등록·수정 공통. `policy_status`/`enabled`는 여기 없다: 별도 승인/활성화
    엔드포인트로만 바꿀 수 있다(REQ-F-001 "정책 확인 상태가 APPROVED가 아니면 enabled=true로
    변경하지 못한다" 규칙을 API 계약 수준에서 강제하기 위함 — 이 바디로는 우회할 방법이 없다)."""

    name: str = Field(..., description="운영자 표시명")
    collection_type: str = Field(..., description=f"{' | '.join(COLLECTION_TYPES)} 중 하나")
    base_url: str = Field(..., description="공식 출처 URL")
    schedule: str = Field(..., description="소스별 갱신주기 설명(예: '0 3,9 * * *')")
    rate_limit: float = Field(..., gt=0, description="초당 최대 요청 수")


class SourceConfigRead(BaseModel):
    source_id: str = Field(..., description="변경되지 않는 소스 고유 ID")
    name: str
    collection_type: str
    base_url: str
    schedule: str
    rate_limit: float
    policy_status: str = Field(..., description=f"{' | '.join(POLICY_STATUSES)} 중 하나")
    enabled: bool = Field(..., description="true면 크롤링 대상(crawl_runner가 실행 직전 확인)")
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class SourceConfigListResponse(BaseModel):
    items: list[SourceConfigRead]


class PolicyStatusUpdate(BaseModel):
    policy_status: str = Field(..., description=f"{' | '.join(POLICY_STATUSES)} 중 하나로 변경")
