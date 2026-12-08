"""검색용 원문 필드 보완·연령의 보수적 판정·교차 출처 중복 방어 회귀 검증."""

from datetime import date

import pytest

from src.core.services.search_duplicates import group_search_duplicates
from src.core.services.search_enrichment import enrich_search_document
from src.core.services.search_policy import eligibility, matches
from src.core.types.ai_search import SearchCandidate, SearchFilters, SearchIntent, SearchProfile


def test_explicit_fields_fill_cards_without_mutating_ledger_or_inventing_individual_awards():
    doc = {"source": "allcon", "benefits": [], "organization": None}
    raw = {
        "host": "과학기술정보통신부",
        "award": "총 상금 1,300만원(11개 팀)",
        "target": "제한없음",
    }
    enriched = enrich_search_document(doc, raw)
    assert enriched["organization"]["name"] == raw["host"]
    assert enriched["benefits"][0] == {"amount": raw["award"], "scope": "total", "amount_krw": None}
    assert enriched["eligibility_description"] == "제한없음"
    assert eligibility(enriched, SearchProfile(age=25)) == "unknown"
    assert not matches(
        enriched, SearchIntent("", filters=SearchFilters(min_benefit=10000)), date(2026, 10, 9)
    )
    assert doc["organization"] is None and doc["benefits"] == []


def test_refined_values_win_over_raw_and_unknown_sources_are_ignored():
    doc = {
        "source": "linkareer",
        "organization": {"name": "확인 기관"},
        "benefits": [{"amount": "확인 혜택"}],
        "regions": ["SEOUL"],
        "eligibility_description": "확인 자격",
    }
    assert enrich_search_document(doc, {"organization": "다른 기관", "regions": ["부산"]}) == {
        **doc,
        "search_official_url": None,
    }
    assert enrich_search_document(
        {"source": "other"}, {"host": "서울시", "benefits": "100만원"}
    ) == {"source": "other"}


@pytest.mark.parametrize(
    "source,key,value,expected",
    [
        ("linkareer", "regions", ["서울, 경기", "부산"], ["SEOUL", "GYEONGGI", "BUSAN"]),
        ("jobkorea", "location", "서울 강남구", ["SEOUL"]),
        ("allcon", "host", "서울시", []),
    ],
)
def test_regions_only_from_known_region_fields(source, key, value, expected):
    result = enrich_search_document({"source": source}, {key: value})
    assert result.get("regions", []) == expected


@pytest.mark.parametrize(
    "award,amount",
    [("개인별 100만원", 1000000), ("개인별 최대 100만원", None), ("팀당 100만원", None)],
)
def test_benefit_scope_and_qualifiers_are_preserved(award, amount):
    result = enrich_search_document({"source": "linkareer"}, {"benefits": [award]})
    assert result["benefits"][0]["amount"] == award
    assert result["benefits"][0]["amount_krw"] == amount


def test_campuspick_total_uses_explicit_text_not_numeric_metadata_code():
    result = enrich_search_document(
        {"source": "campuspick"}, {"prize_total": 3, "detail_text": "총 상금 2,750만원"}
    )
    assert result["benefits"][0]["amount"] == "총 상금 2,750만원"
    assert result["benefits"][0]["amount_krw"] is None
    empty = enrich_search_document({"source": "campuspick"}, {"prize_total": "3"})
    assert empty["benefits"] == []


@pytest.mark.parametrize(
    "minimum,maximum,extra,age,expected",
    [
        ("19", "34", "", 18, "ineligible"),
        ("19", "34", "", 35, "ineligible"),
        ("19", "34", "", 25, "unknown"),
        ("19", "34", "", None, "unknown"),
        ("19", "34", "군복무자는 연령 연장", 35, "unknown"),
        ("0", "0", "", 25, "unknown"),
        ("34", "19", "", 25, "unknown"),
        (None, "34", "", 35, "unknown"),
        ("19세", "34세", "", 35, "unknown"),
    ],
)
def test_age_failure_is_known_but_age_pass_is_not_full_eligibility(
    minimum, maximum, extra, age, expected
):
    doc = enrich_search_document(
        {"source": "youthcenter"},
        {
            "target_min_age": minimum,
            "target_max_age": maximum,
            "additional_qualification": extra,
        },
    )
    assert eligibility(doc, SearchProfile(age=age)) == expected


def candidate(identifier, title, source, **overrides):
    return SearchCandidate(
        identifier,
        {
            "title": title,
            "source": source,
            "category": "contest",
            "period_end": "2026-10-22",
            **overrides,
        },
        "v1",
    )


@pytest.mark.parametrize("suffix", ["", " 안내"])
def test_duplicate_promotional_title_is_collapsed_and_source_provenance_retained(suffix):
    first = candidate(
        "a",
        "2026 데이터+AI 혁신챌린지 ‘데이터안심구역 경진대회’ 참가자 모집" + suffix,
        "campuspick",
        organization={"name": "기관"},
    )
    second = candidate(
        "b",
        "[총상금 2,750만원] 2026 데이터+AI 혁신챌린지 데이터안심구역 경진대회",
        "allcon",
        organization={"name": "기관"},
    )
    unique, groups = group_search_duplicates([first, second])
    assert unique == [first]
    assert groups == {"a": [second]}
    assert "merged_into" not in second.document


@pytest.mark.parametrize(
    "change",
    [
        {"title": "2027 데이터 AI 분석 공모전 대학생 참가자 모집"},
        {"title": "2026 데이터 AI 분석 공모전 대학생 2기 참가자 모집"},
        {"period_end": "2026-11-22"},
        {"period_end": None},
        {"category": "activity"},
        {"organization": None},
        {"organization": {"name": "다른 기관"}},
    ],
)
def test_distinct_rounds_deadlines_categories_organizations_are_not_collapsed(change):
    first = candidate(
        "a",
        "2026 데이터 AI 분석 공모전 대학생 참가자 모집",
        "allcon",
        organization={"name": "기관"},
    )
    second = candidate("b", first.document["title"], "linkareer", organization={"name": "기관"})
    second.document.update(change)
    assert group_search_duplicates([first, second])[0] == [first, second]


def test_short_generic_titles_and_missing_sources_are_not_collapsed():
    for title, source in [
        ("청년 공모전", "allcon"),
        ("2026 데이터 AI 분석 공모전 대학생 참가자 모집", ""),
    ]:
        items = [candidate("a", title, source), candidate("b", title, "linkareer")]
        assert group_search_duplicates(items)[0] == items


@pytest.mark.parametrize(
    "url,merge",
    [
        ("https://example.org/contest/2026", True),
        ("https://example.org/", False),
        ("https://example.org/index.html", False),
        ("javascript:alert(1)", False),
        (None, False),
    ],
)
def test_same_specific_official_page_can_resolve_publisher_and_host_mismatch(url, merge):
    title = "2026 데이터 AI 혁신챌린지 데이터안심구역 경진대회"
    items = [
        candidate(
            "a", title, "campuspick", organization={"name": "주최기관"}, search_official_url=url
        ),
        candidate(
            "b", title, "linkareer", organization={"name": "등록 대행사"}, search_official_url=url
        ),
    ]
    assert len(group_search_duplicates(items)[0]) == (1 if merge else 2)


@pytest.mark.parametrize(
    "apply_url, expected",
    [
        ("https://example.org/program/123", 1),
        ("https://example.org/program/456", 2),
        (None, 2),
        ("https://example.org/", 2),
    ],
)
def test_allforyoung_explicit_application_link_resolves_host_difference(apply_url, expected):
    title = "[은행] IT 프로젝트 참여자 모집 (~10/20)"
    first = candidate("a", title, "campuspick_activity")
    second = candidate("b", title, "allforyoung")
    first.document = enrich_search_document(
        first.document,
        {
            "organization": "고용노동부",
            "homepage_url": "https://example.org/program/123",
        },
    )
    original = dict(second.document)
    second.document = enrich_search_document(
        second.document,
        {
            "organization": "고용노동부, 대한상공회의소, 한국생산성본부",
            "apply_url": apply_url,
        },
    )
    assert second.document["organization"]["name"] == "고용노동부, 대한상공회의소, 한국생산성본부"
    assert second.document["search_official_url"] == apply_url
    assert "search_official_url" not in original
    retained, groups = group_search_duplicates([first, second])
    assert len(retained) == expected
    if expected == 1:
        assert groups == {"a": [second]}
        assert retained[0] is first


def test_saramin_shows_the_company_address_as_the_origin_link():
    """집계 사이트에서 가져온 공고의 '원문'은 기업 자체 주소다."""
    doc = {"source": "saramin", "detail_url": "https://www.saramin.co.kr/zf_user/jobs/relay/view"}

    enriched = enrich_search_document(doc, {"homepage_url": "https://company.example.com"})

    assert enriched["search_official_url"] == "https://company.example.com"


def test_saramin_without_a_company_address_leaves_the_origin_link_empty():
    """집계 주소로 메우면 그 자리가 '원문'을 뜻하지 못한다 — 비우는 것이 정보다."""
    doc = {"source": "saramin", "detail_url": "https://www.saramin.co.kr/zf_user/jobs/relay/view"}

    assert enrich_search_document(doc, {})["search_official_url"] is None
