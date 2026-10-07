"""
정제 배치가 만든 결과를 기존 `common_activities` 문서에 얹는 쓰기 전용 컴포넌트.

역할/범위: 수집 파이프라인이 만드는 필드(제목·기간·원본 링크 등)는 건드리지 않는다 —
`ActivityRepository.upsert_one()`과 완전히 별개 경로다. 대상은 항상 `opportunity_id`로 찾는다:
소스+원본ID로 언제든 재계산 가능한 안정 키라, 정제 배치가 (source, source_native_id) 조합이나
Mongo `_id`를 따로 들고 다니지 않아도 된다.

정제 단계(기본 정보 추출 / 카테고리 분류 / 자격조건 구조화 / 품질 판정)마다 결과 모양이 달라
메서드를 나눠 두고, 각자 자기 몫의 필드만 갱신한다. 대상 문서가 없으면(아직 수집 전 등) 각
메서드는 False를 반환하고 아무것도 쓰지 않는다.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime

from pymongo.collection import Collection

from src.core.types.persistence.common_activity import (
    ApplicationInfo,
    BenefitItem,
    EligibilityRule,
    OrganizationInfo,
)


class ActivityRefinementWriter:
    def __init__(self, collection: Collection, *, session=None):
        self._collection = collection
        self._session = session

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
    ) -> bool:
        """기본 정보 추출 결과(주관기관/지원정보/혜택/지역/태그/상태)를 얹는다."""
        result = self._collection.update_one(
            {"opportunity_id": opportunity_id},
            {
                "$set": {
                    "organization": dataclasses.asdict(organization) if organization else None,
                    "application": dataclasses.asdict(application) if application else None,
                    "benefits": [dataclasses.asdict(b) for b in benefits],
                    "regions": regions,
                    "tags": tags,
                    "status": status,
                    "refinement_confidence": confidence,
                    "refined_at": datetime.now(UTC),
                }
            },
            session=self._session,
        )
        return result.matched_count == 1

    def apply_category(self, opportunity_id: str, *, category: str, confidence: float) -> bool:
        """카테고리 재분류 결과를 얹는다 — `category` 자체를 덮어쓰고, 언제·얼마나 확신을 갖고
        분류했는지는 `category_confidence`/`category_classified_at`에 감사 기록으로 남긴다."""
        result = self._collection.update_one(
            {"opportunity_id": opportunity_id},
            {
                "$set": {
                    "category": category,
                    "category_confidence": confidence,
                    "category_classified_at": datetime.now(UTC),
                }
            },
            session=self._session,
        )
        return result.matched_count == 1

    def apply_eligibility_rule(
        self, opportunity_id: str, *, rule: EligibilityRule | None, confidence: float
    ) -> bool:
        """자격조건 구조화 결과를 얹는다. `rule`이 None이면(구조화할 자연어 서술 자체가 없었던
        경우) `eligibility_rule`을 명시적으로 null로 덮어쓴다 — 재정제 시 이전 결과가 stale하게
        남지 않도록."""
        result = self._collection.update_one(
            {"opportunity_id": opportunity_id},
            {
                "$set": {
                    "eligibility_rule": dataclasses.asdict(rule) if rule else None,
                    "eligibility_confidence": confidence,
                    "eligibility_classified_at": datetime.now(UTC),
                }
            },
            session=self._session,
        )
        return result.matched_count == 1

    def apply_refinement_version(
        self,
        opportunity_id: str,
        *,
        content_hash: str | None,
        version: int,
        pipeline_version: int | None,
    ) -> bool:
        """이 배치 실행이 정제에 쓴 원문 `content_hash`, 그 결과 버전, 그리고 **이번 정제를 수행한
        처리 파이프라인 버전**을 기록한다 — 위 세 메서드가 각자 자기 필드만 갱신하는 것과 별개로,
        "이번 정제 사이클이 끝났다"는 표시를 한 곳에서 한 번에 남긴다(하위 작업이 서로 다른 시점에
        끝나도 버전/해시는 일관되게 관리).

        `pipeline_version`을 함께 남기는 이유는 다음 배치의 스킵 판정이 그 값을 보기 때문이다 —
        `src/core/services/refinement/versioning.py`의 `should_skip_refinement()` 참고."""
        result = self._collection.update_one(
            {"opportunity_id": opportunity_id},
            {
                "$set": {
                    "refined_from_content_hash": content_hash,
                    "refinement_version": version,
                    "refined_by_pipeline_version": pipeline_version,
                }
            },
            session=self._session,
        )
        return result.matched_count == 1

    def apply_publish_status(
        self, opportunity_id: str, *, publish_status: str, quality_issues: list[str]
    ) -> bool:
        """품질 게이트(`src/core/services/refinement/quality_gate.py`)가 정제 직후 판정한 공개 상태와 판정
        사유를 얹는다.

        관리자가 수동으로 공개 상태를 바꾸는 경로는 이 메서드가 아니라
        `ActivityRepository.set_publish_status()`다 — 정제 배치는 `opportunity_id`로, 관리 화면은
        Mongo `_id`로 대상을 찾고, 관리자 조작은 `quality_issues`를 함께 덮어쓰지 않는다."""
        result = self._collection.update_one(
            {"opportunity_id": opportunity_id},
            {"$set": {"publish_status": publish_status, "quality_issues": quality_issues}},
            session=self._session,
        )
        return result.matched_count == 1
