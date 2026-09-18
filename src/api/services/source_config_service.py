"""
SourceConfigService — `/source-configs` 소스 운영 관리 API의 비즈니스 로직 계층.

역할/범위: REQ-F-001의 처리 규칙("collection_type은 4개 중 하나만", "policy_status가 APPROVED가
아니면 enabled=true로 못 바꾼다")을 여기서 검증한다 — 라우터는 HTTP 계약만, repository는 순수
CRUD만 담당하고 이 규칙들은 그 사이(서비스 계층)에 둔다(docs/layer-responsibilities.md 원칙).
"""

from src.api.errors import ConflictError, NotFoundError, UnprocessableEntityError
from src.core.ports.source_config_repository import SourceConfigRepositoryPort
from src.core.types.persistence.source_config import COLLECTION_TYPES, POLICY_STATUSES


class SourceConfigNotFoundError(NotFoundError):
    def __init__(self, source_id: str):
        self.source_id = source_id
        super().__init__(f"source config not found: {source_id}")


class InvalidCollectionTypeError(UnprocessableEntityError):
    def __init__(self, collection_type: str):
        self.collection_type = collection_type
        super().__init__(f"collection_type은 {COLLECTION_TYPES} 중 하나여야 함: {collection_type!r}")


class InvalidPolicyStatusError(UnprocessableEntityError):
    def __init__(self, policy_status: str):
        self.policy_status = policy_status
        super().__init__(f"policy_status는 {POLICY_STATUSES} 중 하나여야 함: {policy_status!r}")


class PolicyNotApprovedError(ConflictError):
    """REQ-F-001 처리 규칙 3) — policy_status가 APPROVED가 아니면 enabled=true로 바꿀 수 없다."""

    def __init__(self, source_id: str, policy_status: str):
        self.source_id = source_id
        self.policy_status = policy_status
        super().__init__(
            f"'{source_id}'는 policy_status가 {policy_status!r}라 활성화할 수 없음 — APPROVED여야 함"
        )


class SourceConfigService:
    def __init__(self, repository: SourceConfigRepositoryPort):
        self._repository = repository

    def list_sources(self) -> list[dict]:
        return self._repository.find_many()

    def get_source(self, source_id: str) -> dict:
        doc = self._repository.find_by_id(source_id)
        if doc is None:
            raise SourceConfigNotFoundError(source_id)
        return doc

    def upsert_source(self, source_id: str, fields: dict) -> dict:
        """등록·수정 — REQ-F-001 예외 처리("필수 URL·수집방식·주기가 없으면 저장을 거부") 중
        collection_type 값 검증은 여기서, 필수값 자체는 pydantic(SourceConfigCreate)이 이미
        막는다."""
        collection_type = fields.get("collection_type")
        if collection_type not in COLLECTION_TYPES:
            raise InvalidCollectionTypeError(str(collection_type))
        return self._repository.upsert(source_id, fields)

    def update_policy_status(self, source_id: str, policy_status: str) -> dict:
        if policy_status not in POLICY_STATUSES:
            raise InvalidPolicyStatusError(policy_status)
        doc = self._repository.set_policy_status(source_id, policy_status)
        if doc is None:
            raise SourceConfigNotFoundError(source_id)
        return doc

    def activate(self, source_id: str) -> dict:
        """enabled=true로 전환 — REQ-F-001 처리 규칙 3): policy_status가 APPROVED일 때만 허용."""
        current = self._repository.find_by_id(source_id)
        if current is None:
            raise SourceConfigNotFoundError(source_id)
        if current.get("policy_status") != "APPROVED":
            raise PolicyNotApprovedError(source_id, current.get("policy_status", "PENDING"))
        doc = self._repository.set_enabled(source_id, True)
        assert doc is not None
        return doc

    def deactivate(self, source_id: str) -> dict:
        """enabled=false로 전환 — 정책 상태와 무관하게 언제든 비활성화는 허용한다(위험 완화가
        목적인 방향의 전환이므로 승인 상태를 요구할 이유가 없음)."""
        doc = self._repository.set_enabled(source_id, False)
        if doc is None:
            raise SourceConfigNotFoundError(source_id)
        return doc
