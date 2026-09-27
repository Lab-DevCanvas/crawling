"""
ActivityRefinementRepositoryPort — 정제 배치(`src/core/services/refinement/refinement_runner.py`)가 실제로
호출하는 공통 활동 저장소 메서드의 추상 인터페이스. `src/core/ports/activity_repository.py`와
동일한 목적/설계 근거(`docs/architecture.md` 참고).

`ActivityRepositoryPort`(서비스 계층용)와 별도로 두는 이유: 두 경로가 같은 구체 클래스를 쓰지만
호출하는 메서드 집합이 전혀 다르다 — 조회 위주인 API 서비스와 달리 정제 배치는 정제 결과 쓰기
(`apply_*`)와 중복 병합을 쓴다. "Port는 각 호출자가 실제로 쓰는 메서드만 담는다"는 원칙을
그대로 적용해 역할별로 나눈다.
"""

from typing import Protocol

from src.core.types.persistence.common_activity import (
    ApplicationInfo,
    BenefitItem,
    CommonActivity,
    EligibilityRule,
    OrganizationInfo,
)


class ActivityRefinementRepositoryPort(Protocol):
    def find_many_typed(
        self,
        *,
        include_unpublished: bool = False,
        limit: int = 50,
    ) -> tuple[list[CommonActivity], int]: ...

    def apply_refinement(
        self,
        opportunity_id: str,
        *,
        organization: OrganizationInfo | None,
        application: ApplicationInfo | None,
        benefits: list[BenefitItem],
        regions: list[str],
        tags: list[str],
        status: str | None,
        confidence: float,
    ) -> bool: ...

    def apply_category(self, opportunity_id: str, *, category: str, confidence: float) -> bool: ...

    def apply_eligibility_rule(
        self, opportunity_id: str, *, rule: EligibilityRule | None, confidence: float
    ) -> bool: ...

    def apply_refinement_version(
        self,
        opportunity_id: str,
        *,
        content_hash: str | None,
        version: int,
        pipeline_version: int | None,
    ) -> bool: ...

    def apply_publish_status(
        self, opportunity_id: str, *, publish_status: str, quality_issues: list[str]
    ) -> bool: ...

    def merge_documents(
        self, primary_opportunity_id: str, duplicate_opportunity_id: str, *, confidence: float
    ) -> bool: ...
