"""
정제 파이프라인의 지표 — 필드별 점수를 두 자로 나란히.

역할/범위: 사람이 표시한 정답과 추출 결과를 필드 단위로 견준다. 근거는
docs/evaluation-design.md 4.2절.

## 왜 두 자인가

**엄격**(정규화 후 정확히 일치)과 **느슨**(부분 일치에 절반 점수)을 나란히 둔다. 둘의 간격
자체가 진단이다 — 엄격만 낮으면 경계를 잘못 잡은 것이고, 둘 다 낮으면 값을 틀린 것이다. 한
자만 보면 그 구별이 사라지고, 고칠 곳을 찾는 데 쓸 수 없는 숫자가 된다.

## 둘 다 비어 있는 짝을 맞춤으로 세지 않는다

정답도 비어 있고 추출도 비운 짝은 **정밀도·재현율에서 빼고** 따로 센다. 섞으면 점수가 부풀고,
이 데이터에서 그 부풀림이 크다 — "나이 제한 없음"이나 "급여 미정"이 흔한 참값이라 비어 있는
칸이 많다. 공개 평가에서 **항상 비우는 베이스라인이 공식 지표로 0.57을 받은** 선례가 있다. 그
점수는 모델이 잘해서 나온 것이 아니라 지표가 비어 있는 짝을 세어서 나온 것이다.

그 대신 `correct_abstention_rate`를 둔다. 비워야 할 때 비우는 것은 실제로 좋은 성질이고, 그것은
**따로 보고될 때만** 의미를 갖는다.

## 정규화는 지표의 일부다

정답과 추출에 **똑같이** 적용한다. 한쪽에만 적용하면 오차가 부풀고, 과하게 적용하면 실제
오류를 가린다. 그래서 규칙을 바꾸면 `SCORER_VERSION`을 올린다 — 규칙이 다른 두 회차의 점수는
비교할 수 없고, 비교할 수 없다는 사실이 숫자에 적혀 있어야 한다.
"""

from __future__ import annotations

import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from src.core.types.evaluation import MetricSpec, MetricValue

#: 정규화와 분류 규칙의 판. 규칙을 바꾸면 올린다 — 회차 결과에 함께 적혀, 판이 다른 회차끼리
#: 점수를 견주는 일을 막는다.
SCORER_VERSION = 2

#: 범위를 나타내는 구분자. 정규화에서 하나로 모은다 — 원문에 어느 것이 오는지는 사이트가
#: 정하고, 그 차이로 "2026-01-01~02"와 "2026-01-01–02"가 다른 값이 되면 안 된다.
#:
#: 물결표(`~`)를 넣는 이유: 한국어 공고에서 기간의 구분자로 가장 흔하다. 대시만 모으면 같은
#: 기간이 구분자 차이로 틀린 추출이 되고, 그 오차는 정제가 아니라 정규화가 만든 것이다.
#: 전각 물결표는 NFKC가 먼저 `~`로 만든다.
_DASHES = "~‐‑‒–—―−－"

#: 값의 양 끝에서 떼는 문자. 가운데의 구두점은 떼지 않는다 — 값의 일부일 수 있다.
#:
#: 괄호를 떼지 않는 이유: 떼면 "(주)"와 "주"가 같은 값이 되고, 그러면 서로 다른 값이
#: **정답 일치로 센다.** 괄호는 한국 법인명에서 뜻을 갖는 글자다.
_EDGE = " \t\r\n.,;:·/|\"'"

#: 포함 관계를 부분 일치로 인정하는 최소 길이. 한 글자는 우연히 겹친다 — "서울특별시"와 "시",
#: "100"과 "0"은 포함 관계이지만 부분적으로 맞은 추출이 아니다. 한 글자만 막는 것으로 충분한 이유는
#: 이 도메인의 값(지역·기관·금액)에서 두 글자 이상이 우연히 한쪽에 들어 있는 일이 드물기 때문이다.
_PARTIAL_MIN_LENGTH = 2


class Outcome(StrEnum):
    """짝 하나의 분류. 이름은 공개 평가의 관례를 따른다."""

    CORRECT = "correct"
    PARTIAL = "partial"
    INCORRECT = "incorrect"
    #: 정답은 있는데 비웠다.
    MISSING = "missing"
    #: 정답은 없는데 채웠다.
    SPURIOUS = "spurious"
    #: 둘 다 비었다. 정밀도·재현율에서 **빠진다**.
    ABSTAINED = "abstained"


def normalize(value: str | None) -> str:
    """정답과 추출에 똑같이 적용하는 정규화."""
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", value)
    for dash in _DASHES:
        text = text.replace(dash, "-")
    # 내부 공백을 한 칸으로 모은다 — 줄바꿈으로 끊긴 값과 한 줄로 온 값을 같게 본다.
    text = " ".join(text.split())
    return text.strip(_EDGE).casefold()


@dataclass(frozen=True)
class FieldJudgement:
    """레코드 하나의 필드 하나에 대한 정답과 추출."""

    record_id: str
    field: str
    gold: str | None
    predicted: str | None


def classify(judgement: FieldJudgement) -> Outcome:
    """짝 하나를 분류한다.

    부분 일치의 기준은 **한쪽이 다른 쪽을 품되, 품히는 쪽이 한 글자보다 긴 것**이다. 임의의
    문자열 겹침으로 하지 않는 이유: 짧은 값끼리는 우연히 겹치고(지역명의 한 글자), 그러면 틀린
    추출이 절반 점수를 받는다. 길이 조건이 없으면 그 겹침이 그대로 들어온다 — "서울특별시"에
    "시"를, "100"에 "0"을 내놓은 추출이 절반을 받는다.
    """
    gold = normalize(judgement.gold)
    predicted = normalize(judgement.predicted)
    if not gold and not predicted:
        return Outcome.ABSTAINED
    if not gold:
        return Outcome.SPURIOUS
    if not predicted:
        return Outcome.MISSING
    if gold == predicted:
        return Outcome.CORRECT
    shorter = gold if len(gold) <= len(predicted) else predicted
    if len(shorter) >= _PARTIAL_MIN_LENGTH and (gold in predicted or predicted in gold):
        return Outcome.PARTIAL
    return Outcome.INCORRECT


def _counts(judgements: Sequence[FieldJudgement]) -> Counter[Outcome]:
    return Counter(classify(judgement) for judgement in judgements)


def _f1(precision: float, recall: float) -> float:
    if precision + recall == 0:
        return 0.0
    return 2 * precision * recall / (precision + recall)


def _scores(counts: Counter[Outcome], *, lenient: bool) -> tuple[float, float, float]:
    """정밀도·재현율·F1. `ABSTAINED`는 분모 양쪽에서 빠진다(머리말 참고)."""
    correct = counts[Outcome.CORRECT]
    partial = counts[Outcome.PARTIAL]
    credited = correct + (0.5 * partial if lenient else 0.0)
    # 채운 것 전부 / 정답이 있던 것 전부.
    actual = correct + partial + counts[Outcome.INCORRECT] + counts[Outcome.SPURIOUS]
    possible = correct + partial + counts[Outcome.INCORRECT] + counts[Outcome.MISSING]
    precision = credited / actual if actual else 0.0
    recall = credited / possible if possible else 0.0
    return precision, recall, _f1(precision, recall)


def _judged(judgements: Sequence[FieldJudgement]) -> int:
    """정밀도·재현율이 세는 짝의 수 — 둘 다 빈 짝은 제외다."""
    return sum(1 for j in judgements if classify(j) is not Outcome.ABSTAINED)


def field_f1(
    spec: MetricSpec, judgements: Sequence[FieldJudgement], *, lenient: bool
) -> MetricValue:
    """필드 짝 전체에 대한 F1(마이크로)과, 필드별·필드 평균(매크로)을 설명에 담는다.

    마이크로를 지표 값으로 쓰는 이유: 매크로는 짝이 몇 개뿐인 희귀 필드를 흔한 필드와 같은
    무게로 센다. 그러면 희귀 필드 하나가 흔들릴 때 전체가 흔들리고, 관문이 잡음에 반응한다.
    매크로는 **설명에** 둔다 — 흔한 필드가 희귀 필드의 붕괴를 가리는지는 그쪽이 말한다.
    """
    overall = _counts(judgements)
    precision, recall, f1 = _scores(overall, lenient=lenient)

    by_field: dict[str, float] = {}
    grouped: dict[str, list[FieldJudgement]] = {}
    for judgement in judgements:
        grouped.setdefault(judgement.field, []).append(judgement)
    for name, group in grouped.items():
        by_field[name] = round(_scores(_counts(group), lenient=lenient)[2], 4)
    macro = sum(by_field.values()) / len(by_field) if by_field else 0.0

    worst = dict(sorted(by_field.items(), key=lambda item: item[1])[:5])
    return MetricValue(
        spec=spec,
        value=f1,
        sample_size=_judged(judgements),
        detail={
            "정밀도": round(precision, 4),
            "재현율": round(recall, 4),
            "필드평균": round(macro, 4),
            "가장_나쁜_필드": worst,
            "채점기판": SCORER_VERSION,
        },
    )


def correct_abstention_rate(spec: MetricSpec, judgements: Sequence[FieldJudgement]) -> MetricValue:
    """정답이 비어 있을 때 추출도 비운 비율.

    분모는 **정답이 비어 있던 짝**이다. 이 숫자가 낮으면 추출이 없는 값을 지어내고 있다는 뜻이고,
    그것은 F1만 봐서는 보이지 않는다 — 지어낸 값은 `SPURIOUS`로 정밀도만 깎는데, 흔한 필드의
    정답이 많으면 그 영향이 묻힌다.
    """
    empty_gold = [j for j in judgements if not normalize(j.gold)]
    if not empty_gold:
        return MetricValue(
            spec=spec, value=0.0, sample_size=0, detail={"사유": "정답이 비어 있던 짝이 없다"}
        )
    abstained = sum(1 for j in empty_gold if classify(j) is Outcome.ABSTAINED)
    return MetricValue(
        spec=spec,
        value=abstained / len(empty_gold),
        sample_size=len(empty_gold),
        detail={"지어낸_짝": len(empty_gold) - abstained, "채점기판": SCORER_VERSION},
    )


def record_exact_match(spec: MetricSpec, judgements: Sequence[FieldJudgement]) -> MetricValue:
    """한 레코드의 모든 필드가 맞은 비율.

    **이 값만 보면 안 된다.** 필드가 수십 개인 스키마에서는 0에 가깝게 눌리고, 그러면 나아진
    것도 나빠진 것도 보이지 않는다. 그래도 두는 이유는 F1이 높은데 이 값이 바닥이면 "레코드마다
    다른 필드 하나가 틀린다"는 뜻이고, 그 모양은 F1만으로는 드러나지 않는다.
    """
    grouped: dict[str, list[FieldJudgement]] = {}
    for judgement in judgements:
        grouped.setdefault(judgement.record_id, []).append(judgement)
    # 정답이 전부 비어 있는 레코드는 빠진다. 두면 **늘 비우는 추출기가 그 레코드에서 만점을
    # 받는다** — 맞힌 것이 없는데도 "모든 필드가 맞았다"로 세어지기 때문이다. 비워야 할 때
    # 비우는 성질은 `correct_abstention_rate`가 따로 보고한다.
    grouped = {
        record_id: group
        for record_id, group in grouped.items()
        if any(normalize(j.gold) for j in group)
    }
    if not grouped:
        return MetricValue(
            spec=spec, value=0.0, sample_size=0, detail={"사유": "정답이 있는 레코드가 없다"}
        )
    clean = {Outcome.CORRECT, Outcome.ABSTAINED}
    matched = sum(1 for group in grouped.values() if all(classify(j) in clean for j in group))
    return MetricValue(
        spec=spec,
        value=matched / len(grouped),
        sample_size=len(grouped),
        detail={"어긋난_레코드": len(grouped) - matched, "채점기판": SCORER_VERSION},
    )
