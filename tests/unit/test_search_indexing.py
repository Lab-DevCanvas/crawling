"""
검색 인덱스 생성·갱신 테스트.

이 저장소는 별도 검색 엔진을 두지 않고 MongoDB 네이티브 인덱스(`$text` + 필터 필드 인덱스)를
`common_activities`에 직접 건다(`src/infra/db.py`의 `_ensure_search_indexes()`,
`docs/mongodb-schema.md`의 검색 인덱스 절 참고). `mongomock`(이 저장소 테스트 전체가 쓰는 가짜
드라이버, `docs/testing.md` 참고)은 `$text` 쿼리 연산자를 지원하지 않으므로(인덱스 "생성" 자체는
지원), `ActivitySearchRepository._find_many_with_keyword()`가 `$text` 실패 시 자동으로 전환하는
정규식 폴백 경로를 통해 "키워드 검색이 기대한 매칭을 반환하는지"를 검증한다 — 실제 MongoDB(Atlas)에서는
같은 호출이 `$text` 인덱스를 타므로 매칭 결과는 동일하되 더 빠르게(그리고 관련도 정렬까지) 동작한다.

색인 "갱신"이 완료조건("공고 변경 후 10분 이내 색인이 갱신된다")을 만족하는지는 별도의 시간차
테스트가 필요 없다 — 이 설계에서는 색인이 곧 MongoDB 자체이므로 쓰기(upsert/publish_status 변경)와
색인 갱신이 같은 트랜잭션 경로 안에서 동기적으로 일어난다. 그래서 여기서는 "쓰기 직후 바로 조회하면
반영돼 있다"는 것만 확인해도 충분하다(아래 `test_index_staleness_is_effectively_zero_*`).
"""

import mongomock
import pytest

from src.core.types.persistence.keyword_search import (
    KEYWORD_SEARCH_FIELD_WEIGHTS,
    KEYWORD_SEARCH_FIELDS,
)
from src.infra.db import _ensure_search_indexes
from src.infra.repositories.activity_query_builder import build_regex_query
from src.infra.repositories.activity_repository import ActivityRepository

_BASE = {
    "category": "contest",
    "detail_url": "https://example.com/x",
    "period_status": "ongoing",
    "period_start": None,
    "period_end": "2026-12-31",
    "raw_period_text": None,
}


def _activity(**overrides) -> dict:
    return {**_BASE, **overrides}


@pytest.fixture
def db():
    return mongomock.MongoClient()["taco_infocroll_test"]


@pytest.fixture
def repo(db):
    return ActivityRepository(db)


# ── 인덱스 생성(재색인 명령이 호출하는 함수) ──────────────────────────────


def test_ensure_search_indexes_creates_text_and_filter_indexes(db):
    _ensure_search_indexes(db)

    info = db["common_activities"].index_information()
    assert "idx_text_search" in info
    assert dict(info["idx_text_search"]["key"])["title"] == "text"
    assert "idx_category" in info
    assert "idx_regions" in info
    assert "idx_period_status" in info
    assert "idx_publish_status" in info


def test_text_index_and_regex_fallback_look_at_the_same_field_set(db):
    """인덱스 정의와 정규식 폴백이 같은 단일 출처(KEYWORD_SEARCH_FIELDS)를 본다는 것을 고정한다.

    두 곳이 각자 필드를 하드코딩하면 "인덱스는 A/B/C를 색인하는데 폴백은 B/C만 본다" 같은 조용한
    불일치가 생긴다 — 어느 한쪽만 필드를 늘리거나 줄이면 이 테스트가 깨진다.
    """
    _ensure_search_indexes(db)

    index_key = dict(db["common_activities"].index_information()["idx_text_search"]["key"])
    indexed_fields = tuple(field for field, kind in index_key.items() if kind == "text")
    fallback_fields = tuple(next(iter(clause)) for clause in build_regex_query({}, "키워드")["$or"])

    assert indexed_fields == KEYWORD_SEARCH_FIELDS
    assert fallback_fields == KEYWORD_SEARCH_FIELDS
    assert set(KEYWORD_SEARCH_FIELD_WEIGHTS) == set(KEYWORD_SEARCH_FIELDS)


def test_ensure_search_indexes_is_idempotent(db):
    _ensure_search_indexes(db)
    _ensure_search_indexes(db)  # 재색인 명령을 여러 번 실행해도 에러 없이 no-op

    info = db["common_activities"].index_information()
    assert "idx_text_search" in info


# ── 키워드(텍스트) 검색 ────────────────────────────────────────────────


def test_keyword_search_returns_matching_title(repo):
    repo.upsert_one(
        _activity(
            title="2026 인공지능 아이디어 공모전",
            source="linkareer",
            source_native_id="1",
            summary=None,
        )
    )
    repo.upsert_one(
        _activity(
            title="지역 청년 요리 대회", source="linkareer", source_native_id="2", summary=None
        )
    )

    items, total = repo.find_many_typed(keyword="인공지능")

    assert total == 1
    assert items[0].title == "2026 인공지능 아이디어 공모전"


def test_keyword_search_matches_summary_field_too(repo):
    repo.upsert_one(
        _activity(
            title="대학생 창업 캠프",
            source="linkareer",
            source_native_id="1",
            summary="스타트업 창업 지원 프로그램",
        )
    )
    repo.upsert_one(
        _activity(
            title="사진 공모전", source="linkareer", source_native_id="2", summary="풍경 사진 대회"
        )
    )

    items, total = repo.find_many_typed(keyword="스타트업")

    assert total == 1
    assert items[0].source_native_id == "1"


def test_keyword_search_is_case_insensitive(repo):
    repo.upsert_one(
        _activity(
            title="Python Coding Contest", source="linkareer", source_native_id="1", summary=None
        )
    )

    items, total = repo.find_many_typed(keyword="python")

    assert total == 1


def test_keyword_search_returns_no_match_when_keyword_absent(repo):
    repo.upsert_one(
        _activity(title="사진 공모전", source="linkareer", source_native_id="1", summary=None)
    )

    items, total = repo.find_many_typed(keyword="없는키워드")

    assert total == 0
    assert items == []


def test_keyword_search_combines_with_category_filter(repo):
    repo.upsert_one(
        _activity(
            title="AI 공모전",
            source="linkareer",
            source_native_id="1",
            summary=None,
            category="contest",
        )
    )
    repo.upsert_one(
        _activity(
            title="AI 채용", source="saramin", source_native_id="2", summary=None, category="job"
        )
    )

    items, total = repo.find_many_typed(keyword="AI", category="contest")

    assert total == 1
    assert items[0].category == "contest"


def test_keyword_search_only_matches_published_documents_by_default(repo):
    """목록 조회의 include_unpublished 규칙과 동일하게, 검색도 publish_status=PUBLISHED(또는
    필드 자체가 없는 레거시 문서)만 기본으로 대상 삼는다."""
    repo.upsert_one(
        _activity(title="AI 공모전 A", source="linkareer", source_native_id="1", summary=None)
    )
    hidden_id = repo.upsert_one(
        _activity(title="AI 공모전 B", source="linkareer", source_native_id="2", summary=None)
    )
    repo.apply_publish_status("linkareer:2", publish_status="HIDDEN", quality_issues=[])

    items, total = repo.find_many_typed(keyword="AI")

    assert total == 1
    assert items[0].source_native_id == "1"

    items_all, total_all = repo.find_many_typed(keyword="AI", include_unpublished=True)
    assert total_all == 2
    assert {i.source_native_id for i in items_all} == {"1", "2"}
    assert repo.find_by_id_typed(hidden_id).publish_status == "HIDDEN"


def test_review_required_document_is_excluded_from_keyword_search_by_default(repo):
    repo.upsert_one(
        _activity(title="AI 공모전", source="linkareer", source_native_id="1", summary=None)
    )
    repo.apply_publish_status(
        "linkareer:1", publish_status="REVIEW_REQUIRED", quality_issues=["low_confidence"]
    )

    items, total = repo.find_many_typed(keyword="AI")

    assert total == 0


# ── 필터 필드(지역/카테고리/기간) ──────────────────────────────────────


def test_region_filter_matches_documents_whose_regions_array_contains_value(repo):
    repo.upsert_one(
        _activity(title="서울 공모전", source="linkareer", source_native_id="1", summary=None)
    )
    repo.apply_refinement(
        "linkareer:1",
        organization=None,
        application=None,
        benefits=[],
        regions=["SEOUL", "GYEONGGI"],
        tags=[],
        status=None,
        confidence=0.9,
    )
    repo.upsert_one(
        _activity(title="부산 공모전", source="linkareer", source_native_id="2", summary=None)
    )
    repo.apply_refinement(
        "linkareer:2",
        organization=None,
        application=None,
        benefits=[],
        regions=["BUSAN"],
        tags=[],
        status=None,
        confidence=0.9,
    )

    items, total = repo.find_many_typed(region="SEOUL")

    assert total == 1
    assert items[0].source_native_id == "1"


def test_category_filter_still_works_unchanged(repo):
    """기존 find_many()의 category 필터가 keyword/region 파라미터 추가로 인해 깨지지 않았는지
    회귀 확인."""
    repo.upsert_one(
        _activity(
            title="A", source="linkareer", source_native_id="1", summary=None, category="contest"
        )
    )
    repo.upsert_one(
        _activity(title="B", source="saramin", source_native_id="2", summary=None, category="job")
    )

    items, total = repo.find_many_typed(category="job")

    assert total == 1
    assert items[0].source == "saramin"


def test_period_status_filter_still_works_unchanged(repo):
    repo.upsert_one(
        _activity(
            title="A",
            source="linkareer",
            source_native_id="1",
            summary=None,
            period_status="ongoing",
        )
    )
    repo.upsert_one(
        _activity(
            title="B",
            source="linkareer",
            source_native_id="2",
            summary=None,
            period_status="expired",
        )
    )

    items, total = repo.find_many_typed(period_status="expired")

    assert total == 1
    assert items[0].source_native_id == "2"


# ── 색인 갱신(쓰기와 동기) — "10분 이내" 완료조건을 트리비얼하게 만족함을 보이는 테스트 ──


def test_index_staleness_is_effectively_zero_after_publish_status_change(repo):
    """공개 상태 변경 직후(별도의 재처리/대기 없이) 바로 조회해도 검색 결과에 즉시 반영돼야
    한다 — 색인이 곧 MongoDB 자체이므로 별도 "색인 갱신 지연"이 존재하지 않는다는 설계 판단의
    회귀 테스트."""
    repo.upsert_one(
        _activity(title="AI 공모전", source="linkareer", source_native_id="1", summary=None)
    )
    assert repo.find_many_typed(keyword="AI")[1] == 1

    repo.apply_publish_status("linkareer:1", publish_status="HIDDEN", quality_issues=[])
    assert repo.find_many_typed(keyword="AI")[1] == 0  # 변경 직후 즉시 검색 결과에서 사라짐

    repo.set_publish_status(
        repo.find_by_opportunity_id("linkareer:1")["_id"].__str__(), publish_status="PUBLISHED"
    )
    assert repo.find_many_typed(keyword="AI")[1] == 1  # 다시 공개하면 즉시 검색 결과에 복귀


def test_index_staleness_is_effectively_zero_after_delete(repo):
    activity_id = repo.upsert_one(
        _activity(title="삭제될 공모전", source="linkareer", source_native_id="1", summary=None)
    )
    assert repo.find_many_typed(keyword="삭제될")[1] == 1

    repo.delete_by_id(activity_id)

    assert repo.find_many_typed(keyword="삭제될")[1] == 0
