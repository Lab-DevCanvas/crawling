"""
골든셋 생성 파이프라인의 **판정하는 쪽** — 순수 로직.

역할/범위: 모델이 뽑아 온 조건을 프로필과 비교해 자격을 판정하고, 인용이 원문에 실제로 있는지
걸러내고, 질문 단위의 필수 근거를 모은다. 뽑는 일은 Port 뒤에 있고
(`src/core/ports/golden_labeler.py`), 후보를 모으는 일은 `candidate_terms.py`가, 담는 일은
저장소가 한다.

## 역할 분담 — 모델은 뽑고 코드는 비교한다

티켓이 정한 분담이다. 그 분담이 중요한 이유는 재현성이다 — 비교를 모델이 하면 같은 입력에
같은 판정이 나오지 않고, 그러면 라벨이 흔들려 **회차 간 차이가 코드 탓인지 라벨 탓인지**
가릴 수 없다. 비교를 코드가 하면 같은 추출에서 같은 라벨이 나온다.

## 인용이 원문에 없으면 그 조건을 버린다

모델이 지어낸 조건으로 자격을 판정하면, 사용자는 존재하지 않는 조건 때문에 제외된 공고를
보지 못한다. 그래서 조건마다 붙은 구절이 본문에 **그대로** 있는지 먼저 본다 — 공백만 맞춰
비교한다. 그보다 느슨하게 하면 "원문에 비슷한 말이 있다"를 통과시키고, 그것은 대조가 아니다.

버린 조건은 **세어 남긴다.** 조용히 버리면 "조건이 없는 공고"와 "조건을 지어낸 추출"이 같은
모양이 되고, 둘 중 어느 쪽인지 모르면 추출기를 고칠 수 없다.

## 우대 조건을 필수로 세지 않는다

우대를 필수로 세면 자격이 과도하게 불충족으로 판정되고, 맞는 공고가 제외된다. 그 제외는
재현율을 깎는데 **원인이 검색이 아니라 라벨**이라 고칠 곳을 엉뚱하게 가리킨다.

## `확인 필요`가 가장 흔한 답이고, 그것이 옳다

조건 하나라도 판정할 수 없으면 전체가 `확인 필요`다. 충족으로 올리면 추정이 사실이 되고,
불충족으로 내리면 맞는 공고가 사라진다 — 둘 다 사용자가 비용을 치른다. 그리고 왜 판정할 수
없었는지를 **원문 탓과 프로필 탓으로 가른다**: 전자는 더 수집해야 하고 후자는 사용자에게
물어야 한다. 섞으면 무엇을 해야 하는지 알 수 없다.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from src.core.services.evaluation.profiles import (
    EDUCATION_WORDS,
    EMPLOYMENT_WORDS,
    EvaluationProfile,
)
from src.core.types.evaluation_label import EligibilityVerdict, ItemLabelRecord
from src.core.types.golden_extraction import ExtractedCondition, ExtractedLabel

#: 조건 하나의 판정. 전체 판정으로 접는 규칙은 `_fold`가 갖는다.
ConditionVerdict = Literal["met", "unmet", "unknown"]


def _normalize(value: str) -> str:
    """대조용 정규화 — 공백만 모은다. 느슨하게 하면 대조가 아니게 된다."""
    return " ".join(value.split())


def quote_is_in_source(quote: str, source_text: str) -> bool:
    """그 구절이 본문에 **그대로** 있는가. 빈 구절은 없는 것으로 본다."""
    cleaned = _normalize(quote)
    return bool(cleaned) and cleaned in _normalize(source_text)


def _age(condition: ExtractedCondition, profile: EvaluationProfile) -> ConditionVerdict:
    if condition.min_age is None and condition.max_age is None:
        return "unknown"
    if profile.age is None:
        return "unknown"
    if condition.min_age is not None and profile.age < condition.min_age:
        return "unmet"
    if condition.max_age is not None and profile.age > condition.max_age:
        return "unmet"
    return "met"


def _region(condition: ExtractedCondition, profile: EvaluationProfile) -> ConditionVerdict:
    """거주 지역 조건.

    코드와 이름을 둘 다 받아들인다 — 추출이 "서울특별시"를 돌려줄 수도 `11`을 돌려줄 수도
    있고, 한쪽만 받으면 다른 쪽이 전부 `확인 필요`가 되면서 그 사실이 보이지 않는다.
    대조는 **접두사**로 한다: 행정구역 코드는 상위 구역이 앞에 오므로 `11`이 `11110`을 덮는다.
    """
    if not condition.regions:
        return "unknown"
    if not profile.residence_regions:
        return "unknown"
    wanted = [_normalize(region) for region in condition.regions if _normalize(region)]
    if not wanted:
        return "unknown"
    for mine in profile.residence_regions:
        for region in wanted:
            if mine.startswith(region) or region.startswith(mine):
                return "met"
    return "unmet"


def _income(condition: ExtractedCondition, profile: EvaluationProfile) -> ConditionVerdict:
    if condition.max_income_ratio is None:
        return "unknown"
    if profile.income_ratio is None:
        return "unknown"
    return "met" if profile.income_ratio <= condition.max_income_ratio else "unmet"


def _words(wanted: Sequence[str], mine: str | None) -> ConditionVerdict:
    """낱말 조건. 하나라도 맞으면 충족이다(한 조건 안의 대안은 OR)."""
    cleaned = [_normalize(word) for word in wanted if _normalize(word)]
    if not cleaned:
        return "unknown"
    if not mine:
        return "unknown"
    return "met" if any(word in mine or mine in word for word in cleaned) else "unmet"


def judge_condition(
    condition: ExtractedCondition,
    profile: EvaluationProfile,
) -> ConditionVerdict:
    """조건 하나를 프로필과 비교한다. 비교할 수 없으면 `확인 필요`다."""
    if condition.kind == "age":
        return _age(condition, profile)
    if condition.kind == "region":
        return _region(condition, profile)
    if condition.kind == "income":
        return _income(condition, profile)
    if condition.kind == "education":
        mine = EDUCATION_WORDS[profile.education_stage] if profile.education_stage else None
        return _words(condition.education_words, mine)
    if condition.kind == "employment":
        mine = EMPLOYMENT_WORDS[profile.employment_status] if profile.employment_status else None
        return _words(condition.employment_words, mine)
    # `other`는 비교하지 않는다. 비교한 척하면 그 조건의 판정이 늘 충족이 된다.
    return "unknown"


#: 조건의 종류를 사람이 읽는 이름으로. 왜 판정할 수 없었는지를 적을 때 쓴다.
_KIND_WORDS: dict[str, str] = {
    "age": "나이",
    "region": "지역",
    "education": "학력",
    "employment": "고용 상태",
    "income": "소득",
    "other": "기타 조건",
}


@dataclass(frozen=True)
class EligibilityOutcome:
    """자격 판정과, 그렇게 판정한 이유의 재료."""

    verdict: EligibilityVerdict
    #: 원문에 그 조건이 없어서 판정하지 못한 것.
    missing_in_source: tuple[str, ...] = ()
    #: 프로필에 그 값이 없어서 판정하지 못한 것.
    missing_in_profile: tuple[str, ...] = ()
    #: 인용이 원문에 없어서 **버린** 조건의 수. 0이 아니면 추출기를 봐야 한다.
    discarded: int = 0
    #: 불충족으로 판정된 조건의 서술.
    unmet: tuple[str, ...] = ()


def judge_eligibility(
    label: ExtractedLabel,
    profile: EvaluationProfile,
    *,
    source_text: str,
) -> EligibilityOutcome:
    """추출한 조건을 프로필과 비교해 자격을 판정한다(티켓 ⑤단계).

    접수 상태는 **여기서 정하지 않는다** — 마감은 움직이므로 회차가 그 자리에서 날짜를
    비교한다(`rag_run._intake`). 라벨에 담으면 라벨을 만든 날의 상태가 굳는다.
    """
    missing_source = list(label.source_incomplete)
    missing_profile: list[str] = []
    unmet: list[str] = []
    discarded = 0
    saw_met = False
    for condition in label.conditions:
        if not quote_is_in_source(condition.quote, source_text):
            # 지어낸 조건으로 판정하면 존재하지 않는 조건 때문에 제외된 공고를 사용자가 보지
            # 못한다. 버리되 **세어 남긴다**(머리말).
            discarded += 1
            continue
        if not condition.required:
            # 우대 조건은 자격을 가르지 않는다. 필수로 세면 맞는 공고가 제외된다.
            continue
        verdict = judge_condition(condition, profile)
        if verdict == "unmet":
            unmet.append(condition.text)
        elif verdict == "unknown":
            word = _KIND_WORDS.get(condition.kind, condition.kind)
            # 비교할 값이 프로필에 없는 것과, 조건 자체가 비교 가능하게 뽑히지 않은 것을
            # 가른다 — 전자는 사용자에게 묻고 후자는 추출을 고친다.
            if _profile_lacks(condition, profile):
                missing_profile.append(f"{word} — 프로필에 값이 없다")
            else:
                missing_source.append(f"{word} — 원문에서 비교할 수 있게 뽑히지 않았다")
        else:
            saw_met = True

    if unmet:
        # 불충족이 하나라도 있으면 불충족이다. 필수 조건끼리는 AND이기 때문이다.
        return EligibilityOutcome(
            verdict="unmet",
            missing_in_source=tuple(missing_source),
            missing_in_profile=tuple(missing_profile),
            discarded=discarded,
            unmet=tuple(unmet),
        )
    if missing_source or missing_profile:
        return EligibilityOutcome(
            verdict="unknown",
            missing_in_source=tuple(missing_source),
            missing_in_profile=tuple(missing_profile),
            discarded=discarded,
        )
    if not saw_met:
        # 비교한 조건이 하나도 없으면 **충족이라고 말할 수 없다.** 충족으로 두면 조건을 전혀
        # 뽑지 못한 공고가 전부 "자격 충족"이 되고, 그것이 가장 비싼 거짓이다.
        return EligibilityOutcome(
            verdict="unknown",
            missing_in_source=tuple(missing_source) or ("필수 조건이 원문에서 뽑히지 않았다",),
            missing_in_profile=tuple(missing_profile),
            discarded=discarded,
        )
    return EligibilityOutcome(verdict="met", discarded=discarded)


def _profile_lacks(condition: ExtractedCondition, profile: EvaluationProfile) -> bool:
    """판정하지 못한 원인이 **프로필의 빈칸**인가."""
    if condition.kind == "age":
        return profile.age is None and (
            condition.min_age is not None or condition.max_age is not None
        )
    if condition.kind == "region":
        return not profile.residence_regions and bool(condition.regions)
    if condition.kind == "income":
        return profile.income_ratio is None and condition.max_income_ratio is not None
    if condition.kind == "education":
        return profile.education_stage is None and bool(condition.education_words)
    if condition.kind == "employment":
        return profile.employment_status is None and bool(condition.employment_words)
    return False


def build_label(
    *,
    question_id: str,
    item_id: str,
    label: ExtractedLabel,
    profile: EvaluationProfile,
    source_text: str,
) -> ItemLabelRecord:
    """추출 결과 하나를 담을 수 있는 라벨로 바꾼다(티켓 ⑤·⑥단계).

    목적 판정의 인용도 원문 대조를 거친다 — 거치지 않으면 "이 공고가 질문에 맞다"는 판정이
    지어낸 구절에 기대게 된다. 대조에 실패하면 목적을 `확인 필요`로 내린다.
    """
    eligibility = judge_eligibility(label, profile, source_text=source_text)
    purpose = label.purpose_match
    reason = label.purpose_reason
    if purpose != "unknown" and not quote_is_in_source(label.purpose_quote, source_text):
        purpose = "unknown"
        reason = f"{reason} (목적 판정의 인용을 원문에서 찾지 못해 확인 필요로 내렸다)".strip()
    # **같은 구절을 두 번 담지 않는다.** 모델은 목적 판정의 인용과 근거 구절에 같은 문장을
    # 자주 올리고(원문이 짧으면 고를 문장이 적다), 그대로 두면 **분모가 같은 사실을 두 번
    # 센다** — 포함률이 그만큼 낮아지고 그 낮음이 검색 탓으로 읽힌다. 순서는 보존한다.
    quotes = tuple(
        dict.fromkeys(
            quote
            for quote in (label.purpose_quote, *label.evidence_quotes)
            if quote_is_in_source(quote, source_text)
        )
    )
    if eligibility.unmet:
        reason = f"{reason} / 불충족: {', '.join(eligibility.unmet)}".strip(" /")
    if eligibility.discarded:
        reason = f"{reason} / 원문에 없는 인용 {eligibility.discarded}건을 버렸다".strip(" /")
    return ItemLabelRecord(
        question_id=question_id,
        item_id=item_id,
        purpose_match=purpose,
        eligibility=eligibility.verdict,
        reason=reason,
        quotes=quotes,
        missing_in_source=eligibility.missing_in_source,
        missing_in_profile=eligibility.missing_in_profile,
        origin="machine",
    )
