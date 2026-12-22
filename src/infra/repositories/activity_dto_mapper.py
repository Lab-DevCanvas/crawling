"""
`common_activities` Mongo 문서(dict) → `CommonActivity` dataclass 변환.

역할/범위: 저장된 dict에서 `CommonActivity`가 기대하는 필드만 뽑아 채운다(문서에 없는 필드는
None, 여분 필드는 무시). 중첩 dataclass(organization/application/benefits/eligibility_rule)
복원도 여기서 한다 — 조회 경로가 여럿이어도 "문서를 DTO로 읽는 규칙"은 이 파일 하나뿐이다.

쿼리 조립은 `activity_query_builder.py`, 조회 실행은 `activity_search_repository.py`가 맡는다.
"""

from __future__ import annotations

from dataclasses import fields as dataclass_fields

from src.core.services.refinement.quality_gate import PUBLISHED
from src.core.types.persistence.common_activity import (
    ApplicationInfo,
    BenefitItem,
    CollectedContent,
    CollectedFact,
    CommonActivity,
    CrossSourceRef,
    EligibilityCondition,
    EligibilityRule,
    EligibilityRuleGroup,
    OrganizationInfo,
)
from src.core.types.persistence.schema_versions import (
    CURRENT_PROCESSING_VERSION,
    CURRENT_SCHEMA_VERSION,
)

# 일반 규칙(doc.get())으로는 복원할 수 없는 필드들 — 리스트 계열은 문서에 키가 아예 없을 때
# None이 아니라 빈 리스트로 채워야 dataclass의 default_factory=list와 실제 동작이 일치한다
# (kwargs에 None을 명시적으로 넘기면 default_factory가 적용되지 않으므로). organization/
# application/benefits/eligibility_rule은 중첩 dataclass로도 감싸야 하고, 기본값이 None이 아닌
# 필드(refinement_version/publish_status/schema_version/processing_version)는 doc.get()의 None
# 결과를 그대로 쓰면 안 된다.
_SPECIAL_FIELDS = frozenset(
    {
        "collected_content",
        "organization",
        "application",
        "benefits",
        "also_available_on",
        "regions",
        "sub_categories",
        "tags",
        "eligibility_rule",
        "refinement_version",
        "quality_issues",
        "publish_status",
        "schema_version",
        "processing_version",
    }
)


def _eligibility_rule_from_doc(rule_doc: dict | None) -> EligibilityRule | None:
    if not rule_doc:
        return None
    groups = [
        EligibilityRuleGroup(
            conditions=[EligibilityCondition(**c) for c in group.get("conditions", [])]
        )
        for group in rule_doc.get("groups", [])
    ]
    return EligibilityRule(groups=groups, manual_checks=list(rule_doc.get("manual_checks", [])))


def to_dto(doc: dict) -> CommonActivity:
    """문서 하나를 `CommonActivity`로 복원한다.

    `schema_version`/`processing_version`이 비어 있는(이 필드가 생기기 전에 저장된) 문서는
    현재 버전 상수로 채운다 — 리터럴을 쓰면 버전을 올렸을 때 읽기 경로만 옛 값에 멈춰 있게 되므로
    `src/core/types/persistence/schema_versions.py`의 상수를 그대로 참조한다(쓰기 경로인
    `ActivityRepository.upsert_one()`과 같은 출처).
    """
    kwargs = {
        f.name: doc.get(f.name)
        for f in dataclass_fields(CommonActivity)
        if f.name not in _SPECIAL_FIELDS
    }
    kwargs["also_available_on"] = [
        CrossSourceRef(**ref) for ref in (doc.get("also_available_on") or [])
    ]
    content = doc.get("collected_content")
    kwargs["collected_content"] = (
        CollectedContent(
            description=content.get("description"),
            activity_regions=list(content.get("activity_regions") or []),
            activity_mode=content.get("activity_mode"),
            facts=[CollectedFact(**fact) for fact in content.get("facts", [])],
        )
        if content
        else None
    )
    organization = doc.get("organization")
    kwargs["organization"] = OrganizationInfo(**organization) if organization else None
    application = doc.get("application")
    kwargs["application"] = ApplicationInfo(**application) if application else None
    kwargs["benefits"] = [BenefitItem(**b) for b in (doc.get("benefits") or [])]
    kwargs["regions"] = list(doc.get("regions") or [])
    kwargs["sub_categories"] = list(doc.get("sub_categories") or [])
    kwargs["tags"] = list(doc.get("tags") or [])
    kwargs["eligibility_rule"] = _eligibility_rule_from_doc(doc.get("eligibility_rule"))
    kwargs["refinement_version"] = doc.get("refinement_version") or 1
    kwargs["quality_issues"] = list(doc.get("quality_issues") or [])
    kwargs["publish_status"] = doc.get("publish_status") or PUBLISHED
    kwargs["schema_version"] = doc.get("schema_version") or CURRENT_SCHEMA_VERSION
    kwargs["processing_version"] = doc.get("processing_version") or CURRENT_PROCESSING_VERSION
    # Mongo 문서에서 동적으로 뽑은 값이라 정적으로 필드 타입을 검증할 수 없다 — 실제 정합성은
    # tests/unit/test_common_activity_dto.py가 필드명 집합 비교로 대신 보장한다.
    return CommonActivity(**kwargs)  # type: ignore[arg-type]
