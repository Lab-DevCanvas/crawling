"""
값 정규화(src/core/services/refinement/value_normalization.py) 테스트 — 해피/엣지 케이스.
"""

from src.core.services.refinement.value_normalization import normalize_regions, parse_krw_amount

# ── normalize_regions ────────────────────────────────────────────────────


def test_exact_and_variant_names_map_to_the_same_code():
    assert normalize_regions(["서울", "서울특별시", "서울시"]) == ["SEOUL"]


def test_substring_matching_handles_suffixed_candidates():
    """ "경기도 일원", "서울 전역"처럼 접미사가 붙은 후보도 인식해야 한다."""
    assert normalize_regions(["경기도 일원", "서울 전역"]) == ["GYEONGGI", "SEOUL"]


def test_nationwide_aliases_all_map_to_nationwide():
    assert normalize_regions(["전국", "전지역", "제한없음"]) == ["NATIONWIDE"]


def test_multi_region_alias_expands_into_multiple_codes():
    assert normalize_regions(["수도권"]) == ["SEOUL", "GYEONGGI", "INCHEON"]


def test_unmatched_candidates_are_dropped():
    assert normalize_regions(["화성 표면", "이름 없는 지역"]) == []


def test_order_is_preserved_and_duplicates_removed():
    assert normalize_regions(["부산", "서울", "부산광역시"]) == ["BUSAN", "SEOUL"]


def test_empty_input_returns_empty_list():
    assert normalize_regions([]) == []


def test_longer_alias_is_preferred_over_shorter_substring():
    """ "서울특별시"가 "서울"보다 먼저 매칭돼야 한다(둘 다 SEOUL로 가므로 결과는 같지만, 이 순서가
    깨지면 예를 들어 "강원특별자치도" 같은 표기가 다른 코드로 잘못 갈 수 있다 — 회귀 방지용)."""
    assert normalize_regions(["강원특별자치도"]) == ["GANGWON"]


# ── parse_krw_amount ─────────────────────────────────────────────────────


def test_parses_plain_man_won():
    assert parse_krw_amount("대상 100만원") == 1_000_000


def test_parses_eok_won():
    assert parse_krw_amount("최고 1억원 상당") == 100_000_000


def test_parses_combined_eok_and_man():
    assert parse_krw_amount("총 상금 1억 5,000만원") == 150_000_000


def test_parses_comma_separated_plain_won():
    assert parse_krw_amount("교통비 30,000원 지원") == 30_000


def test_returns_none_when_no_amount_present():
    assert parse_krw_amount("수료증 지급") is None


def test_first_amount_is_used_when_multiple_present():
    """범위/다중 금액 표현은 완전히 구조화하지 않는다 — 첫 번째 매치만 반환(모듈 docstring의
    알려진 한계)."""
    assert parse_krw_amount("최고 500만원, 최저 50만원") == 5_000_000


def test_eok_without_man_part_still_parses():
    assert parse_krw_amount("상금 2억원") == 200_000_000


def test_leftmost_amount_wins_even_across_different_pattern_types():
    """회귀 테스트 — 억/만처럼 서로 다른 패턴 타입이 한 텍스트에 섞이면, 우선순위가 높은
    패턴이 아니라 텍스트상 가장 먼저 나오는 금액을 반환해야 한다."""
    assert parse_krw_amount("3000만원 상당의 1억원 특별상") == 30_000_000
    assert parse_krw_amount("1억원과 500만원 추가지급") == 100_000_000
