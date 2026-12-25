"""분류 모델로 질문을 해석하는 전략들.

## 분류로 할 수 있는 것과 할 수 없는 것

이 모델은 **선택지 중 하나를 고르는** 일만 한다. 그래서 질문 해석이 만들어야 하는 값 중
열거형(유형·정렬·기간 종류·자격 요구·마감 지난 것 포함 여부)은 고를 수 있고, **문장과 낱말은
만들 수 없다.**

| 값 | 분류로 되는가 |
|---|---|
| 공고 유형·정렬·기간 종류·자격 요구 | 된다(선택지가 선언에 있다) |
| 벡터 질의 문장 | **안 된다** — 쓰지 못한다 |
| 낱말 목록 | **안 된다** — 아래 룰이 뽑는다 |
| 되묻는 문장, 마감일·금액 같은 수치 조건, 이전 결과 번호 | **안 된다**(포기한다) |

## 낱말이 비면 검색이 "최신 목록"이 된다

낱말 검색기는 낱말이 없으면 조회로 떨어져 **최신 N건**을 돌려준다. 그러면 검색이 아니라 목록이
되고, 결과만 보면 그 사실이 드러나지 않는다. 그래서 분류만 쓰는 조합에는 **룰 기반 추출이
반드시 붙는다** — 그 룰도 바꿔 끼울 수 있게 함수로 분리해 둔다.
"""

import re
from collections.abc import Callable

from src.core.ports.ai_search import QueryInterpreterPort
from src.core.ports.decision import Choice, DecisionPort
from src.core.types.ai_search import SearchCommand, SearchFilters, SearchIntent

#: 공고 유형 선택지에 쓰는 "고르지 않음".
_ANY = "지정하지 않음"

#: 낱말로 쓰지 않는 말들 — 질문에 거의 항상 있고, 있으면 거의 모든 공고가 걸린다.
#:
#: 불용어 목록은 늘 불완전하다. 그래서 이것을 "완성해야 하는 목록"으로 보지 않고, **룰 자체를
#: 바꿔 끼울 수 있게** 두는 쪽을 택했다(아래 `keywords=`). 지금 목록은 이 저장소의 질문들에서
#: 실제로 거의 모든 공고를 걸리게 만드는 말들이다.
_STOPWORDS = frozenset(
    {
        "공고",
        "모집",
        "정보",
        "추천",
        "알려줘",
        "있어",
        "있나",
        "찾아줘",
        "뭐",
        "좀",
        "관련",
        "지원",
        "해줘",
        "싶어",
        "주세요",
        "어떤",
        "요즘",
        "최근",
        "있는",
        "하는",
        "같은",
        "이번",
    }
)

#: 찾아 달라는 말의 활용형. 어미가 끝없이 바뀌어 목록으로는 다 적을 수 없으므로 앞머리로 본다.
_REQUEST = re.compile(
    r"(?:찾아|찾는|추천|알려|있어|있을|있으면|싶|해주|주세|받을|지원[가할해받]|신청[가할해])"
)

#: 낱말로 보기에 너무 짧은 조각. 한 글자는 거의 모든 글에 들어 있다.
_MIN_KEYWORD = 2

#: 한 질문에서 뽑는 낱말 수 상한. 낱말마다 저장소를 한 번 훑으므로 비용이 선형으로 늘어난다.
_MAX_KEYWORDS = 4


def rule_keywords(message: str) -> list[str]:
    """질문에서 낱말을 뽑는다 — **모델 없이.**

    한국어는 조사가 붙어 있어 공백으로 끊으면 "장학금을" 같은 조각이 나온다. 조사를 떼는 일은
    형태소 분석이 필요하고 이 저장소에는 그 도구가 없으므로, **흔한 조사 꼬리만** 떼어 본다.
    완전하지 않다 — 그래서 이 함수는 전략의 일부가 아니라 **바꿔 끼울 수 있는 인자**다.
    """
    tokens = [
        word
        for word in (_strip_particle(raw) for raw in re.split(r"[^0-9A-Za-z가-힣]+", message))
        if len(word) >= _MIN_KEYWORD
    ]
    words: list[str] = []
    for word in tokens:
        if word in _STOPWORDS or word in words or _REQUEST.match(word):
            continue
        words.append(word)
    if not words:
        # **빈 목록을 돌려주지 않는다.** 낱말이 비면 낱말 검색기가 조회로 떨어져 최신 N건을
        # 돌려주고, 그러면 검색이 아니라 목록이 된다 — 결과만 보면 드러나지 않는다. 불용어만
        # 남은 질문("요즘 추천 공고 좀 알려줘")에서는 그 불용어라도 쓰는 쪽이 낫다: 적어도
        # 그 말이 들어간 공고를 찾는다.
        rest = [word for word in tokens if word not in _STOPWORDS] or tokens
        words = list(dict.fromkeys(rest))
    if not words:
        # 토큰조차 없는 질문("뭐?")이 남는다. 글자가 적어 걸러진 조각이라도 쓴다 — 그것도
        # 없으면 질문 전체를 한 낱말로 쓴다. 아무것도 돌려주지 않는 길만 남기지 않는다.
        words = [word for word in re.split(r"[^0-9A-Za-z가-힣]+", message) if word] or [
            message.strip()
        ]
    return [word for word in words[:_MAX_KEYWORDS] if word]


#: 떼어 보는 조사 꼬리. 긴 것을 먼저 본다 — "으로"를 보기 전에 "로"를 떼면 "으"가 남는다.
_PARTICLES = (
    "으로",
    "에서",
    "까지",
    "부터",
    "에게",
    "이나",
    "와",
    "과",
    "을",
    "를",
    "은",
    "는",
    "이",
    "가",
    "의",
    "에",
    "도",
    "만",
    "로",
)


def _strip_particle(word: str) -> str:
    """흔한 조사 꼬리를 하나 떼어 본다. 떼면 너무 짧아지는 말은 그대로 둔다."""
    for particle in _PARTICLES:
        if word.endswith(particle) and len(word) - len(particle) >= _MIN_KEYWORD:
            return word[: -len(particle)]
    return word


def plain_intent(command: SearchCommand) -> SearchIntent:
    """모델 없이 만든 해석 — 질문의 낱말만 쓴다.

    유형·지역·나이는 추측하지 않는다. 잘못 고른 조건은 맞는 공고를 통째로 빼지만, 빠뜨린 조건은
    순위만 흐린다.
    """
    return SearchIntent(semantic_query=command.message, keywords=rule_keywords(command.message))


class DecisionInterpreter:
    """필터는 **분류**로 고르고, 벡터 질의는 사용자 문장을 그대로 쓴다.

    생성 모델 호출이 **완전히 사라지는** 조합이다. 그래서 비용·지연의 이득이 가장 크고, 동시에
    포기하는 것도 가장 많다(되묻기, 수치 조건, 이전 결과 참조, 질의 문장 다듬기). 문장을 다듬지
    않으면 벡터 검색이 얼마나 나빠지는지를 재는 것이 이 조합의 쓸모다.
    """

    def __init__(
        self,
        decision: DecisionPort,
        categories: tuple[str, ...],
        keywords: Callable[[str], list[str]] = rule_keywords,
    ):
        self.decision = decision
        #: 고를 수 있는 공고 유형 — **도메인 선언이 소유한다.** 여기 적으면 두 곳이 되고,
        #: 선언에 유형이 늘어도 이 조합은 영원히 옛 목록으로 고른다.
        self.categories = categories
        self.keywords = keywords

    def _questions(self) -> tuple[Choice, ...]:
        return (
            Choice(
                name="category",
                instructions="질문이 특정 공고 유형을 분명히 가리키면 그 유형을 고른다.",
                options=(*self.categories, _ANY),
            ),
            Choice(
                name="sort",
                instructions=(
                    "질문이 원하는 정렬. 마감이 급한 것을 찾으면 deadline, "
                    "혜택 크기를 찾으면 benefit, 그 밖에는 relevance."
                ),
                options=("relevance", "deadline", "benefit"),
            ),
            Choice(
                name="date_type",
                instructions="질문의 기간이 마감일을 뜻하면 deadline, 지금 지원 가능한지를 뜻하면 available.",
                options=("deadline", "available"),
            ),
            Choice(
                name="require_eligible",
                instructions="질문이 '내가 지원할 수 있는 것'을 분명히 요구하면 yes.",
                options=("yes", "no"),
            ),
        )

    async def interpret(self, command: SearchCommand, as_of: str) -> SearchIntent:
        verdicts = await self.decision.decide(command.message, self._questions())
        category = verdicts["category"].value
        return SearchIntent(
            # 사용자의 문장을 **그대로** 쓴다. 다듬지 않는 것이 이 조합의 성질이다.
            semantic_query=command.message,
            keywords=self.keywords(command.message),
            filters=SearchFilters(category=None if category == _ANY else category),
            date_type="deadline" if verdicts["date_type"].value == "deadline" else "available",
            require_eligible=verdicts["require_eligible"].value == "yes",
            sort=verdicts["sort"].value,  # type: ignore[arg-type]
        )


class DecisionWithGeneratedQuery:
    """필터는 **분류**, 질의 문장과 낱말은 **생성 모델**이 만든다.

    호출이 둘로 남으므로 비용 이득은 없다 — 바꾸는 것은 "열거형을 누가 고르는가"뿐이다. 분류
    모델이 그 일을 더 안정적으로 하는지(생성 모델이 유형을 잘못 고르는 일이 있는지)를 재는
    조합이고, 정확도 위험은 가장 작다.
    """

    def __init__(self, decision: DecisionPort, generated: QueryInterpreterPort, categories):
        self.filters = DecisionInterpreter(decision, categories)
        self.generated = generated

    async def interpret(self, command: SearchCommand, as_of: str) -> SearchIntent:
        intent = await self.generated.interpret(command, as_of)
        decided = await self.filters.interpret(command, as_of)
        # 생성 모델이 만든 것(문장·낱말·되묻기·수치 조건)은 그대로 두고, **열거형만** 바꿔 끼운다.
        return replace_enums(intent, decided)


def replace_enums(generated: SearchIntent, decided: SearchIntent) -> SearchIntent:
    """열거형만 분류 모델의 답으로 바꾼다. 나머지는 생성 모델의 것을 지킨다."""
    filters = SearchFilters(
        category=decided.filters.category,
        region=generated.filters.region,
        deadline_after=generated.filters.deadline_after,
        deadline_before=generated.filters.deadline_before,
        include_expired=generated.filters.include_expired,
        min_benefit=generated.filters.min_benefit,
        max_benefit=generated.filters.max_benefit,
    )
    return SearchIntent(
        semantic_query=generated.semantic_query,
        keywords=generated.keywords,
        mode=generated.mode,
        filters=filters,
        date_expression=generated.date_expression,
        date_type=decided.date_type,
        reference_indices=generated.reference_indices,
        use_previous_results=generated.use_previous_results,
        profile=generated.profile,
        require_eligible=decided.require_eligible,
        sort=decided.sort,
        unresolved_conditions=generated.unresolved_conditions,
    )
