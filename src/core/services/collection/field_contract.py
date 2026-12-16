"""
소스별 공통 필드의 최소 채움 비율 — 수집한 회차마다 저장 전에 확인한다.

역할/범위: 수집이 성공해도 원천의 화면이나 응답 구조가 바뀌면 특정 필드가 조용히 비게 된다. 건수와
종료 코드만 보면 그 상태가 정상과 구분되지 않는다. 이 파일은 "이 소스의 이 필드는 적어도 이만큼
채워진다"를 선언하고, 미달하면 사람이 읽을 사유를 돌려준다. 알리고 자동 수정을 시작하는 일은
회차를 판정하는 쪽(`scripts/orchestration/containers.py`)이 한다.

비율은 2026-12 운영 데이터의 실제 채움 비율보다 낮게 정했다. 공고 구성의 변화로는 미달하지 않고
필드 하나가 통째로 비면 미달하는 값이다. 새 소스를 등록하면 여기에도 선언해야 한다
(`tests/unit/test_field_contract.py`가 확인한다).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

#: 이보다 적게 수집한 회차는 비율이 우연에 좌우되므로 확인하지 않는다.
MIN_SAMPLE = 20

_READERS: dict[str, Callable[[dict], object]] = {
    "organization": lambda doc: (doc.get("organization") or {}).get("name"),
    "period": lambda doc: doc.get("period_status") not in (None, "unknown"),
    "eligibility": lambda doc: doc.get("eligibility_rule"),
    "description": lambda doc: (doc.get("collected_content") or {}).get("description"),
}

#: 모든 소스가 제공하는 필드의 최소 비율.
_COMMON: dict[str, float] = {"title": 0.95, "detail_url": 0.95, "organization": 0.9, "period": 0.9}

#: 소스 → 필드 → 최소 채움 비율. 표에 없는 필드는 그 소스가 제공하지 않는 값이다.
MIN_FILL: dict[str, dict[str, float]] = {
    "bokjiro": {
        **_COMMON,
        "regions": 0.8,
        "benefits": 0.9,
        "eligibility": 0.9,
        "description": 0.9,
        "tags": 0.8,
    },
    "youthcenter": {
        **_COMMON,
        "regions": 0.9,
        "benefits": 0.9,
        "eligibility": 0.7,
        "description": 0.9,
        "tags": 0.9,
        "application": 0.8,
    },
    "linkareer": {**_COMMON, "benefits": 0.7, "eligibility": 0.7, "description": 0.8, "tags": 0.7},
    "allcon": {**_COMMON, "benefits": 0.8, "eligibility": 0.8, "description": 0.8, "tags": 0.8},
    "campuspick": {**_COMMON, "benefits": 0.7, "description": 0.8},
    "data_go_kr": {**_COMMON},
    "linkareer_activity": {
        **_COMMON,
        "regions": 0.3,
        "eligibility": 0.25,
        "description": 0.3,
        "tags": 0.9,
    },
    "campuspick_activity": {**_COMMON, "description": 0.8},
    "allforyoung": {**_COMMON, "description": 0.9, "tags": 0.8},
    "saramin": {**_COMMON, "regions": 0.8, "description": 0.7},
    "jobkorea": {**_COMMON, "regions": 0.7},
    "applyhome": {**_COMMON, "regions": 0.9, "tags": 0.9},
    "lh_apply": {**_COMMON, "regions": 0.9, "description": 0.8, "tags": 0.9},
}


def fill_rates(documents: Sequence[dict], fields: Sequence[str]) -> dict[str, float]:
    """필드별 채움 비율. 문서가 없으면 빈 딕셔너리다."""
    if not documents:
        return {}
    return {
        field: sum(
            bool(_READERS.get(field, lambda doc, f=field: doc.get(f))(doc)) for doc in documents
        )
        / len(documents)
        for field in fields
    }


def contract_violations(source: str, documents: Sequence[dict]) -> list[str]:
    """최소 비율에 미달한 필드의 사유. 없으면 빈 목록이다."""
    if len(documents) < MIN_SAMPLE:
        return []
    required = MIN_FILL.get(source, {})
    rates = fill_rates(documents, tuple(required))
    return [
        f"{field} 채움 비율 {rates[field]:.0%} (최소 {minimum:.0%}, {len(documents)}건)"
        for field, minimum in required.items()
        if rates[field] < minimum
    ]
