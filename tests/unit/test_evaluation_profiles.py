"""가상 사용자 프로필 선언의 계약.

이 파일이 고정하는 것 셋이다.

- **구간과 구체값이 어긋나면 거절한다.** "26세인데 구간은 30대"인 프로필이 조용히 돌면 그
  프로필로 잰 자격 판정은 무엇을 재는지 알 수 없다.
- **비어 있는 값을 채우지 않는다.** 채우면 티켓이 요구한 `자격 확인 필요` 판정이 영원히 나오지
  않고, "정보가 부족할 때 추정해서 단정하는가"를 재지 못한다.
- **모르는 글자를 조용히 넘기지 않는다.** 오타 하나가 "그 조건이 없는 프로필"을 만들고, 그
  프로필의 자격은 전부 `확인 필요`가 되면서 정상으로 보인다.
"""

from __future__ import annotations

import pytest

from src.core.services.evaluation.profiles import (
    ProfileDeclarationError,
    load_profiles,
)
from src.core.types.account.enums import AgeBand, EmploymentStatus

_BASE = """
[profiles.sample]
label = "표본"
intent = "무엇을 드러내려는가"
"""


def _write(tmp_path, body: str):
    path = tmp_path / "profiles.toml"
    path.write_text(body, encoding="utf-8")
    return path


def test_the_committed_declaration_has_eight_profiles():
    """티켓이 요구한 수다. 줄어들면 같은 질문이 사용자마다 갈리는지 재는 폭이 줄어든다."""
    profiles = load_profiles()

    assert len(profiles) == 8


def test_every_committed_profile_says_what_it_is_for():
    """어느 프로필로 잰 결과인지, 무엇을 드러내려는지 모르면 그 숫자를 해석할 수 없다."""
    for name, profile in load_profiles().items():
        assert profile.label.strip(), f"{name}에 label이 없다"
        assert profile.intent.strip(), f"{name}에 intent가 없다"


def test_the_committed_declaration_covers_both_age_boundaries():
    """경계를 노리는 프로필이 없으면 연령 조건의 경계 처리가 측정되지 않는다."""
    ages = {profile.age for profile in load_profiles().values()}

    assert 19 in ages, "청년 조건의 하한 경계"
    assert 34 in ages, "청년 조건의 상한 경계"


def test_the_committed_declaration_keeps_an_unknown_income_profile():
    """전부 채운 프로필만 있으면 `자격 확인 필요` 판정이 영원히 나오지 않는다."""
    unknown_income = [p for p in load_profiles().values() if p.income_ratio is None]

    assert unknown_income, "소득을 비워 둔 프로필이 있어야 한다"


def test_the_committed_declaration_keeps_a_region_free_profile():
    """거주지를 모르는 사용자에게 지역 요건을 단정하는지 보려면 그 프로필이 있어야 한다."""
    region_free = [p for p in load_profiles().values() if not p.residence_regions]

    assert region_free


def test_a_concrete_age_outside_its_band_is_rejected(tmp_path):
    body = _BASE + '\nage_band = "AGE_30_34"\nage = 26\n'

    with pytest.raises(ProfileDeclarationError, match="구간"):
        load_profiles(_write(tmp_path, body))


def test_a_concrete_age_inside_its_band_is_accepted(tmp_path):
    body = _BASE + '\nage_band = "AGE_25_29"\nage = 26\n'

    profile = load_profiles(_write(tmp_path, body))["sample"]

    assert profile.age == 26
    assert profile.age_band is AgeBand.AGE_25_29


def test_an_income_ratio_outside_its_band_is_rejected(tmp_path):
    body = _BASE + '\nincome_band = "UNDER_MEDIAN_60"\nincome_ratio = 120\n'

    with pytest.raises(ProfileDeclarationError, match="구간"):
        load_profiles(_write(tmp_path, body))


def test_an_undisclosed_income_cannot_carry_a_ratio(tmp_path):
    """그 값이 요청에 실리면 '밝히지 않음'이 특정 소득으로 바뀐다."""
    body = _BASE + '\nincome_band = "UNDISCLOSED"\nincome_ratio = 60\n'

    with pytest.raises(ProfileDeclarationError, match="밝히지 않는다"):
        load_profiles(_write(tmp_path, body))


def test_a_band_without_a_concrete_value_is_allowed(tmp_path):
    """그 칸을 모르는 사용자이고, 모르는 것을 모른 채로 두는 것이 재려는 것 중 하나다."""
    body = _BASE + '\nage_band = "AGE_25_29"\n'

    profile = load_profiles(_write(tmp_path, body))["sample"]

    assert profile.age is None
    assert profile.to_search_profile().age is None


def test_an_unknown_enum_word_is_rejected(tmp_path):
    body = _BASE + '\nemployment_status = "백수"\n'

    with pytest.raises(ProfileDeclarationError, match="허용되는 값"):
        load_profiles(_write(tmp_path, body))


def test_a_profile_without_an_intent_is_rejected(tmp_path):
    body = '[profiles.sample]\nlabel = "표본"\n'

    with pytest.raises(ProfileDeclarationError, match="intent"):
        load_profiles(_write(tmp_path, body))


def test_an_empty_declaration_is_rejected(tmp_path):
    """프로필 없이 돌린 회차는 사용자마다 답이 달라지는지를 재지 못한다."""
    with pytest.raises(ProfileDeclarationError, match="하나도 없다"):
        load_profiles(_write(tmp_path, "[profiles]\n"))


def test_the_search_profile_keeps_blanks_blank(tmp_path):
    """비운 칸을 기본값으로 채우면 `확인 필요`가 나오는 자리가 사라진다."""
    body = _BASE + '\nage_band = "AGE_25_29"\nage = 25\n'

    search = load_profiles(_write(tmp_path, body))["sample"].to_search_profile()

    assert search.age == 25
    assert search.region is None
    assert search.education is None
    assert search.employment is None
    assert search.income is None


def test_the_search_profile_uses_the_first_residence_region(tmp_path):
    """검색이 받는 칸이 하나다 — 그 한계를 매핑이 드러내고 선언이 감당한다."""
    body = _BASE + '\nresidence_regions = ["11", "41"]\n'

    search = load_profiles(_write(tmp_path, body))["sample"].to_search_profile()

    assert search.region == "11"


def test_enum_words_reach_the_search_profile(tmp_path):
    """규칙이 생기는 날 아무 낱말도 맞지 않으면 모든 자격이 `확인 필요`로 떨어진다."""
    body = _BASE + '\nemployment_status = "UNEMPLOYED"\n'

    profile = load_profiles(_write(tmp_path, body))["sample"]

    assert profile.employment_status is EmploymentStatus.UNEMPLOYED
    assert profile.to_search_profile().employment == "미취업"


def test_the_income_ratio_is_a_median_percentage_not_an_amount(tmp_path):
    """검색 API의 `income`은 기준 중위소득 비율이고, 금액으로 읽으면 판정이 뒤집힌다."""
    body = _BASE + '\nincome_band = "UNDER_MEDIAN_60"\nincome_ratio = 60\n'

    search = load_profiles(_write(tmp_path, body))["sample"].to_search_profile()

    assert search.income == 60.0
