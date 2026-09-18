"""
REQ-DA-001(Opportunity 표준 스키마·저장) 완료조건 회귀 테스트.

요구사항정의서 완료조건: "원문(raw)→대표 공고(common)→버전 관계를 조회할 수 있다." 이 저장소는
이미 raw_<source>(원문, OpportunitySource에 대응) + raw_<source>_versions(버전 이력,
OpportunityVersion에 대응) + common_activities(대표 공고, Opportunity에 대응)라는 세 엔터티를
갖추고 있었다(RawRepository/ActivityRepository, REQ-F-013/028) — 이 테스트는 그 조회 경로가
실제로 "원문 → 대표 공고 → 버전"으로 끊김 없이 이어지는지 end-to-end로 확인한다. 이 라운드에서
새로 추가한 `ActivityRepository.find_by_opportunity_id_typed()`(raw→common 연결 지점)와
`schema_version`/`processing_version`(처리 규칙 3, 필수 저장) 필드도 함께 검증한다.
"""

import mongomock

from src.core.services.normalize import normalize_item
from src.infra.repositories.activity_repository import (
    CURRENT_PROCESSING_VERSION,
    CURRENT_SCHEMA_VERSION,
    ActivityRepository,
)
from src.infra.repositories.raw_repository import RawRepository

_SOURCE = "linkareer"
_ITEM_V1 = {
    "activity_id": 912345,
    "title": "2026 대학생 아이디어 공모전",
    "organization": "OO대학교",
    "detail_url": "https://www.linkareer.com/activity/912345",
    "period_status": "ongoing",
    "period_start": None,
    "period_end": "2026-09-30",
    "raw_period_text": None,
}
_ITEM_V2 = {**_ITEM_V1, "title": "2026 대학생 아이디어 공모전(마감 임박)"}


def _run_collector_cycle(db, item: dict) -> None:
    """scripts/run_collectors.py의 store_collector_result()와 동일한 두 단계(raw upsert →
    정규화 → common upsert)를 그대로 재현한다 — crawl_runner.py를 다시 구현하지 않기 위해."""
    RawRepository(db, _SOURCE).upsert_one(item)
    normalized = normalize_item(_SOURCE, item)
    assert normalized is not None
    ActivityRepository(db).upsert_one(normalized)


def test_raw_to_common_to_version_chain_is_traceable():
    db = mongomock.MongoClient()["taco_infocroll_test"]

    # 1) 최초 수집 — raw v1 + common 문서 생성
    _run_collector_cycle(db, dict(_ITEM_V1))
    # 2) 재수집, 내용 변경(제목) — raw가 v2로 전환되고 v1은 versions 컬렉션으로 보존됨
    _run_collector_cycle(db, dict(_ITEM_V2))

    native_id = str(_ITEM_V1["activity_id"])
    raw_repo = RawRepository(db, _SOURCE)
    activity_repo = ActivityRepository(db)

    # ── 원문(raw) ────────────────────────────────────────────────────────
    current_raw = raw_repo.find_by_native_id(native_id)
    assert current_raw is not None
    assert current_raw["version"] == 2
    assert current_raw["title"] == _ITEM_V2["title"]

    # ── 원문 → 버전 이력 ─────────────────────────────────────────────────
    past_versions = raw_repo.find_versions_by_native_id(native_id)
    assert len(past_versions) == 1
    assert past_versions[0]["version"] == 1
    assert past_versions[0]["title"] == _ITEM_V1["title"]

    # ── 원문 → 대표 공고(common) ─────────────────────────────────────────
    opportunity_id = f"{_SOURCE}:{native_id}"
    representative = activity_repo.find_by_opportunity_id_typed(opportunity_id)
    assert representative is not None
    assert representative.source == _SOURCE
    assert representative.source_native_id == native_id
    # 재수집 시 common도 최신 내용으로 갱신됐는지 확인(raw/common이 동일 사이클로 함께 갱신됨)
    assert representative.title == _ITEM_V2["title"]

    # ── REQ-DA-001 처리 규칙 3: schema_version/processing_version 필수 저장 ─────────
    assert representative.schema_version == CURRENT_SCHEMA_VERSION
    assert representative.processing_version == CURRENT_PROCESSING_VERSION

    # ── 대표 공고 → (원문 native_id로 역참조) → 버전 이력, 한 바퀴 왕복 확인 ──────────
    round_trip_versions = raw_repo.find_versions_by_native_id(representative.source_native_id)
    assert [v["version"] for v in round_trip_versions] == [1]


def test_find_by_opportunity_id_typed_returns_none_when_not_collected_yet():
    db = mongomock.MongoClient()["taco_infocroll_test"]
    activity_repo = ActivityRepository(db)

    assert activity_repo.find_by_opportunity_id_typed("linkareer:no-such-id") is None
