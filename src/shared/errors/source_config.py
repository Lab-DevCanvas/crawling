"""
소스 운영 설정(`source_configs` 컬렉션) 도메인 예외 — `SourceConfigService`
(`src/api/services/source_config_service.py`)가 던진다.

허용 값 목록(`COLLECTION_TYPES`/`POLICY_STATUSES`)은 이 파일이 import하지 않고 호출부가 인자로
넘긴다 — 허용 값은 `src/core/types/persistence/source_config.py`가 소유하는 도메인 데이터이고,
`src/shared/`는 `src/core/`에 의존하지 않기 때문이다(의존 방향은 core → shared 한 방향).
"""

from collections.abc import Sequence

from src.shared.errors.base import ConflictError, NotFoundError, UnprocessableEntityError


class SourceConfigNotFoundError(NotFoundError):
    """해당 `source_id`의 소스 설정 문서가 없을 때."""

    def __init__(self, source_id: str):
        self.source_id = source_id
        super().__init__(f"source config not found: {source_id}")


class InvalidCollectionTypeError(UnprocessableEntityError):
    """`collection_type`이 허용된 수집 방식 목록 밖일 때."""

    def __init__(self, collection_type: str, allowed: Sequence[str]):
        self.collection_type = collection_type
        self.allowed = allowed
        super().__init__(f"collection_type은 {allowed} 중 하나여야 함: {collection_type!r}")


class InvalidPolicyStatusError(UnprocessableEntityError):
    """`policy_status`가 허용된 정책 확인 상태 목록 밖일 때."""

    def __init__(self, policy_status: str, allowed: Sequence[str]):
        self.policy_status = policy_status
        self.allowed = allowed
        super().__init__(f"policy_status는 {allowed} 중 하나여야 함: {policy_status!r}")


class PolicyNotApprovedError(ConflictError):
    """`policy_status`가 APPROVED가 아닌 소스를 `enabled=true`로 바꾸려 할 때."""

    def __init__(self, source_id: str, policy_status: str):
        self.source_id = source_id
        self.policy_status = policy_status
        super().__init__(
            f"'{source_id}'는 policy_status가 {policy_status!r}라 활성화할 수 없음 — APPROVED여야 함"
        )
