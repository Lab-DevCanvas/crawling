"""
버전/변경 관리 — raw 원문이 안 바뀌었으면 재추출을 건너뛰고, 정제 결과가 "의미 있게"
바뀔 때만 버전을 올린다 — 내용이 그대로인 문서에 매번 전체 AI 호출을 반복하는 것은 순수한
낭비이기 때문이다.

두 가지 독립된 판단을 담당한다:
1. `should_skip_refinement()`: raw `content_hash`(`RawRepository._content_hash()`)가 마지막
   정제 시점과 같고 **그때의 처리 파이프라인 버전도 지금과 같으면** 구조화 추출/카테고리 분류/
   자격 구조화 전부를 건너뛴다. 파이프라인 버전을 함께 보는 이유: 원문이 그대로여도 정제 로직이
   바뀌었으면(예: 정제 결과에 새 필드가 생겼으면) 다시 돌려야 한다 — 원문 해시만 보면 이미 정제된
   문서는 영원히 건너뛰어져 새 필드가 **절대** 채워지지 않는다.
2. `build_signature()`: "실제 값"만 비교하는 서명을 만든다 — evidence 문구나 confidence 숫자
   같은 부수 정보는 제외한다. 두 시점의 서명이 다를 때만 `refinement_version`을 올린다
   ("의미 있는 변경만 새 버전으로").

**순서 무관 비교**: `tags`/`regions`/혜택 목록/자격조건 그룹·조건은
같은 내용이라도 Claude가 매 호출마다 다른 순서로 반환할 수 있다(LLM 구조화 출력에서 흔한
현상) — 원본 리스트 순서를 그대로 비교하면 "의미 있는 변경"이 아닌데도 순서만 바뀌어 버전이
오르는 오탐이 생긴다. 그래서 순서가 의미를 갖지 않는 컬렉션은 전부 정렬한 뒤 비교한다
(`repr()` 기준 정렬 — 필드 값의 타입이 혼합될 수 있어 값 자체로 정렬하면 타입 비교 오류가 날
수 있는 것을 피하면서도 항상 같은 순서로 수렴시킴).
"""

from __future__ import annotations

from src.core.types.persistence.common_activity import (
    ApplicationInfo,
    BenefitItem,
    EligibilityRule,
    OrganizationInfo,
)


def should_skip_refinement(
    *,
    refined_from_content_hash: str | None,
    current_content_hash: str | None,
    refined_by_pipeline_version: int | None,
    current_pipeline_version: int,
) -> bool:
    """원문과 파이프라인 **둘 다** 그대로일 때만 건너뛴다.

    - 원문 해시 어느 한쪽이라도 `None`이면(최초 정제거나, raw에 아직 content_hash가 없는 경우)
      항상 정제를 시도한다 — "모르면 하던 대로"가 안전한 기본값이다
      (`SourceConfigRepository.is_enabled()`가 미등록 소스에 `True`를 돌려주는 것과 같은
      "모르면 안전한 쪽" 원칙).
    - `refined_by_pipeline_version`이 `None`이면 이 필드가 생기기 전에 정제된 문서다 — 그때의
      파이프라인 버전을 알 수 없으므로 같은 원칙으로 정제를 시도한다.
    - 두 버전이 다르면 원문이 그대로여도 정제한다. 이 한 줄이 "정제 로직을 바꿨는데 기존 문서에는
      새 필드가 안 채워진다"를 구조적으로 막는다 — 로직을 바꾼 사람은
      `CURRENT_PROCESSING_VERSION`을 올리기만 하면 된다.

    현재 파이프라인 버전을 **인자로 받는다**(모듈 상수를 직접 읽지 않는다). 기본 인자로 두면 그
    값이 import 시점에 한 번 평가돼, 상수를 올려도 이 함수는 옛 값을 계속 쓴다 — 단일 출처가
    조용히 끊기는 형태다. 값의 출처는 호출부(`refinement_runner`)가 갖는다.
    """
    if refined_from_content_hash is None or current_content_hash is None:
        return False
    if refined_by_pipeline_version is None:
        return False
    if refined_by_pipeline_version != current_pipeline_version:
        return False
    return refined_from_content_hash == current_content_hash


def _organization_signature(organization: OrganizationInfo | None) -> tuple:
    return (organization.name,) if organization else ()


def _application_signature(application: ApplicationInfo | None) -> tuple:
    return (application.start_date, application.deadline, application.url) if application else ()


def _sorted_by_repr(items: list) -> tuple:
    """순서가 의미를 갖지 않는 컬렉션을 항상 같은 순서로 정렬한다 — 값 타입이 섞일 수 있어
    `repr()` 문자열 기준으로 정렬한다(값 자체로 정렬하면 str/int/None이 섞였을 때 비교 오류)."""
    return tuple(sorted(items, key=repr))


def _benefits_signature(benefits: list[BenefitItem]) -> tuple:
    return _sorted_by_repr([(b.type, b.amount, b.amount_krw) for b in benefits])


def _condition_signature(condition) -> tuple:
    return (condition.field, condition.operator, tuple(condition.value), condition.negate)


def _eligibility_signature(rule: EligibilityRule | None) -> tuple:
    if rule is None:
        return ()
    # 그룹 내부 조건 순서, 그룹 자체 순서 둘 다 의미가 없다(그룹 간은 AND, 그룹 내부는 OR —
    # 둘 다 순서 불변 연산) — 안쪽부터 바깥쪽까지 전부 정렬해서 비교한다.
    groups_sig = _sorted_by_repr(
        [
            _sorted_by_repr([_condition_signature(c) for c in group.conditions])
            for group in rule.groups
        ]
    )
    return (groups_sig, _sorted_by_repr(list(rule.manual_checks)))


def build_signature(
    *,
    organization: OrganizationInfo | None,
    application: ApplicationInfo | None,
    benefits: list[BenefitItem],
    regions: list[str],
    tags: list[str],
    status: str | None,
    category: str,
    eligibility_rule: EligibilityRule | None,
) -> tuple:
    """정제 결과의 "실제 값"만 담은 비교용 서명. evidence/confidence/타임스탬프는 일부러 뺀다 —
    같은 값을 다시 확인했을 뿐인데 evidence 문구가 조금 달라지거나 confidence가 0.01 흔들렸다고
    새 버전으로 치면 "의미 있는 변경"의 취지에 안 맞는다."""
    return (
        _organization_signature(organization),
        _application_signature(application),
        _benefits_signature(benefits),
        _sorted_by_repr(regions),
        _sorted_by_repr(tags),
        status,
        category,
        _eligibility_signature(eligibility_rule),
    )
