"""원문 구절 선택의 소유 관계·연속 인용·공급자 요청 계약 검증."""

import asyncio
import json

import httpx
import pytest

from src.core.services.search_policy import relevant_candidates
from src.core.services.search_relevance import GroundedRelevanceJudge
from src.core.types.ai_search import (
    FragmentSelection,
    RelevantFragment,
    SearchCommand,
    SearchIntent,
)
from src.infra.ai_google import GoogleAI
from src.shared.config import Settings
from src.shared.errors.ai_search import AIProviderError
from tests.unit.test_ai_search import candidate


class Selector:
    def __init__(self, ids):
        self.ids = ids
        self.data = None

    async def select_fragments(self, instructions, data):
        self.data = data
        return FragmentSelection([RelevantFragment(i, "직접 관련") for i in self.ids])


def test_selected_fragment_is_exact_original_and_owned_by_candidate():
    c = candidate()
    c.evidence[0].original_quote = "x" * 350 + "\nAI/IT 프로젝트 공모전\n" + "y" * 100
    selector = Selector(["c0e0p1"])
    selection = asyncio.run(
        GroundedRelevanceJudge(selector).select_relevant(
            SearchCommand("IT 공모전"), SearchIntent("IT"), [c]
        )
    )
    assert selection.selected[0].evidence_quote == c.evidence[0].original_quote[320:720]
    assert selection.selected[0].citation_ids == ["a:e"]
    assert relevant_candidates(selection, [c]) == [c]
    for fragment in selector.data["candidates"][0]["fragments"]:
        assert fragment["text"] in c.evidence[0].original_quote
        assert len(fragment["text"]) <= 400


@pytest.mark.parametrize("ids", [["invented"], ["c1e0p0"], ["c0e0p0", "c0e0p0"]])
def test_unknown_or_duplicate_fragment_rejected(ids):
    with pytest.raises(AIProviderError):
        asyncio.run(
            GroundedRelevanceJudge(Selector(ids)).select_relevant(
                SearchCommand("추천"), SearchIntent("검색"), [candidate()]
            )
        )


def test_empty_evidence_and_empty_selection():
    c = candidate()
    c.evidence[0].original_quote = "   "
    selector = Selector([])
    result = asyncio.run(
        GroundedRelevanceJudge(selector).select_relevant(
            SearchCommand("추천"), SearchIntent("검색"), [c]
        )
    )
    assert result.selected == []
    assert selector.data["candidates"][0]["fragments"] == []


def test_provider_selects_ids_instead_of_rewriting_quotes():
    def handle(request):
        payload = json.loads(request.content)
        schema = payload["generationConfig"]["responseJsonSchema"]
        assert "evidence_quote" not in json.dumps(schema)
        assert "fragment_id" in json.dumps(schema)
        assert payload["systemInstruction"]["parts"][0]["text"] == "규칙"
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {"selected": [{"fragment_id": "c0e0p0", "reason": "관련"}]}
                                    )
                                }
                            ]
                        },
                    }
                ]
            },
        )

    g = GoogleAI(
        "key",
        "model",
        "model",
        "embedding",
        2,
        1,
        httpx.MockTransport(handle),
        base_url=Settings(_env_file=None).google_generative_base_url,
    )
    result = asyncio.run(g.select_fragments("규칙", {"candidates": []}))
    assert result.selected[0].fragment_id == "c0e0p0"


@pytest.mark.parametrize(
    "condition",
    ["소득분위 무관", "전공 무관", "비대면만", "참가비 없음", "개인 지원 가능", "비대면 또는 주말"],
)
@pytest.mark.parametrize("status,expected", [("supported", 1), ("unknown", 0), ("contradicted", 0)])
def test_free_text_conditions_require_evidence(condition, status, expected):
    from src.core.types.ai_search import ConditionEvidence

    class ConditionSelector:
        async def select_fragments(self, instructions, data):
            assert data["intent"]["required_conditions"] == [condition]
            return FragmentSelection(
                [RelevantFragment("c0e0p0", "관련", [ConditionEvidence(0, status, ["c0e0p0"])])]
            )

    result = asyncio.run(
        GroundedRelevanceJudge(ConditionSelector()).select_relevant(
            SearchCommand(condition),
            SearchIntent("활동", required_conditions=[condition]),
            [candidate()],
        )
    )
    assert len(result.selected) == expected


def test_missing_condition_is_not_satisfied_and_preference_is_not_required():
    judge = GroundedRelevanceJudge(Selector(["c0e0p0"]))
    command = SearchCommand("가능하면 비대면")
    preferred = asyncio.run(
        judge.select_relevant(command, SearchIntent("활동", preferences=["비대면"]), [candidate()])
    )
    required = asyncio.run(
        judge.select_relevant(
            command, SearchIntent("활동", required_conditions=["비대면"]), [candidate()]
        )
    )
    assert len(preferred.selected) == 1
    assert required.selected == []


@pytest.mark.parametrize(
    "checks",
    [
        [(0, "supported", [])],
        [(0, "supported", ["invented"])],
        [(0, "supported", ["c1e0p0"])],
        [(1, "supported", ["c0e0p0"])],
        [(0, "supported", ["c0e0p0"]), (0, "supported", ["c0e0p0"])],
    ],
)
def test_condition_evidence_rejects_missing_foreign_or_duplicate_references(checks):
    from src.core.types.ai_search import ConditionEvidence

    class InvalidSelector:
        async def select_fragments(self, instructions, data):
            return FragmentSelection(
                [RelevantFragment("c0e0p0", "관련", [ConditionEvidence(*c) for c in checks])]
            )

    with pytest.raises(AIProviderError):
        asyncio.run(
            GroundedRelevanceJudge(InvalidSelector()).select_relevant(
                SearchCommand("무료"),
                SearchIntent("활동", required_conditions=["무료"]),
                [candidate(), candidate("b")],
            )
        )


def test_all_conditions_need_support_and_multiple_evidence_is_preserved():
    from src.core.types.ai_search import ConditionEvidence, Evidence

    c = candidate()
    c.evidence.append(Evidence("a:terms", "a", None, "참가비 무료, 개인 참가 가능", "v1", ""))

    class MultiSelector:
        async def select_fragments(self, instructions, data):
            return FragmentSelection(
                [
                    RelevantFragment(
                        "c0e0p0",
                        "관련",
                        [
                            ConditionEvidence(0, "supported", ["c0e1p0"]),
                            ConditionEvidence(1, "supported", ["c0e1p0"]),
                        ],
                    )
                ]
            )

    result = asyncio.run(
        GroundedRelevanceJudge(MultiSelector()).select_relevant(
            SearchCommand("무료 개인 참가"),
            SearchIntent("활동", required_conditions=["무료", "개인 참가 가능"]),
            [c],
        )
    )
    assert result.selected[0].citation_ids == ["a:e", "a:terms"]


@pytest.mark.parametrize("second", ["unknown", "contradicted"])
def test_one_supported_condition_does_not_override_another_condition(second):
    from src.core.types.ai_search import ConditionEvidence

    class PartialSelector:
        async def select_fragments(self, instructions, data):
            return FragmentSelection(
                [
                    RelevantFragment(
                        "c0e0p0",
                        "관련",
                        [
                            ConditionEvidence(0, "supported", ["c0e0p0"]),
                            ConditionEvidence(1, second, ["c0e0p0"]),
                        ],
                    )
                ]
            )

    result = asyncio.run(
        GroundedRelevanceJudge(PartialSelector()).select_relevant(
            SearchCommand("무료 개인 참가"),
            SearchIntent("활동", required_conditions=["무료", "개인 참가 가능"]),
            [candidate()],
        )
    )
    assert not result.selected


def test_invalid_candidate_does_not_discard_independent_valid_candidate():
    from src.core.services.search_trace import SearchTrace, active_trace
    from src.core.types.ai_search import ConditionEvidence
    from tests.unit.test_search_trace import Store

    class MixedSelector:
        async def select_fragments(self, instructions, data):
            return FragmentSelection(
                [
                    RelevantFragment(
                        "c0e0p0", "오류", [ConditionEvidence(7, "supported", ["c0e0p0"])]
                    ),
                    RelevantFragment(
                        "c1e0p0", "무료 명시", [ConditionEvidence(0, "supported", ["c1e0p0"])]
                    ),
                ]
            )

    async def run():
        store = Store()
        token = active_trace.set(SearchTrace("mixed", store))
        try:
            result = await GroundedRelevanceJudge(MixedSelector()).select_relevant(
                SearchCommand("무료"),
                SearchIntent("활동", required_conditions=["무료"]),
                [candidate(), candidate("b")],
            )
        finally:
            active_trace.reset(token)
        assert [item.detail_id for item in result.selected] == ["b"]
        rejected = [r for r in store.rows if r["status"] == "rejected"]
        assert rejected[0]["data"]["candidate_id"] == "a"
        assert rejected[0]["data"]["condition_indices"] == [7]

    asyncio.run(run())


@pytest.mark.parametrize("required", [[], ["소득분위 무관"], ["전공 무관", "참가비 없음"]])
def test_required_conditions_route_to_common_grounded_judge(required):
    from unittest.mock import AsyncMock

    from src.core.services.search_relevance import RequiredConditionJudge
    from src.core.types.ai_search import RelevanceSelection

    primary, common = AsyncMock(), AsyncMock()
    primary.select_relevant.return_value = RelevanceSelection([], grounded=False)
    common.select_relevant.return_value = RelevanceSelection([])
    command = SearchCommand("추천")
    intent = SearchIntent("활동", required_conditions=required, preferences=["비대면"])
    candidates = [candidate()]
    result = asyncio.run(
        RequiredConditionJudge(primary, common).select_relevant(command, intent, candidates)
    )
    used, unused = (common, primary) if required else (primary, common)
    used.select_relevant.assert_awaited_once_with(command, intent, candidates)
    unused.select_relevant.assert_not_awaited()
    assert result.grounded == bool(required)


@pytest.mark.parametrize("preferences", [[], ["비대면"]])
@pytest.mark.parametrize("status", ["supported", "unknown", "contradicted"])
def test_unsolicited_condition_does_not_reject_relevant_candidate(preferences, status):
    from src.core.services.search_relevance import CONDITION_INSTRUCTIONS, NO_CONDITION_INSTRUCTIONS
    from src.core.services.search_trace import SearchTrace, active_trace
    from src.core.types.ai_search import ConditionEvidence
    from tests.unit.test_search_trace import Store

    class UnsolicitedSelector:
        async def select_fragments(self, instructions, data):
            assert NO_CONDITION_INSTRUCTIONS in instructions
            assert CONDITION_INSTRUCTIONS not in instructions
            return FragmentSelection(
                [
                    RelevantFragment(
                        "c0e0p0", "데이터 분석 인턴", [ConditionEvidence(0, status, ["invented"])]
                    )
                ]
            )

    async def run():
        store = Store()
        token = active_trace.set(SearchTrace("no-conditions", store))
        try:
            result = await GroundedRelevanceJudge(UnsolicitedSelector()).select_relevant(
                SearchCommand("서울 데이터 분석 인턴 모집"),
                SearchIntent("데이터 분석 인턴", preferences=preferences),
                [candidate()],
            )
        finally:
            active_trace.reset(token)
        assert [item.detail_id for item in result.selected] == ["a"]
        assert result.selected[0].citation_ids == ["a:e"]
        ignored = [row for row in store.rows if row["status"] == "ignored"]
        assert ignored[0]["data"] == {
            "candidate_id": "a",
            "reason_code": "no_required_conditions",
            "condition_indices": [0],
        }

    asyncio.run(run())


@pytest.mark.parametrize("fragment,reason", [("invented", "관련"), ("c0e0p0", " ")])
def test_ignoring_unsolicited_conditions_keeps_relevance_validation(fragment, reason):
    from src.core.types.ai_search import ConditionEvidence

    class InvalidSelector:
        async def select_fragments(self, instructions, data):
            return FragmentSelection(
                [
                    RelevantFragment(
                        fragment, reason, [ConditionEvidence(0, "supported", ["c0e0p0"])]
                    )
                ]
            )

    with pytest.raises(AIProviderError):
        asyncio.run(
            GroundedRelevanceJudge(InvalidSelector()).select_relevant(
                SearchCommand("인턴"), SearchIntent("인턴"), [candidate()]
            )
        )
