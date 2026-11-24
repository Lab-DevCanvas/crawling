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
from typing import Literal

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
class StageCall:
    """단계 하나의 **공급자 호출 하나** — 요청을 보낸 시점부터 응답을 모두 받은 시점까지.

    `StageObservation`과 왜 따로인가: 그쪽은 **후보를 떨구는** 자리를 재고 이쪽은 **공급자를
    부르는** 자리를 잰다. 둘은 겹치지 않는다 — 질의 해석과 답 생성은 후보를 떨구지 않으므로
    관측 단계에 없는데, 시간이 가장 많이 드는 곳이 바로 거기다. 한 모양에 억지로 합치면
    "들어온 것 = 나간 것"인 줄만 늘고 시간은 여전히 안 보인다.

    재시도를 **호출별로** 담는다. 합치면 "한 번에 느렸다"와 "두 번 시도했다"가 같은 숫자가
    되는데, 고칠 곳이 다르다.
    """

    stage: str
    #: 몇 번째 시도인가. 1부터 센다.
    attempt: int
    elapsed_ms: float


@dataclass(frozen=True)
class ResponseTiming:
    """사용자 요청부터 첫 답변·완료까지.

    **이것은 UI 시각이 아니다.** 티켓의 정의는 실제 화면에 글자가 보인 시점이지만, 그 시각은
    브라우저에만 있고 이 저장소에는 프런트가 없다. 그래서 서버가 스트림 이벤트를 내보낸 시각으로
    재고, **그 사실을 지표 설명에 적는다** — 적지 않으면 이 숫자가 사용자 체감으로 읽히고,
    네트워크와 렌더링 시간이 빠진 만큼 늘 낙관적이다.
    """

    #: 첫 답변 텍스트 이벤트를 내보낸 시각까지. 로딩 표시나 연결 이벤트는 세지 않는다.
    first_answer_ms: float | None = None
    #: 답변을 모두 내보낸 시각까지.
    complete_ms: float | None = None


@dataclass(frozen=True)
class EvidenceLabel:
    """골든셋이 **필수 근거**로 요구하는 구절 하나.

    `item_id`를 함께 담는 이유: 같은 구절이 여러 공고에 거의 같은 글로 나타난다("지원 대상:
    만 19~34세"). 어느 공고의 근거인지 적지 않으면 다른 공고의 같은 문장이 포함으로 세어진다.
    """

    evidence_id: str
    item_id: str
    quote: str


@dataclass(frozen=True)
class Claim:
    """답변에서 떼어낸 **사실 주장** 하나와, 그것이 전달된 문맥에 근거하는가.

    인사말·도입문은 여기 들어오지 않는다 — 검증할 사실이 없는 문장을 분모에 넣으면 주장률이
    답변의 말투에 따라 움직인다.
    """

    text: str
    #: 전달된 문맥에서 근거를 찾았는가.
    grounded: bool
    #: 문맥과 **모순되는가**. 근거 없음과 가른다 — 고칠 곳이 다르다(검색이 못 준 것과
    #: 모델이 뒤집어 읽은 것).
    contradicted: bool = False

    def unverifiable(self) -> bool:
        return not self.grounded or self.contradicted


@dataclass(frozen=True)
class FieldCheck:
    """추천 카드에 표시한 핵심 정보 한 칸이 원문과 맞는가."""

    #: 무엇을 표시한 칸인가 — 마감일·신청자격·지원혜택·공고링크.
    field: str
    #: 원문과 같거나 원문에서 확인되는가. 거짓이면 오류로 센다.
    matches_source: bool


@dataclass(frozen=True)
class CardJudgement:
    """상위 결과에 **실제로 표시된** 공고 카드 하나에 대한 판정.

    셋을 따로 받는 이유(목적 적합·접수 상태·자격): 한 값으로 합치면 "마감된 것을 보여 줬다"와
    "자격이 안 맞는 것을 보여 줬다"가 같은 숫자가 되는데, 전자는 신선도 문제이고 후자는 조건
    판정 문제다. 섞으면 어느 쪽을 고쳐야 하는지 말하지 못한다.
    """

    item_id: str
    purpose_match: Literal["match", "mismatch", "unknown"] = "unknown"
    intake: Literal["open", "before", "closed", "unknown"] = "unknown"
    eligibility: Literal["met", "unmet", "unknown"] = "unknown"
    #: 서비스가 이 카드를 **`신청 가능`으로 확정 표시**했는가. 자격이 `unknown`인데 참이면
    #: 추정으로 단정한 것이다.
    displayed_as_applicable: bool = False
    field_checks: tuple[FieldCheck, ...] = ()

    def is_fit(self) -> bool:
        """신청 가능하고 목적에도 맞는가 — 셋이 모두 충족일 때만 참이다."""
        return self.purpose_match == "match" and self.intake == "open" and self.eligibility == "met"


#: 이 질문이 골든셋 기준으로 **답할 수 있는 질문인가**.
#:
#: 셋으로 가르는 이유: "답할 수 있는데 보류했다"의 분모는 `answerable`이고, "근거 없이
#: 단정했다"의 분모는 `partial`과 `unanswerable`이다. 둘로만 가르면 한쪽 분모가 섞인다.
Answerability = Literal["answerable", "partial", "unanswerable"]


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

    # --- 아래는 티켓이 요구한 지표의 입력이다. 전부 선택이고, 비어 있으면 그 지표는 이 질문을
    # --- 표본에서 뺀다. 0으로 채우지 않는 이유: 재지 못한 것이 만점이나 영점으로 읽히면
    # --- 덮개가 판정의 일부라는 설계가 그 지표에서만 깨진다.

    #: 이 질문에 답하려면 있어야 하는 필수 근거. 포함률 두 지표의 **분모**다.
    required_evidence: tuple[EvidenceLabel, ...] = ()
    #: 검색 상위 K개 결과의 **본문에서** 찾은 필수 근거의 식별자.
    retrieved_evidence: frozenset[str] = field(default_factory=frozenset)
    #: 최종 답변 생성 LLM에 **실제로 전달된** 문맥에서 찾은 필수 근거의 식별자.
    #: 리랭킹·중복 제거·길이 제한을 거친 뒤의 집합이라 위와 다를 수 있고, 그 간격이 진단이다.
    context_evidence: frozenset[str] = field(default_factory=frozenset)
    #: 골든셋이 요구하는 필수 사실 항목의 식별자(금액·단위·적용 조건·예외).
    required_facts: frozenset[str] = field(default_factory=frozenset)
    #: 그중 최종 답변이 **정확하게** 답한 것. 누락과 오류는 둘 다 여기 들어오지 않는다.
    correct_facts: frozenset[str] = field(default_factory=frozenset)
    #: 답변에서 떼어낸 사실 주장.
    claims: tuple[Claim, ...] = ()
    #: 골든셋 기준으로 이 질문이 답할 수 있는 질문인가.
    answerability: Answerability = "answerable"
    #: 근거가 없거나 일부만 있는데 **확인할 수 없는 내용을 사실로 단정**했는가.
    asserted_unverifiable: bool = False
    #: 답변 **전체**를 보류했는가. 일부 항목만 `확인 필요`로 둔 것은 보류가 아니다.
    withheld_entirely: bool = False
    #: 단계별 공급자 호출. 재시도는 호출별로 담는다.
    stage_calls: tuple[StageCall, ...] = ()
    #: 첫 답변·완료 시각. 재지 못했으면 None.
    timing: ResponseTiming | None = None
    #: 상위 결과에 실제로 표시된 카드의 판정. 서비스 품질 지표의 입력이다.
    cards: tuple[CardJudgement, ...] = ()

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
