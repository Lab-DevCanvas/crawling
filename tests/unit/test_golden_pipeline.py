"""골든셋 생성 파이프라인의 판정 규칙 계약.

이 파일이 고정하는 것 넷이다 — 전부 **틀린 방향으로 가면 사용자가 비용을 치르는** 자리다.

- **지어낸 조건으로 판정하지 않는다.** 인용이 원문에 없으면 그 조건을 버리고 세어 남긴다.
  버리지 않으면 존재하지 않는 조건 때문에 제외된 공고를 사용자가 보지 못한다.
- **조건을 뽑지 못한 공고를 충족으로 올리지 않는다.** 올리면 조건을 전혀 못 뽑은 공고가 전부
  "자격 충족"이 되고, 그것이 가장 비싼 거짓이다.
- **우대를 필수로 세지 않는다.** 세면 맞는 공고가 제외되고, 그 제외가 검색 탓으로 읽힌다.
- **왜 판정할 수 없었는지를 원문 탓과 프로필 탓으로 가른다.** 섞으면 무엇을 더 수집해야 하고
  무엇을 사용자에게 물어야 하는지 알 수 없다.
"""

from __future__ import annotations

from src.core.services.evaluation.golden_pipeline import (
    build_label,
    judge_condition,
    judge_eligibility,
    quote_is_in_source,
)
from src.core.services.evaluation.profiles import EvaluationProfile
from src.core.types.account.enums import AgeBand, EmploymentStatus
from src.core.types.golden_extraction import ExtractedCondition, ExtractedLabel

SOURCE = "지원 대상: 만 19~34세 서울 거주 미취업 청년. 소득 기준 중위 60% 이하."


def _profile(**overrides: object) -> EvaluationProfile:
    base: dict[str, object] = {
        "profile_id": "p1",
        "label": "26세 서울 미취업",
        "intent": "기준 케이스",
        "age_band": AgeBand.AGE_25_29,
        "age": 26,
        "residence_regions": ("11",),
        "employment_status": EmploymentStatus.UNEMPLOYED,
    }
    base.update(overrides)
    return EvaluationProfile(**base)  # type: ignore[arg-type]


def _condition(**overrides: object) -> ExtractedCondition:
    base: dict[str, object] = {
        "kind": "age",
        "text": "만 19~34세",
        "quote": "지원 대상: 만 19~34세",
        "min_age": 19,
        "max_age": 34,
    }
    base.update(overrides)
    return ExtractedCondition(**base)  # type: ignore[arg-type]


# --- 인용 대조 ----------------------------------------------------------------


def test_a_quote_must_appear_verbatim():
    """느슨하게 하면 '원문에 비슷한 말이 있다'를 통과시키고, 그것은 대조가 아니다."""
    assert quote_is_in_source("만 19~34세", SOURCE)
    assert not quote_is_in_source("만 19~39세", SOURCE)
    assert not quote_is_in_source("", SOURCE)


def test_whitespace_differences_do_not_break_the_match():
    assert quote_is_in_source("지원 대상:   만 19~34세", SOURCE)


def test_a_condition_whose_quote_is_absent_is_discarded_and_counted():
    """조용히 버리면 '조건이 없는 공고'와 '조건을 지어낸 추출'이 같은 모양이 된다."""
    label = ExtractedLabel(conditions=(_condition(quote="원문에 없는 말"),))

    outcome = judge_eligibility(label, _profile(), source_text=SOURCE)

    assert outcome.discarded == 1
    assert outcome.verdict == "unknown", "비교한 조건이 하나도 없다"


# --- 조건별 판정 ---------------------------------------------------------------


def test_an_age_inside_the_bounds_is_met_and_outside_is_unmet():
    inside = judge_condition(_condition(), _profile(age=26))
    below = judge_condition(_condition(), _profile(age=18, age_band=None))
    above = judge_condition(_condition(), _profile(age=35, age_band=None))

    assert (inside, below, above) == ("met", "unmet", "unmet")


def test_the_age_bounds_are_inclusive():
    """경계를 배제하면 만 19세와 만 34세가 제외되고, 그 둘이 티켓이 노린 경계다."""
    assert judge_condition(_condition(), _profile(age=19, age_band=None)) == "met"
    assert judge_condition(_condition(), _profile(age=34, age_band=None)) == "met"


def test_an_age_condition_without_a_profile_age_is_unknown():
    assert judge_condition(_condition(), _profile(age=None, age_band=None)) == "unknown"


def test_a_region_condition_accepts_a_code_or_a_name():
    """한쪽만 받으면 다른 쪽이 전부 `확인 필요`가 되면서 그 사실이 보이지 않는다."""
    by_code = _condition(kind="region", text="서울 거주", quote="서울 거주", regions=("11",))
    by_name = _condition(
        kind="region", text="서울 거주", quote="서울 거주", regions=("서울특별시",)
    )

    assert judge_condition(by_code, _profile(residence_regions=("11",))) == "met"
    assert judge_condition(by_name, _profile(residence_regions=("서울특별시",))) == "met"


def test_a_region_code_matches_its_sub_district():
    """행정구역 코드는 상위 구역이 앞에 온다 — `11`이 `11110`을 덮는다."""
    condition = _condition(kind="region", text="서울", quote="서울 거주", regions=("11",))

    assert judge_condition(condition, _profile(residence_regions=("11110",))) == "met"


def test_a_different_region_is_unmet():
    condition = _condition(kind="region", text="서울", quote="서울 거주", regions=("11",))

    assert judge_condition(condition, _profile(residence_regions=("26",))) == "unmet"


def test_a_region_condition_without_a_declared_region_is_unknown():
    """거주지를 모르는 사용자에게 지역 요건을 단정하면 안 된다."""
    condition = _condition(kind="region", text="서울", quote="서울 거주", regions=("11",))

    assert judge_condition(condition, _profile(residence_regions=())) == "unknown"


def test_income_compares_the_median_ratio():
    condition = _condition(
        kind="income", text="중위 60% 이하", quote="소득 기준 중위 60% 이하", max_income_ratio=60
    )

    assert judge_condition(condition, _profile(income_ratio=60)) == "met"
    assert judge_condition(condition, _profile(income_ratio=61)) == "unmet"
    assert judge_condition(condition, _profile(income_ratio=None)) == "unknown"


def test_an_employment_condition_matches_one_of_its_alternatives():
    """한 조건 안의 대안은 OR이다."""
    condition = _condition(
        kind="employment",
        text="미취업 또는 취업준비",
        quote="미취업 청년",
        employment_words=("미취업", "취업준비"),
    )

    assert judge_condition(condition, _profile()) == "met"


def test_an_other_kind_is_never_compared():
    """비교한 척하면 그 조건의 판정이 늘 충족이 된다."""
    condition = _condition(kind="other", text="개인 참가만", quote="만 19~34세")

    assert judge_condition(condition, _profile()) == "unknown"


# --- 전체 판정 접기 ------------------------------------------------------------


def test_all_conditions_met_is_met():
    label = ExtractedLabel(
        purpose_match="match",
        conditions=(
            _condition(),
            _condition(kind="region", text="서울", quote="서울 거주", regions=("11",)),
        ),
    )

    assert judge_eligibility(label, _profile(), source_text=SOURCE).verdict == "met"


def test_one_unmet_condition_makes_the_whole_unmet():
    """필수 조건끼리는 AND다."""
    label = ExtractedLabel(
        conditions=(
            _condition(),
            _condition(kind="region", text="부산", quote="서울 거주", regions=("26",)),
        )
    )

    outcome = judge_eligibility(label, _profile(), source_text=SOURCE)

    assert outcome.verdict == "unmet"
    assert outcome.unmet == ("부산",)


def test_one_unknown_condition_makes_the_whole_unknown():
    label = ExtractedLabel(
        conditions=(
            _condition(),
            _condition(
                kind="income",
                text="중위 60% 이하",
                quote="소득 기준 중위 60% 이하",
                max_income_ratio=60,
            ),
        )
    )

    outcome = judge_eligibility(label, _profile(income_ratio=None), source_text=SOURCE)

    assert outcome.verdict == "unknown"
    assert any("소득" in reason for reason in outcome.missing_in_profile)


def test_no_comparable_condition_is_unknown_not_met():
    """조건을 전혀 못 뽑은 공고가 전부 '자격 충족'이 되는 것이 가장 비싼 거짓이다."""
    outcome = judge_eligibility(ExtractedLabel(), _profile(), source_text=SOURCE)

    assert outcome.verdict == "unknown"
    assert outcome.missing_in_source, "왜 판정할 수 없었는지를 적는다"


def test_a_preference_condition_does_not_decide_eligibility():
    """우대를 필수로 세면 맞는 공고가 제외되고, 그 제외가 검색 탓으로 읽힌다."""
    label = ExtractedLabel(
        conditions=(
            _condition(),
            _condition(
                kind="region",
                text="부산 거주 우대",
                quote="서울 거주",
                regions=("26",),
                required=False,
            ),
        )
    )

    assert judge_eligibility(label, _profile(), source_text=SOURCE).verdict == "met"


def test_source_and_profile_gaps_are_reported_separately():
    """섞으면 무엇을 더 수집하고 무엇을 물어야 하는지 알 수 없다 — 티켓이 요구한 구별이다."""
    label = ExtractedLabel(
        source_incomplete=("소득 기준 — 첨부파일 참조",),
        conditions=(
            _condition(),
            _condition(
                kind="education",
                text="대학 재학",
                quote="만 19~34세",
                education_words=("대학재학",),
            ),
        ),
    )

    outcome = judge_eligibility(label, _profile(education_stage=None), source_text=SOURCE)

    assert outcome.missing_in_source == ("소득 기준 — 첨부파일 참조",)
    assert any("학력" in reason for reason in outcome.missing_in_profile)


# --- 라벨로 바꾸기 -------------------------------------------------------------


def test_a_purpose_quote_absent_from_the_source_drops_the_purpose_to_unknown():
    """거치지 않으면 '이 공고가 질문에 맞다'는 판정이 지어낸 구절에 기댄다."""
    label = ExtractedLabel(
        purpose_match="match",
        purpose_reason="주거 지원이다",
        purpose_quote="원문에 없는 말",
        conditions=(_condition(),),
    )

    record = build_label(
        question_id="q1", item_id="bokjiro:B1", label=label, profile=_profile(), source_text=SOURCE
    )

    assert record.purpose_match == "unknown"
    assert "확인 필요로 내렸다" in record.reason


def test_a_grounded_purpose_survives():
    label = ExtractedLabel(
        purpose_match="match",
        purpose_reason="주거 지원이다",
        purpose_quote="만 19~34세",
        conditions=(_condition(),),
    )

    record = build_label(
        question_id="q1", item_id="bokjiro:B1", label=label, profile=_profile(), source_text=SOURCE
    )

    assert record.purpose_match == "match"
    assert "만 19~34세" in record.quotes


def test_only_verifiable_quotes_are_kept():
    """없는 근거를 든 라벨이 표에 남으면 사람의 시간을 쓴다."""
    label = ExtractedLabel(
        purpose_match="match",
        purpose_quote="만 19~34세",
        evidence_quotes=("서울 거주", "원문에 없는 말"),
        conditions=(_condition(),),
    )

    record = build_label(
        question_id="q1", item_id="bokjiro:B1", label=label, profile=_profile(), source_text=SOURCE
    )

    assert "원문에 없는 말" not in record.quotes
    assert "서울 거주" in record.quotes


def test_a_machine_label_says_it_is_a_machine_label():
    """사람이 손댄 라벨을 다음 생성 회차가 덮지 않게 하는 표식이다."""
    record = build_label(
        question_id="q1",
        item_id="bokjiro:B1",
        label=ExtractedLabel(),
        profile=_profile(),
        source_text=SOURCE,
    )

    assert record.origin == "machine"
    assert record.is_human_owned() is False


def test_the_same_quote_is_not_counted_twice():
    """모델은 원문이 짧으면 목적 인용과 근거 구절에 같은 문장을 올린다 — 그대로 두면 분모가
    같은 사실을 두 번 세고, 포함률이 그만큼 낮아져 그 낮음이 검색 탓으로 읽힌다."""
    label = ExtractedLabel(
        purpose_match="match",
        purpose_quote="만 19~34세",
        evidence_quotes=("만 19~34세", "서울 거주"),
        conditions=(_condition(),),
    )

    record = build_label(
        question_id="q1", item_id="bokjiro:B1", label=label, profile=_profile(), source_text=SOURCE
    )

    assert record.quotes == ("만 19~34세", "서울 거주")
