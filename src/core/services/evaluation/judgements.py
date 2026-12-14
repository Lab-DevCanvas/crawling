"""
사람이 매긴 판정들을 **질문별 정답으로 접는다.**

역할/범위: 판정 목록을 받아 적합·부적합·충돌로 가른다. 어디에 담는지는 저장소가, 척도의 값과
적합의 경계는 선언이 소유한다. 저장소에 접근하지 않으므로 데이터베이스 없이 검증된다. 설계는
docs/evaluation-platform.md 3절.

## 충돌을 덮어쓰지 않는다

같은 항목을 두 사람이 다르게 매기면 **둘 다 남기고 충돌로 표시한다.** 나중 판정이 이기게 하면
의견이 갈렸다는 사실이 사라지는데, 그 사실 자체가 정보다 — **갈리는 항목은 질문이 모호하다는
신호**이고, 질문을 고치면 그 뒤의 모든 회차가 함께 나아진다.

충돌한 항목은 적합도 부적합도 아니다. 지표에서는 **미판정과 같이 다루고**(판정이 정해지지
않았으므로) 그 수를 따로 센다 — 미판정은 "아직 안 봤다"이고 충돌은 "봤는데 갈렸다"라서 사람이
할 일이 다르다. 전자는 더 보는 것이고 후자는 질문을 고치는 것이다.

## 같은 사람이 다시 매긴 것은 충돌이 아니다

생각이 바뀌어 고치는 것은 정상이다. 그래서 **사람마다 마지막 판정 하나**만 세고, 그 뒤에 사람
사이를 견준다. 그러지 않으면 자기 판정을 고친 사람이 자기와 충돌한다.

사람을 가르는 이름은 **다듬어서** 쓴다(양 끝 공백을 떼고 대소문자를 접는다). 이름은 쓴 사람이
적는 값이라 `Kim`과 `kim `이 같은 사람인데, 그대로 비교하면 **자기 판정을 고친 것이 충돌로
남는다.** 반대로 빈 이름은 거절한다 — 빈 이름을 한 사람으로 세면 서로 다른 사람의 판정이
하나로 합쳐져 **의견이 갈린 사실이 사라진다.**

## 충돌의 기준은 적합·부적합이다

지금 척도는 이분이라 "다르게 매겼다"와 "적합·부적합이 갈렸다"가 같다. 다섯 단계 척도를 켜면
갈린다 — 4와 5는 다른 값이지만 둘 다 적합이다. 그때 그것을 충돌로 볼지는 척도를 켜는 결정과
함께 정해야 하므로, 여기서는 **적합의 경계로만** 가른다.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from src.shared.config.judgement_scales import Scale
from src.shared.errors.base import ValidationError


@dataclass(frozen=True)
class Judgement:
    """판정 하나. 화면이 받아 저장소에 담고, 이 모듈이 접는다."""

    question_id: str
    item_id: str
    #: 척도 이름. 값만 담으면 척도를 바꿀 때 옛 판정의 뜻을 알 수 없다.
    scale: str
    value: str
    #: 왜 그렇게 판정했는가. 없으면 석 달 뒤에 되짚을 수 없다.
    rationale: str
    #: 판정자 이름. 인증이 없으므로 **자기 신고**다(설계 3.2절).
    judged_by: str
    judged_at: datetime


@dataclass(frozen=True)
class FoldedQuestion:
    """질문 하나에 대해 접힌 결과."""

    question_id: str
    relevant: frozenset[str]
    irrelevant: frozenset[str]
    #: 사람 사이에 판정이 갈린 항목. 적합도 부적합도 아니다.
    conflicted: frozenset[str]

    def settled(self) -> frozenset[str]:
        return self.relevant | self.irrelevant


class JudgementError(ValidationError):
    """접을 수 없는 판정이 들어왔다."""

    code = "EVALUATION_JUDGEMENT"


def person(judged_by: str) -> str:
    """판정자를 가르는 이름. 양 끝 공백을 떼고 대소문자를 접는다(머리말 참고)."""
    name = judged_by.strip().casefold()
    if not name:
        raise JudgementError(
            "판정자 이름이 비어 있다 — 빈 이름을 한 사람으로 세면 서로 다른 사람의 판정이"
            " 하나로 합쳐져 의견이 갈린 사실이 사라진다"
        )
    return name


def _latest_per_person(judgements: Iterable[Judgement]) -> dict[str, list[Judgement]]:
    """사람별 마지막 판정. 같은 사람이 고친 것은 충돌이 아니다(머리말 참고).

    같은 시각의 판정을 **여럿 돌려준다.** 하나만 고르면 그 고름이 입력 순서에 좌우되고, 같은
    증거로 돌린 두 회차가 다른 정답집을 쓰게 된다 — 같은 시각에 다른 값이 들어온 것은 접을 수
    없는 상태이고, 뒤의 비교가 그것을 충돌로 본다.
    """
    latest: dict[str, list[Judgement]] = {}
    for judgement in judgements:
        name = person(judgement.judged_by)
        current = latest.get(name)
        if current is None or judgement.judged_at > current[0].judged_at:
            latest[name] = [judgement]
        elif judgement.judged_at == current[0].judged_at:
            current.append(judgement)
    return latest


def fold(judgements: Iterable[Judgement], *, scale: Scale) -> tuple[FoldedQuestion, ...]:
    """판정들을 질문별로 접는다.

    선언된 척도와 **다른 척도로 매긴 판정은 세지 않는다.** 척도가 바뀌면 옛 판정의 값은 새 척도에서
    무슨 뜻인지 알 수 없고, 짐작해 섞으면 그 짐작이 정답집에 들어간다. 그 판정들은 남아 있으므로
    척도를 바꿀 때 다시 매길 수 있다.
    """
    grouped: dict[str, dict[str, list[Judgement]]] = {}
    for judgement in judgements:
        if judgement.scale != scale.name:
            continue
        grouped.setdefault(judgement.question_id, {}).setdefault(judgement.item_id, []).append(
            judgement
        )

    folded: list[FoldedQuestion] = []
    for question_id in sorted(grouped):
        relevant: set[str] = set()
        irrelevant: set[str] = set()
        conflicted: set[str] = set()
        for item_id, entries in grouped[question_id].items():
            verdicts = {
                scale.is_positive(judgement.value)
                for judgements_at_once in _latest_per_person(entries).values()
                for judgement in judgements_at_once
            }
            if len(verdicts) != 1:
                conflicted.add(item_id)
            elif verdicts.pop():
                relevant.add(item_id)
            else:
                irrelevant.add(item_id)
        folded.append(
            FoldedQuestion(
                question_id=question_id,
                relevant=frozenset(relevant),
                irrelevant=frozenset(irrelevant),
                conflicted=frozenset(conflicted),
            )
        )
    return tuple(folded)


def missing_rationale(judgements: Iterable[Judgement]) -> tuple[Judgement, ...]:
    """사유가 비어 있는 판정.

    막는 자리를 화면 하나로 두지 않는 이유: 화면이 아닌 길로 들어온 판정도 있을 수 있고, 사유
    없는 판정은 **틀렸는지 확인할 방법이 없는 정답**이 된다.
    """
    return tuple(j for j in judgements if not j.rationale.strip())
