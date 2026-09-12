"""
2단계 정제 배치 실행기 — REQ-F-008(구조화 추출)/REQ-F-009(정규화, structured_extraction.py에
포함)/REQ-F-010(카테고리화)을 이미 저장된 raw+common 문서 전체에 적용한다.
`scripts/run_refinement.py`가 이 함수를 호출하는 얇은 CLI 래퍼다(`scripts/run_collectors.py`와
동일한 원칙 — 재사용 가능한 로직은 `src/`에 두고 scripts/는 호출만 한다,
`docs/directory-structure.md` "폴더별 역할" 표 참고).

한 문서 처리가 실패해도(raw 문서 없음, AI 응답 파싱 실패 등) 배치 전체를 멈추지 않는다 —
`crawl_runner.run_all()`과 동일한 "부분 실패 허용" 원칙. 아직 REQ-F-011(자격 구조화)/
REQ-F-012(중복 제거)/REQ-F-013(버전 관리)/REQ-F-014(품질 게이트)는 없으므로, 이 배치는
organization/application/benefits/regions/tags/status/category까지만 채운다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pymongo.database import Database

from src.common.refinement.ai_client import RefinementAIClient
from src.common.refinement.categorization import classify_category
from src.common.refinement.structured_extraction import extract_structured_fields
from src.common.repositories.activity_repository import ActivityRepository
from src.common.repositories.raw_repository import RawRepository

# 현재 규모(약 1,200건, 2026-09 기준)에서는 페이지네이션 없이 한 번에 전부 처리해도 문제없다 —
# 규모가 커지면 이 상수를 낮추고 find_many_typed()의 skip/limit로 나눠 돌리는 방식으로 바꾼다.
_BATCH_FETCH_LIMIT = 10_000


@dataclass
class RefinementBatchSummary:
    processed: int = 0
    refined: int = 0  # REQ-F-008/009 결과가 실제로 반영된 문서 수
    categorized: int = 0  # REQ-F-010 결과가 실제로 반영된 문서 수
    skipped_no_raw: list[str] = field(default_factory=list)  # 대응 raw 문서를 못 찾은 opportunity_id
    skipped_no_text: list[str] = field(default_factory=list)  # 정제할 자유 서술 텍스트가 없던 opportunity_id
    skipped_parse_error: list[str] = field(default_factory=list)  # AI 응답 파싱 실패(REVIEW_REQUIRED 대상)
    skipped_api_error: list[str] = field(default_factory=list)  # Claude API 호출 자체가 실패(레이트리밋 등) — 재시도 대상


def run_refinement_batch(
    db: Database, *, sources: list[str] | None = None, client: RefinementAIClient | None = None
) -> RefinementBatchSummary:
    """`common_activities`의 모든 문서(또는 `sources`로 지정한 소스만)를 순회하며 대응 raw
    문서를 찾아 REQ-F-008/009/010을 적용한다. `client`를 넘기면 모든 하위 호출이 그 인스턴스를
    공유한다(테스트에서 모킹 주입, 운영에서는 Claude API 호출을 재사용해 세션 오버헤드를 줄이는
    부수 효과도 있다)."""
    activity_repo = ActivityRepository(db)
    activities, _ = activity_repo.find_many_typed(limit=_BATCH_FETCH_LIMIT)

    summary = RefinementBatchSummary()
    for activity in activities:
        if sources is not None and activity.source not in sources:
            continue
        summary.processed += 1

        raw_repo = RawRepository(db, activity.source)
        raw_doc = raw_repo.find_by_native_id(activity.source_native_id)
        if raw_doc is None:
            summary.skipped_no_raw.append(activity.opportunity_id)
            continue

        extraction = extract_structured_fields(activity.source, raw_doc, client=client)
        if extraction.skipped_reason == "no_text":
            summary.skipped_no_text.append(activity.opportunity_id)
        elif extraction.skipped_reason == "parse_error":
            summary.skipped_parse_error.append(activity.opportunity_id)
        elif extraction.skipped_reason == "api_error":
            summary.skipped_api_error.append(activity.opportunity_id)
        else:
            activity_repo.apply_refinement(
                activity.opportunity_id,
                organization=extraction.organization,
                application=extraction.application,
                benefits=extraction.benefits,
                regions=extraction.regions,
                tags=extraction.tags,
                status=extraction.status,
                confidence=extraction.confidence,
            )
            summary.refined += 1

        category_result = classify_category(activity.source, raw_doc, client=client)
        if category_result.category is not None:
            activity_repo.apply_category(
                activity.opportunity_id, category=category_result.category, confidence=category_result.confidence
            )
            summary.categorized += 1

    return summary
