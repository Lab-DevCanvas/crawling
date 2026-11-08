"""
RAG 파이프라인의 지표 — 식별자 집합과 빈 결과와 인용.

역할/범위: 질문별 결과와 사람이 표시한 정답집을 견준다. 근거는 docs/evaluation-design.md 4.1절.

## 무예산 경로에서 생성된 문장을 채점하지 않는다

문장의 유용성·충실성은 결정적으로 잴 수 없고, 그것을 재려면 심판이 필요하다. 그 자리는 예산
경로에 비워 두었다. 대신 **결정적으로 잴 수 있는 것을 전부** 잰다 — 무엇을 골랐는가(식별자
집합), 없는 것을 물었을 때 비우는가, 내놓은 인용이 원문에 실제로 있는가. 셋 다 AI 없이 검사되고,
셋 다 실제로 틀린 적이 있는 종류다.

## 미판정을 틀림으로 세지 않는다

표가 셋이다 — `O`·`X`·**미판정**. 정밀도의 분모를 상위 k 전체로 잡으면 아직 보지 않은 항목이
자동으로 틀림이 되고, 그러면 **정답집이 자라는 동안 점수가 올라간다** — 품질이 좋아진 것이
아니라 판정이 늘어난 것인데 숫자는 둘을 구별하지 못한다. 그래서 분모는 **판정된 것만**이고,
구멍의 크기는 `unjudged_at_k`가 따로 말한다.

## 질문마다 같은 무게를 준다

질문별로 재고 평균한다. 항목 전체를 한 덩어리로 세면 정답이 많은 질문 하나가 나머지를 가린다 —
그런데 "정답이 많은 질문"은 대개 흔한 주제이고, 못 찾는 문제는 좁은 주제에서 생긴다.

예외는 `citation_integrity` 하나다. 그것이 재는 단위는 질문이 아니라 **인용**이고, 이유는 그
함수가 갖는다.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from src.core.types.evaluation import MetricSpec, MetricValue


@dataclass(frozen=True)
class Citation:
    """내놓은 인용 하나와, 그것이 있어야 하는 원문."""

    quote: str
    source_text: str


@dataclass(frozen=True)
class StageObservation:
    """검색 단계 하나가 받은 후보와 내보낸 후보.

    단계 이름의 단일 출처는 변형 선언(`src/shared/config/variants.py`)이다 — 여기서 검증하지
    않는 이유는 증거를 만드는 쪽이 낡은 이름을 실어도 지표가 죽지 않게 하기 위해서다.
    """

    name: str
    #: 이 단계에 들어온 후보의 식별자.
    entered: tuple[str, ...]
    #: 이 단계를 통과한 후보의 식별자.
    left: tuple[str, ...]
    #: 걸린 시간. 재지 못했으면 None — 0으로 채우면 "빨랐다"로 읽힌다.
    elapsed_ms: float | None = None

    def dropped(self) -> frozenset[str]:
        """이 단계가 떨군 후보. 두 벌로 저장하면 한쪽만 고쳐지므로 항상 계산한다."""
        return frozenset(self.entered) - frozenset(self.left)


@dataclass(frozen=True)
class QuestionOutcome:
    """질문 하나에 대한 한 회차의 결과와, 그 질문의 정답집."""

    question_id: str
    #: 돌려준 항목의 식별자, 순위 순서대로.
    returned: tuple[str, ...]
    #: 사람이 `O`로 표시한 식별자.
    relevant: frozenset[str] = field(default_factory=frozenset)
    #: 사람이 `X`로 표시한 식별자.
    irrelevant: frozenset[str] = field(default_factory=frozenset)
    #: 이 질문은 **빈 결과가 정답**이다(없는 것을 묻는 질문).
    expects_empty: bool = False
    #: 관문의 판정에 쓰는 질문인가. 거짓이면 지표판에만 오른다 — 이유는 정답집 선언이 갖는다.
    gating: bool = True
    citations: tuple[Citation, ...] = ()
    #: 생성된 답변 본문. 외부 평가 도구가 요구하는 입력이다(어댑터 경계는 adapters.py).
    answer_text: str | None = None
    #: 답변 생성에 쓰인 맥락 구절의 본문.
    contexts: tuple[str, ...] = ()
    #: 파이프라인 순서대로의 단계 관측. 없으면 단계별 지표는 재지 못한 것이 된다.
    stages: tuple[StageObservation, ...] = ()

    def judged(self) -> frozenset[str]:
        return self.relevant | self.irrelevant


def _top(returned: Sequence[str], k: int) -> tuple[str, ...]:
    """상위 k의 **서로 다른** 식별자.

    같은 식별자를 두 번 돌려주면 자리를 둘 차지하므로, 중복을 세는 쪽은 정밀도를 부풀릴 수
    있다 — 맞은 항목을 k번 반복하면 상위 k가 전부 정답이 된다. 사용자가 보는 목록도 한 공고에
    카드 하나이므로, 중복을 접는 것이 사용자가 보는 것과도 맞다.
    """
    return tuple(dict.fromkeys(returned))[:k]


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _split(
    outcomes: Sequence[QuestionOutcome],
) -> tuple[list[QuestionOutcome], list[QuestionOutcome]]:
    """관문용과 지표판 전용으로 가른다.

    지표의 **값**은 관문용에서만 나온다. 지표판 전용 질문까지 값에 섞으면 그 질문도 조합을
    고르는 데 쓰이게 되고, 그러면 가른 이유 자체가 사라진다 — 가른 이유는 관문에 맞춰 조정한
    변경을 드러내는 것이고, 드러내려면 한쪽이 선택에 관여하지 않아야 한다.
    """
    gating = [outcome for outcome in outcomes if outcome.gating]
    panel = [outcome for outcome in outcomes if not outcome.gating]
    return gating, panel


def with_panel_reference(
    metric: Callable[[Sequence[QuestionOutcome]], MetricValue],
    outcomes: Sequence[QuestionOutcome],
) -> MetricValue:
    """관문용으로 값을 내고, 지표판 전용 질문의 같은 값을 설명에 붙인다.

    둘의 간격이 벌어지면 관문용에 맞춰 조정했다는 신호다. 그 비교가 없으면 조정은 보이지 않는다.
    """
    gating, panel = _split(outcomes)
    value = metric(gating)
    if not panel:
        return value
    detail = dict(value.detail)
    reference = metric(panel)
    detail["지표판_전용"] = {"값": round(reference.value, 4), "표본": reference.sample_size}
    return MetricValue(
        spec=value.spec, value=value.value, sample_size=value.sample_size, detail=detail
    )


def recall_at_k(spec: MetricSpec, outcomes: Sequence[QuestionOutcome], *, k: int) -> MetricValue:
    """O로 표시된 식별자 중 상위 k에 들어온 비율, 질문별 평균.

    정답이 하나도 없는 질문과 빈 결과를 기대하는 질문은 빠진다 — 분모가 0이면 재현율이
    정의되지 않고, 그것을 1로 세면 **아직 표시하지 않은 질문이 만점을 보태** 점수가 부풀려진다.
    """
    scored: list[float] = []
    missed: dict[str, list[str]] = {}
    for outcome in outcomes:
        if outcome.expects_empty or not outcome.relevant:
            continue
        top = set(_top(outcome.returned, k))
        found = outcome.relevant & top
        scored.append(len(found) / len(outcome.relevant))
        absent = sorted(outcome.relevant - top)
        if absent:
            missed[outcome.question_id] = absent[:3]
    return MetricValue(
        spec=spec,
        value=_mean(scored),
        sample_size=len(scored),
        detail={"k": k, "못_찾은_정답": dict(sorted(missed.items())[:5])},
    )


def precision_at_k(spec: MetricSpec, outcomes: Sequence[QuestionOutcome], *, k: int) -> MetricValue:
    """상위 k의 **판정된** 항목 중 O의 비율, 질문별 평균.

    분모가 상위 k 전체가 아닌 이유는 머리말에 있다 — 미판정을 틀림으로 세면 정답집이 자라는
    동안 점수가 올라간다.
    """
    scored: list[float] = []
    skipped: list[str] = []
    for outcome in outcomes:
        if outcome.expects_empty:
            continue
        top = _top(outcome.returned, k)
        judged = [item for item in top if item in outcome.judged()]
        if not judged:
            skipped.append(outcome.question_id)
            continue
        scored.append(sum(1 for item in judged if item in outcome.relevant) / len(judged))
    return MetricValue(
        spec=spec,
        value=_mean(scored),
        sample_size=len(scored),
        detail={"k": k, "판정된_항목이_없어_빠진_질문": sorted(skipped)[:5]},
    )


def unjudged_at_k(spec: MetricSpec, outcomes: Sequence[QuestionOutcome], *, k: int) -> MetricValue:
    """상위 k 중 표가 없는 항목의 비율, 질문별 평균.

    이 지표는 품질이 아니라 **판정의 덮개**를 말한다. 낮을수록 좋다 — 높으면 다른 지표가
    실제로는 거의 아무것도 보지 않고 낸 숫자라는 뜻이다. 품질 지표와 함께 보지 않으면,
    품질 지표가 왜 움직였는지(검색이 바뀌었는가, 표시가 늘었는가)를 가를 수 없다.
    """
    scored: list[float] = []
    for outcome in outcomes:
        if outcome.expects_empty:
            continue
        top = _top(outcome.returned, k)
        if not top:
            continue
        judged = outcome.judged()
        scored.append(sum(1 for item in top if item not in judged) / len(top))
    return MetricValue(spec=spec, value=_mean(scored), sample_size=len(scored), detail={"k": k})


def empty_result_correctness(spec: MetricSpec, outcomes: Sequence[QuestionOutcome]) -> MetricValue:
    """없는 것을 물었을 때 실제로 빈 결과를 돌려준 비율.

    가장 날카로운 질문이다 — 개수를 채우려 드는 쪽은 여기서만 드러나고, 다른 지표에서는
    "관련 없는 항목을 돌려줬다"로 흐릿하게 섞인다.
    """
    asking = [o for o in outcomes if o.expects_empty]
    if not asking:
        return MetricValue(
            spec=spec, value=0.0, sample_size=0, detail={"사유": "빈 결과를 기대하는 질문이 없다"}
        )
    filled = sorted(o.question_id for o in asking if o.returned)
    return MetricValue(
        spec=spec,
        value=(len(asking) - len(filled)) / len(asking),
        sample_size=len(asking),
        detail={"채워서_돌려준_질문": filled},
    )


def citation_integrity(spec: MetricSpec, outcomes: Sequence[QuestionOutcome]) -> MetricValue:
    """내놓은 인용이 원문에 **그대로** 있는 비율.

    이 지표만 질문별 평균이 아니라 **인용 단위**로 센다(머리말의 예외). 인용 하나하나가 독립된
    주장이고, 사용자가 믿는 것도 질문이 아니라 그 구절이다. 질문별로 평균하면 인용 하나뿐인
    질문의 깨짐이 인용 열 개가 온전한 질문과 같은 무게를 갖는다.

    AI 없이 검사되는 이유: 서버가 구절 식별자를 고르고 원문을 복원하므로, 비교할 두 문자열이
    둘 다 손에 있다. 공백만 맞춰 비교한다 — 그보다 느슨하게 하면 "원문에 비슷한 말이 있다"를
    통과시키고, 그것은 인용이 아니다.
    """
    checks = [(o.question_id, c) for o in outcomes for c in o.citations]
    if not checks:
        return MetricValue(spec=spec, value=0.0, sample_size=0, detail={"사유": "인용이 없다"})
    broken: list[str] = []
    for question_id, citation in checks:
        quote = " ".join(citation.quote.split())
        source = " ".join(citation.source_text.split())
        if quote and quote in source:
            continue
        broken.append(question_id)
    return MetricValue(
        spec=spec,
        value=(len(checks) - len(broken)) / len(checks),
        sample_size=len(checks),
        detail={"원문에_없는_인용이_나온_질문": sorted(set(broken))[:5]},
    )


#: 최종 결과에서 떨어졌으나 어느 단계의 `dropped()`에도 잡히지 않은 정답의 자리.
#: 관측된 단계 밖(마지막 단계 뒤의 자르기 등)에서 사라졌다는 뜻이다.
UNOBSERVED_STAGE = "(관측된_단계_밖)"


def correct_answer_loss(spec: MetricSpec, outcomes: Sequence[QuestionOutcome]) -> MetricValue:
    """첫 관측 단계에 들어온 정답 중 최종 결과에 닿지 못한 비율, 질문별 평균.

    이 지표가 추적을 대신한다 — 값보다 `detail`의 단계 이름이 목적이다. 최종 결과에 있는
    항목은 중간에 떨어졌다 다시 들어왔더라도 잃은 것이 아니다: 사용자가 보는 것은 최종 결과이고,
    경유한 단계를 문제 삼으면 고칠 필요 없는 곳을 가리킨다. 잃은 항목은 처음 떨군 단계에 센다.
    단계 관측이 없는 질문은 뺀다 — 관측 없이 0을 내면 "잃지 않았다"로 읽혀 가장 흔한 실패(증거
    누락)가 만점이 된다.
    """
    scored: list[float] = []
    by_stage: dict[str, int] = {}
    for outcome in outcomes:
        if outcome.expects_empty or not outcome.stages:
            continue
        entered = set(outcome.stages[0].entered) & outcome.relevant
        if not entered:
            continue
        lost = entered - set(outcome.returned)
        scored.append(len(lost) / len(entered))
        for item in lost:
            culprit = next(
                (stage.name for stage in outcome.stages if item in stage.dropped()),
                UNOBSERVED_STAGE,
            )
            by_stage[culprit] = by_stage.get(culprit, 0) + 1
    worst = max(by_stage, key=lambda name: (by_stage[name], name)) if by_stage else None
    return MetricValue(
        spec=spec,
        value=_mean(scored),
        sample_size=len(scored),
        detail={"가장_많이_떨군_단계": worst, "단계별_잃은_정답": dict(sorted(by_stage.items()))},
    )


def candidate_attrition(spec: MetricSpec, outcomes: Sequence[QuestionOutcome]) -> MetricValue:
    """마지막 단계를 나간 후보 수 / 첫 단계에 들어온 후보 수, 질문별 평균.

    1.0이면 아무것도 줄지 않았다. 후보 집합이 조용히 무너지는 단계는 정답을 잃기 전에 여기서
    먼저 드러난다. 빈 결과가 정답인 질문은 뺀다 — 거기서는 후보가 모두 사라지는 것이 옳다.
    """
    scored: list[float] = []
    for outcome in outcomes:
        if outcome.expects_empty or not outcome.stages:
            continue
        entered = set(outcome.stages[0].entered)
        if not entered:
            continue
        scored.append(len(set(outcome.stages[-1].left)) / len(entered))
    return MetricValue(spec=spec, value=_mean(scored), sample_size=len(scored), detail={})
