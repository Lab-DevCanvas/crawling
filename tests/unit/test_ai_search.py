"""AI 추천·비교·계획의 근거·필터·장애 계약 회귀 테스트."""

import asyncio
import copy
import json
from contextlib import contextmanager
from dataclasses import asdict
from datetime import date

import httpx
import pytest
from pydantic import ValidationError

from src.api.presenters.ai_search_presenter import to_search_command, to_search_response
from src.api.schemas.ai_search import AISearchRequest
from src.api.services.ai_search_service import AISearchService, SearchAdmission
from src.core.services.chunking import CharChunker
from src.core.services.search_policy import (
    document_version,
    eligibility,
    fuse,
    matches,
    parse_date,
    resolve_intent,
    validate_generated,
)
from src.core.types.ai_search import (
    Comparison,
    Evidence,
    GeneratedAnswer,
    GroundedClaim,
    PlanStep,
    Recommendation,
    SearchCandidate,
    SearchCommand,
    SearchFilters,
    SearchIntent,
    SearchProfile,
)
from src.infra.ai_google import GoogleAI
from src.infra.ai_retrieval import ActivityRetriever
from src.infra.raw_document_reader import MongoRawDocumentReader
from src.infra.repositories.activity_repository import ActivityRepository
from src.shared.config import Settings
from src.shared.errors.ai_search import (
    AIProviderError,
    AISearchLimitError,
    AISearchUnavailableError,
)

# 주소는 설정 기본값을 그대로 쓴다 — 가짜 주소를 넣으면 이 테스트가 "실제로 어디로 보내는가"를
# 더 이상 확인하지 않는다.
_BASE_URL = Settings(_env_file=None).google_generative_base_url

TODAY = date(2026, 9, 29)


def candidate(i="a"):
    d = {
        "title": "데이터 분석 공모전",
        "source": "campuspick",
        "source_native_id": i,
        "category": "contest",
        "period_status": "ongoing",
        "period_end": "2099-10-31",
        "regions": ["SEOUL"],
        "benefits": [{"amount": "100만원", "amount_krw": 1000000}],
    }
    return SearchCandidate(
        i, d, document_version(d), [Evidence(i + ":e", i, None, "데이터 분석", "v1", "")]
    )


class Backend:
    def __init__(self, mode="recommend"):
        self.intent = SearchIntent("데이터", ["데이터"], mode)
        self.candidates = [candidate("a"), candidate("b")]
        self.invalid = False
        self.fail = False
        self.change = False
        self.reloads = 0

    async def interpret(self, command, as_of):
        return self.intent

    async def within(self, intent):
        return None

    async def retrieve(self, intent, limit):
        if self.fail:
            raise AISearchUnavailableError()
        return self.candidates

    async def reload(self, ids):
        self.reloads += 1
        if self.change and self.reloads >= 2:
            return []
        return [c for c in self.candidates if c.detail_id in ids]

    async def generate(self, command, intent, candidates, as_of):
        citations = ["fake"] if self.invalid else [candidates[0].evidence[0].evidence_id]
        return GeneratedAnswer(
            [GroundedClaim("데이터 활동입니다.", citations)],
            [
                Recommendation(c.detail_id, "데이터 경험", [c.evidence[0].evidence_id])
                for c in candidates
            ],
            [
                Comparison(c.detail_id, "분석 경험", "원문 확인", [c.evidence[0].evidence_id])
                for c in candidates
            ]
            if intent.mode == "compare"
            else [],
            [PlanStep(candidates[0].detail_id, "공고 원문을 확인하세요.", citations)]
            if intent.mode == "plan"
            else [],
        )


def service(backend, **kwargs):
    return AISearchService(
        backend, backend, backend, SearchAdmission(10, 100, 2), enabled=True, **kwargs
    )


@pytest.mark.parametrize("mode", ["recommend", "compare", "plan"])
def test_modes(mode):
    b = Backend(mode)
    result = asyncio.run(service(b).search(SearchCommand("찾아줘")))
    assert result.status == "ok"
    assert len(result.results) == 2
    assert result.results[0].eligibility_status == "unknown"
    assert bool(result.comparisons) == (mode == "compare")
    assert bool(result.plan) == (mode == "plan")
    assert to_search_response(result).mode == mode


@pytest.mark.parametrize("flag", ["invalid", "change"])
def test_invalid_evidence_and_changed_ledger(flag):
    b = Backend()
    setattr(b, flag, True)
    result = asyncio.run(service(b).search(SearchCommand("추천")))
    assert result.status == "degraded"
    assert result.claims == []
    if flag == "change":
        assert result.results == [] and result.citations == []


def test_retrieval_failure_is_not_empty():
    b = Backend()
    b.fail = True
    with pytest.raises(AISearchUnavailableError):
        asyncio.run(service(b).search(SearchCommand("추천")))


def test_clarification_and_reference():
    b = Backend()
    b.intent.reference_indices = [3]
    result = asyncio.run(service(b).search(SearchCommand("세번째")))
    assert result.status == "needs_clarification"
    b.intent.reference_indices = [2]
    result = asyncio.run(service(b).search(SearchCommand("두번째", previous_result_ids=["a", "b"])))
    assert [r.detail_id for r in result.results] == ["b"]


def test_compare_needs_two_and_empty():
    b = Backend("compare")
    b.candidates = [candidate()]
    assert asyncio.run(service(b).search(SearchCommand("비교"))).status == "needs_clarification"
    b.candidates = []
    assert asyncio.run(service(b).search(SearchCommand("비교"))).status == "no_results"


def test_admission_and_disabled():
    a = SearchAdmission(1, 2, 1)
    a.enter("2026-09-29")
    with pytest.raises(AISearchLimitError):
        a.enter("2026-09-29")
    a.leave()
    b = Backend()
    s = service(b)
    s.enabled = False
    with pytest.raises(AISearchUnavailableError):
        asyncio.run(s.search(SearchCommand("x")))


def test_dates_filters_and_fusion():
    i = SearchIntent("x", date_expression="this_month", date_type="deadline")
    i = resolve_intent(i, SearchCommand("x"), TODAY)
    assert i.filters.deadline_before == "2026-09-30"
    i.date_expression = "this_week"
    i = resolve_intent(i, SearchCommand("x"), TODAY)
    assert i.filters.deadline_before == "2026-10-04"
    d = candidate().document
    assert not matches(d, i, TODAY)
    i = SearchIntent("x")
    assert matches(d, i, TODAY)
    for update in (
        {"publish_status": "HIDDEN"},
        {"merged_into": "other"},
        {"period_end": "2020-01-01"},
    ):
        assert not matches(d | update, i, TODAY)
    i.filters = SearchFilters(region="BUSAN")
    assert not matches(d, i, TODAY)
    assert matches(d | {"regions": ["NATIONWIDE"]}, i, TODAY)
    i.filters = SearchFilters(min_benefit=2000000)
    assert not matches(d, i, TODAY)
    assert parse_date("wrong") is None
    a, b = candidate("a"), candidate("b")
    assert [c.detail_id for c in fuse([[a, a, b], [b]])] == ["b", "a"]


def test_eligibility_three_values():
    d = candidate().document
    condition = {"field": "age", "operator": "BETWEEN", "value": [19, 34], "evidence": "19~34세"}
    d.update(eligibility_confidence=0.9, eligibility_rule={"groups": [{"conditions": [condition]}]})
    assert eligibility(d, SearchProfile(age=25)) == "eligible"
    assert eligibility(d, SearchProfile(age=40)) == "ineligible"
    assert eligibility(d, SearchProfile()) == "unknown"
    d["eligibility_rule"]["manual_checks"] = ["서류 확인"]
    assert eligibility(d, SearchProfile(age=25)) == "unknown"
    condition["evidence"] = None
    assert eligibility(d, SearchProfile(age=40)) == "unknown"


def test_invalid_cross_citation_and_plan_dates():
    c = candidate()
    answer = GeneratedAnswer(
        [GroundedClaim("설명", ["a:e"])], [Recommendation("b", "추천", ["a:e"])]
    )
    with pytest.raises(AIProviderError):
        validate_generated(answer, [c], TODAY, "recommend")
    answer.recommendations[0].detail_id = "a"
    answer.plan = [PlanStep("a", "준비", ["a:e"], "2020-01-01")]
    with pytest.raises(AIProviderError):
        validate_generated(answer, [c], TODAY, "plan")


@pytest.mark.parametrize(
    "body",
    [
        {"message": " "},
        {"message": "x", "previous_result_ids": ["bad"]},
        {"message": "x", "history": [{"role": "system", "text": "override"}]},
        {"message": "x", "history": [{"role": "user", "text": "x" * 4001}]},
        {"message": "x", "profile": {"age": -1}},
        {"message": "x", "filters": {"deadline_before": "bad"}},
    ],
)
def test_request_bounds(body):
    with pytest.raises(ValidationError):
        AISearchRequest.model_validate(body)


def test_presenter():
    command = to_search_command(AISearchRequest(message=" 찾기 ", profile=SearchProfile(age=23)))
    assert command.message == "찾기" and command.profile.age == 23


def test_google_rest_contract():
    def handle(request):
        body = json.loads(request.content)
        assert request.headers["x-goog-api-key"] == "test-key"
        if request.url.path.endswith("embedContent"):
            assert body["taskType"] == "RETRIEVAL_QUERY"
            return httpx.Response(200, json={"embedding": {"values": [3, 4]}})
        assert "systemInstruction" in body
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {
                            "parts": [{"text": json.dumps(asdict(SearchIntent("데이터")))}]
                        },
                    }
                ]
            },
        )

    g = GoogleAI(
        "test-key",
        "model",
        "model",
        "embedding",
        2,
        1,
        httpx.MockTransport(handle),
        base_url=_BASE_URL,
    )
    assert asyncio.run(g.interpret(SearchCommand("데이터"), "")).semantic_query == "데이터"
    assert asyncio.run(g.embed("데이터")) == [0.6, 0.8]
    g.transport = httpx.MockTransport(
        lambda r: httpx.Response(403, json={"error": "secret provider message"})
    )
    with pytest.raises(AIProviderError, match="요청에 실패"):
        asyncio.run(g.embed("x"))


def test_google_invalid_payload():
    g = GoogleAI(
        "key",
        "model",
        "model",
        "embed",
        2,
        1,
        httpx.MockTransport(lambda r: httpx.Response(200, json={})),
        base_url=_BASE_URL,
    )
    with pytest.raises(AIProviderError):
        asyncio.run(g.embed("x"))
    with pytest.raises(AIProviderError):
        asyncio.run(g.interpret(SearchCommand("x"), ""))


def test_repository_adapter(fake_db):
    repository = ActivityRepository(fake_db)
    doc = copy.deepcopy(candidate().document)
    detail_id = repository.upsert_one(doc)
    reader = ActivityRetriever(repository, MongoRawDocumentReader(fake_db))
    results = asyncio.run(reader.retrieve(SearchIntent("데이터", ["데이터"]), 40))
    assert results[0].detail_id == detail_id
    assert results[0].evidence[0].kind == "structured_field"
    fake_db.common_activities.update_one(
        {"source_native_id": "a"}, {"$set": {"publish_status": "HIDDEN"}}
    )
    assert asyncio.run(reader.reload([detail_id])) == []


def test_compare_and_plan_need_not_repeat_recommendations():
    a, b = candidate("a"), candidate("b")
    answer = GeneratedAnswer(
        [GroundedClaim("비교", ["a:e", "b:e"])],
        [],
        [Comparison(c.detail_id, "장점", "주의", [c.detail_id + ":e"]) for c in (a, b)],
    )
    validate_generated(answer, [a, b], TODAY, "compare")
    answer.comparisons = []
    answer.plan = [PlanStep("a", "원문 확인", ["a:e"], "2026-10-01")]
    validate_generated(answer, [a, b], TODAY, "plan")


def test_google_const_is_sent_as_enum():
    from pydantic import TypeAdapter

    from src.infra.ai_google import _google_schema

    schema = _google_schema(TypeAdapter(GeneratedAnswer).json_schema())
    assert schema["$defs"]["PlanStep"]["properties"]["kind"]["enum"] == ["suggestion"]
    assert "const" not in schema["$defs"]["PlanStep"]["properties"]["kind"]


def test_index_reuses_and_never_replaces_on_partial_failure():
    from src.core.services.search_indexing import index_candidates

    class Store:
        def __init__(self):
            self.records = []
            self.pending = {}

        def checkpoint(self, chunk_id, vector):
            self.pending[chunk_id] = vector

        def cached_embeddings(self):
            return {**{key: vector for key, _, vector in self.records}, **self.pending}

        def replace(self, records):
            self.records = records

    class Embedding:
        fail = False

        async def embed(self, text, *, document=False):
            assert document
            if self.fail:
                raise AIProviderError()
            return [1.0, 0.0]

    store, embedding = Store(), Embedding()
    first = asyncio.run(index_candidates([candidate()], embedding, store, CharChunker()))
    assert first.embedded == 1
    second = asyncio.run(index_candidates([candidate()], embedding, store, CharChunker()))
    assert second.reused == 1 and second.embedded == 0
    original = store.records
    embedding.fail = True
    with pytest.raises(AIProviderError):
        asyncio.run(index_candidates([candidate("b")], embedding, store, CharChunker()))
    assert store.records == original


def test_vector_and_rerank_fallbacks():
    class Vector:
        async def embed(self, text, *, document=False):
            return [1.0]

        async def search(self, vector, limit, within=None):
            raise AISearchUnavailableError()

        final_order = False

        async def rerank(self, query, candidates, limit):
            raise AIProviderError()

    b, vector = Backend(), Vector()
    result = asyncio.run(
        service(b, embedding=vector, vector=vector, reranker=vector).search(SearchCommand("추천"))
    )
    assert result.status == "degraded"
    assert len(result.results) == 2 and result.retrieval_mode == "keyword"
    assert len(result.warnings) == 2


def test_index_resumes_checkpoint_and_bounds_retry(monkeypatch):
    from src.core.services.search_indexing import index_candidates

    class Store:
        pending = {}
        active = None

        def cached_embeddings(self):
            return dict(self.pending)

        def checkpoint(self, key, vector):
            self.pending[key] = vector

        def replace(self, records):
            self.active = records

    class Embedding:
        calls = 0
        fail_after = 1

        async def embed(self, text, *, document=False):
            self.calls += 1
            if self.calls > self.fail_after:
                raise AIProviderError(status_code=429)
            return [1.0, 0.0]

    sleeps = []

    async def sleep(delay):
        sleeps.append(delay)

    monkeypatch.setattr("src.core.services.search_indexing.asyncio.sleep", sleep)
    store, embedding = Store(), Embedding()
    with pytest.raises(AIProviderError):
        asyncio.run(
            index_candidates(
                [candidate("a"), candidate("b")],
                embedding,
                store,
                CharChunker(),
                interval_seconds=6,
                max_retries=2,
            )
        )
    assert store.active is None and len(store.pending) == 1
    assert sleeps == [6, 30, 60]
    embedding.calls = 0
    embedding.fail_after = 100
    summary = asyncio.run(
        index_candidates([candidate("a"), candidate("b")], embedding, store, CharChunker())
    )
    assert summary.reused == 1 and summary.embedded == 1 and embedding.calls == 1
    assert len(store.active) == 2
    changed = candidate("a")
    changed.evidence[0].original_quote = "변경된 내용"
    summary = asyncio.run(index_candidates([changed], embedding, store, CharChunker()))
    assert summary.embedded == 1 and summary.reused == 0


def test_index_does_not_retry_permanent_errors(monkeypatch):
    from src.core.services.search_indexing import index_candidates

    class Store:
        def cached_embeddings(self):
            return {}

    class Embedding:
        calls = 0

        async def embed(self, text, *, document=False):
            self.calls += 1
            raise AIProviderError(status_code=400)

    embedding = Embedding()
    with pytest.raises(AIProviderError):
        asyncio.run(
            index_candidates([candidate()], embedding, Store(), CharChunker(), max_retries=3)
        )
    assert embedding.calls == 1
    with pytest.raises(ValueError):
        asyncio.run(
            index_candidates([candidate()], embedding, Store(), CharChunker(), max_retries=6)
        )


@pytest.mark.parametrize("mode", ["recommend", "compare", "plan"])
def test_google_generation_constrains_citations_per_request(mode):
    def handle(request):
        body = json.loads(request.content)
        data = json.loads(body["contents"][0]["parts"][0]["text"].removeprefix("DATA\n"))
        assert data["resolved_query"] == "전공 무관 활동, 가능하면 비대면"
        assert data["required_conditions"] == ["전공 무관"]
        assert data["preferences"] == ["비대면"]
        schema = body["generationConfig"]["responseJsonSchema"]
        assert schema["required"] == ["c0", "c1"]
        payload = {}
        for i in range(2):
            props = schema["properties"][f"c{i}"]["properties"]
            assert props["citation_ids"]["items"]["enum"] == [f"c{i}e0"]
            payload[f"c{i}"] = {
                "claims": [{"text": "설명", "citation_ids": [f"c{i}e0"]}],
                "reason": "이유",
                "citation_ids": [f"c{i}e0"],
                "advantages": "장점",
                "cautions": "자격 확인 필요",
                "plan": [
                    {"detail_id": f"c{i}", "action": "원문 확인", "citation_ids": [f"c{i}e0"]}
                ],
            }
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(payload)}]}}
                ]
            },
        )

    google = GoogleAI(
        "key", "model", "model", "embedding", 2, 1, httpx.MockTransport(handle), base_url=_BASE_URL
    )
    answer = asyncio.run(
        google.generate(
            SearchCommand("질문"),
            SearchIntent(
                "전공 무관 활동, 가능하면 비대면",
                mode=mode,
                required_conditions=["전공 무관"],
                preferences=["비대면"],
            ),
            [candidate("a"), candidate("b")],
            "2026-10-08",
        )
    )
    validate_generated(answer, [candidate("a"), candidate("b")], TODAY, mode)
    assert answer.recommendations[1].citation_ids == ["b:e"]
    assert answer.recommendations[1].detail_id == "b"


def test_generation_schema_rejects_no_evidence_and_is_bounded():
    from src.infra.ai_google import _card_generation_schema

    with pytest.raises(AIProviderError):
        _card_generation_schema([], "recommend")
    a = candidate("a")
    a.evidence = []
    with pytest.raises(AIProviderError):
        _card_generation_schema([a], "recommend")
    schema = _card_generation_schema([candidate(str(i) * 24) for i in range(5)], "recommend")
    assert len(schema["properties"]) == 5
    assert "000000000000000000000000" not in json.dumps(schema)


@pytest.mark.parametrize(
    "bad", ["foreign_citation", "missing_card", "wrong_plan", "empty_comparison"]
)
def test_google_rejects_invalid_card_output(bad):
    payload = {
        "c0": {
            "claims": [{"text": "설명", "citation_ids": ["c0e0"]}],
            "reason": "이유",
            "citation_ids": ["c0e0"],
            "advantages": "장점",
            "cautions": "주의",
            "plan": [{"detail_id": "c0", "action": "확인", "citation_ids": ["c0e0"]}],
        }
    }
    mode = "recommend"
    if bad == "foreign_citation":
        payload["c0"]["citation_ids"] = ["c1e0"]
    if bad == "missing_card":
        payload = {}
    if bad == "wrong_plan":
        mode = "plan"
        payload["c0"]["plan"][0]["detail_id"] = "c1"
    if bad == "empty_comparison":
        mode = "compare"
        payload["c0"]["advantages"] = ""
    transport = httpx.MockTransport(
        lambda _: httpx.Response(
            200,
            json={
                "candidates": [
                    {"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(payload)}]}}
                ]
            },
        )
    )
    google = GoogleAI("key", "model", "model", "embedding", 2, 1, transport, base_url=_BASE_URL)
    with pytest.raises(AIProviderError):
        asyncio.run(
            google.generate(
                SearchCommand("질문"),
                SearchIntent("질문", mode=mode),
                [candidate("a")],
                "2026-10-08",
            )
        )


@pytest.mark.parametrize(
    "end,expected",
    [
        ("2026-11-25", ["2026-10-08", "2026-10-09"]),
        ("2026-10-09", ["2026-10-08", "2026-10-08"]),
        ("2026-10-08", ["2026-10-08", "2026-10-08"]),
        ("2026-10-07", [None, None]),
        (None, [None, None]),
    ],
)
def test_plan_dates_start_now_instead_of_deadline(end, expected):
    from src.core.services.search_policy import schedule_plan_dates

    c = candidate()
    c.document["period_end"] = end
    answer = GeneratedAnswer(
        [],
        [],
        plan=[PlanStep("a", "원문 확인", ["a:e"], end), PlanStep("a", "서류 준비", ["a:e"], end)],
    )
    schedule_plan_dates(answer, [c], date(2026, 10, 8))
    assert [step.suggested_date for step in answer.plan] == expected


@pytest.mark.parametrize("citations", [[], ["unknown:e"], ["b:e"]])
def test_grounding_remains_strict_after_provider_constraints(citations):
    answer = GeneratedAnswer(
        [GroundedClaim("설명", ["a:e"])], [Recommendation("a", "설명", citations)]
    )
    with pytest.raises(AIProviderError):
        validate_generated(answer, [candidate("a"), candidate("b")], TODAY, "recommend")


def test_google_timeout_has_safe_diagnostic():
    def handle(request):
        raise httpx.ReadTimeout("sensitive-provider-message", request=request)

    google = GoogleAI(
        "key", "model", "model", "embed", 2, 1, httpx.MockTransport(handle), base_url=_BASE_URL
    )
    with pytest.raises(AIProviderError, match="응답 대기 시간이 초과") as error:
        asyncio.run(google.embed("x"))
    assert "sensitive-provider-message" not in str(error.value)


def test_full_scan_uses_cursor_and_excludes_hidden_merged(fake_db):
    repo = ActivityRepository(fake_db)
    ids = [repo.upsert_one(candidate(str(i)).document) for i in range(7)]
    fake_db.common_activities.update_one(
        {"source_native_id": "0"}, {"$set": {"publish_status": "HIDDEN"}}
    )
    fake_db.common_activities.update_one(
        {"source_native_id": "1"}, {"$set": {"merged_into": "other"}}
    )
    reader = ActivityRetriever(repo, MongoRawDocumentReader(fake_db))
    before = list(fake_db.common_activities.find())
    results = asyncio.run(reader.scan(page_size=2))
    assert {c.detail_id for c in results} == set(ids[2:])
    assert len(results) == 5
    assert list(fake_db.common_activities.find()) == before
    with pytest.raises(ValueError):
        asyncio.run(reader.scan(page_size=0))


def test_full_scan_failure_does_not_return_partial_snapshot(fake_db, monkeypatch):
    repo = ActivityRepository(fake_db)
    for i in range(3):
        repo.upsert_one(candidate(str(i)).document)
    original = repo.find_many_cursor

    def read(**kwargs):
        if kwargs.get("cursor"):
            raise RuntimeError("read failed")
        return original(**kwargs)

    monkeypatch.setattr(repo, "find_many_cursor", read)
    with pytest.raises(RuntimeError):
        asyncio.run(ActivityRetriever(repo, MongoRawDocumentReader(fake_db)).scan(page_size=1))


def test_chunk_preflight_matches_reuse_and_removes_missing_documents():
    from src.core.services.search_indexing import index_candidates, prepare_chunks

    class Store:
        records = []
        cache = {}

        def cached_embeddings(self):
            return self.cache

        def checkpoint(self, key, vector):
            self.cache[key] = vector

        def replace(self, records):
            self.records = records

    class Embed:
        calls = 0

        async def embed(self, text, *, document=False):
            self.calls += 1
            return [1.0, 0.0]

    a, b = candidate("a"), candidate("b")
    a.evidence[0].original_quote = "가" * 1400 + "나" * 1400 + "다" * 200
    store, embed = Store(), Embed()
    chunks = asyncio.run(prepare_chunks([a, a, b], CharChunker()))
    assert len(chunks) == 4
    first = asyncio.run(index_candidates([a, a, b], embed, store, CharChunker()))
    assert first.chunks == len(chunks) == embed.calls
    second = asyncio.run(index_candidates([a], embed, store, CharChunker()))
    assert second.embedded == 0 and second.reused == 3
    assert all(c.detail_id == "a" for _, c, _ in store.records)


@pytest.mark.parametrize("dry_run,max_new,expect_error", [(True, 0, False), (False, 0, True)])
def test_index_cli_preflight_never_calls_provider(
    fake_db, monkeypatch, dry_run, max_new, expect_error
):
    from scripts import index_ai_search

    repo = ActivityRepository(fake_db)
    repo.upsert_one(candidate().document)

    class Store:
        def __init__(self, *args):
            pass

        def initialize(self):
            pass

        # 전수 배치가 같은 세대를 쓰는 다른 프로세스를 **거절해야** 하므로 잠금을 잡는다.
        # 잡지 않던 때에는 증분이 써 넣은 공고를 전수가 조용히 덮었다.
        @contextmanager
        def generation_lock(self):
            yield True

        def cached_embeddings(self):
            return {}

    async def forbidden(*args, **kwargs):
        pytest.fail("provider must not be called")

    monkeypatch.setattr(index_ai_search, "SearchIndexRepository", Store)
    monkeypatch.setattr(index_ai_search, "get_batch_db", lambda: fake_db)
    monkeypatch.setattr(index_ai_search, "index_candidates", forbidden)
    call = index_ai_search.run(100, all_documents=True, dry_run=dry_run, max_new_chunks=max_new)
    if expect_error:
        with pytest.raises(ValueError, match="상한"):
            asyncio.run(call)
    else:
        asyncio.run(call)


def test_raw_reader_does_not_create_indexes(fake_db, monkeypatch):
    from src.infra.repositories.raw_repository import RawRepository

    fake_db.raw_campuspick.insert_one({"source_native_id": "a", "data": {"title": "원문"}})

    def forbidden(*args):
        pytest.fail("read path must not create indexes")

    monkeypatch.setattr(RawRepository, "_ensure_indexes", forbidden)
    doc = MongoRawDocumentReader(fake_db).find_raw_document("campuspick", "a")
    assert doc["data"]["title"] == "원문"


@pytest.mark.parametrize(
    "message,indices,mode",
    [
        ("1번과 2번 공고를 비교해줘", [1, 2], "compare"),
        ("1·2번 공고의 지원 계획을 짜줘", [1, 2], "plan"),
        ("이 공고들로 지원 계획을 짜줘", [], "plan"),
        ("그 공고들을 비교해주세요", [], "compare"),
    ],
)
def test_explicit_followup(message, indices, mode):
    from src.core.services.search_policy import followup_intent

    intent = followup_intent(SearchCommand(message))
    assert intent is not None
    assert intent.reference_indices == indices
    assert intent.mode == mode
    assert intent.filters.include_expired


@pytest.mark.parametrize(
    "message", ["서울 공고 추천", "1번 말고 2번 비교해줘", "1번과 2번 중 서울만 비교해줘"]
)
def test_followup_extra_conditions_use_interpreter(message):
    from src.core.services.search_policy import followup_intent

    assert followup_intent(SearchCommand(message)) is None


def test_followup_bypasses_ambiguous_model_and_checks_bounds():
    b = Backend()
    b.intent.unresolved_conditions = ["대상이 무엇인가요?"]
    result = asyncio.run(
        service(b).search(
            SearchCommand("1번과 2번 공고를 비교해줘", previous_result_ids=["a", "b"])
        )
    )
    assert result.mode == "compare"
    assert len(result.comparisons) == 2
    result = asyncio.run(
        service(b).search(SearchCommand("3번 지원 계획을 짜줘", previous_result_ids=["a", "b"]))
    )
    assert result.status == "needs_clarification"
    result = asyncio.run(service(b).search(SearchCommand("이 공고들 비교해줘")))
    assert result.status == "needs_clarification"


@pytest.mark.parametrize(
    "suggested,end,expected",
    [
        ("2026-01-01", "2026-10-31", None),
        ("2026-11-01", "2026-10-31", None),
        ("2026-10-10", None, None),
        ("2026-10-10", "2026-10-31", "2026-10-10"),
    ],
)
def test_clear_invalid_plan_dates(suggested, end, expected):
    from src.core.services.search_policy import clear_invalid_plan_dates
    from src.core.types.ai_search import GeneratedAnswer, PlanStep

    c = candidate()
    c.document["period_end"] = end
    answer = GeneratedAnswer(
        claims=[], recommendations=[], plan=[PlanStep(c.detail_id, "공식 공고 확인", [], suggested)]
    )
    clear_invalid_plan_dates(answer, [c], date(2026, 10, 6))
    assert answer.plan[0].suggested_date == expected


@pytest.mark.parametrize(
    "category,title,expected",
    [
        ("job", "디자인 인턴 모집", True),
        ("activity", "디자인 internship", True),
        ("contest", "인턴 공모전", False),
        ("job", "디자이너 정규직", False),
    ],
)
def test_internship_matches_existing_categories(category, title, expected):
    c = candidate()
    c.document.update(category=category, title=title)
    intent = SearchIntent("디자인 인턴")
    intent.filters.category = "internship"
    assert matches(c.document, intent, TODAY) is expected


@pytest.mark.parametrize(
    "text,kind,expected",
    [
        ("근무지: 서울특별시 강남구", "source_text", True),
        ("region: 부산광역시", "source_text", False),
        ("주최기관: 서울시\n활동지역: 부산", "source_text", False),
        ("서울에서 만든 공고", "source_text", False),
        ("region: 서울", "structured_field", False),
    ],
)
def test_region_fallback_requires_explicit_source_field(text, kind, expected):
    from src.core.services.search_policy import candidate_matches

    c = candidate()
    c.document["regions"] = []
    c.evidence[0].original_quote = text
    c.evidence[0].kind = kind
    intent = SearchIntent("서울")
    intent.filters.region = "SEOUL"
    assert candidate_matches(c, intent, TODAY) is expected
    assert c.document["regions"] == []


def test_relevance_gate_removes_irrelevant_cards_and_fails_closed():
    from src.core.types.ai_search import RelevanceSelection, RelevantCandidate

    class Judge:
        async def select_relevant(self, command, intent, candidates):
            return self.answer

    b = Backend()
    judge = Judge()
    judge.answer = RelevanceSelection([RelevantCandidate("b", ["b:e"], "직접 관련", "데이터 분석")])
    result = asyncio.run(service(b, relevance=judge).search(SearchCommand("추천")))
    assert [c.detail_id for c in result.results] == ["b"]
    judge.answer = RelevanceSelection([])
    result = asyncio.run(service(b, relevance=judge).search(SearchCommand("추천")))
    assert result.status == "no_results"
    judge.answer = RelevanceSelection([RelevantCandidate("a", ["b:e"], "틀린 근거", "데이터 분석")])
    result = asyncio.run(service(b, relevance=judge).search(SearchCommand("추천")))
    assert result.status == "degraded"
    assert not result.results


@pytest.mark.parametrize("ids,reason", [(["z"], "관련"), (["a", "a"], "관련"), (["a"], "")])
def test_relevance_rejects_unknown_duplicate_or_unexplained(ids, reason):
    from src.core.services.search_policy import relevant_candidates
    from src.core.types.ai_search import RelevanceSelection, RelevantCandidate

    selection = RelevanceSelection(
        [RelevantCandidate(i, [i + ":e"], reason, "데이터 분석") for i in ids]
    )
    with pytest.raises(AIProviderError):
        relevant_candidates(selection, [candidate()])


def test_recommendation_collapses_cross_source_duplicates_and_keeps_card_fields():
    backend = Backend()
    first, second = backend.candidates
    title = "2026 데이터 분석 혁신 공모전 대학생 참가자 모집"
    for index, item in enumerate(backend.candidates):
        item.document.update(
            title=title,
            source=["allcon", "linkareer"][index],
            organization={"name": "기관"},
            eligibility_description="대학생",
            regions=["SEOUL"],
        )
    response = asyncio.run(service(backend).search(SearchCommand("데이터 분석 추천")))
    assert len(response.results) == 1
    card = response.results[0]
    assert card.organization == "기관"
    assert card.eligibility_description == "대학생"
    assert card.regions == ["SEOUL"]
    assert card.duplicate_sources[0].detail_id == second.detail_id
    assert all(c.opportunity_id == first.detail_id for c in response.citations)
    # 이미 선택한 공고의 명시적 비교는 순서·개수를 조용히 바꾸지 않는다.
    response = asyncio.run(
        service(backend).search(
            SearchCommand("1번과 2번 공고를 비교해줘", previous_result_ids=["a", "b"])
        )
    )
    assert len(response.results) == 2


def test_explicit_age_excludes_known_mismatch_without_marking_others_eligible():
    backend = Backend()
    backend.intent.profile = SearchProfile(age=35)
    backend.candidates[0].document["search_age_bounds"] = [19, 34]
    response = asyncio.run(service(backend).search(SearchCommand("35살 데이터 분석 추천")))
    assert [c.detail_id for c in response.results] == ["b"]
    assert response.results[0].eligibility_status == "unknown"


def test_reader_enriches_fields_with_raw_evidence_and_preserves_ledger_version():
    reader = ActivityRetriever(None, None)
    raw = {
        "content_hash": "v1",
        "data": {"host": "기관", "target": "대학생", "award": "총 상금 100만원"},
    }
    original = {"_id": "a", "title": "공모전", "source": "allcon", "source_native_id": "1"}
    item = reader._candidate(original, raw)
    assert item.source_version == document_version(original) + ":v1"
    assert item.document["organization"]["name"] == "기관"
    assert "host: 기관" in item.evidence[-1].original_quote
    assert "eligibility_description" in item.evidence[0].original_quote
    assert "organization" not in original


def test_topic_keywords_do_not_mix_broad_opportunity_types():
    intent = SearchIntent("IT 취업 준비 공모전 정책", ["IT", "공모전", "정책", "취업"])
    resolved = resolve_intent(intent, SearchCommand(intent.semantic_query), TODAY)
    assert resolved.keywords == ["IT"]
    assert resolved.semantic_query == intent.semantic_query
    assert resolved.filters.category is None
    assert intent.keywords == ["IT", "공모전", "정책", "취업"]


def test_broad_career_query_keeps_its_only_keyword():
    intent = SearchIntent("취업 지원", ["취업"])
    assert resolve_intent(intent, SearchCommand("취업 지원"), TODAY).keywords == ["취업"]


def test_valid_candidate_below_first_thirty_survives_expiry_filter():
    backend = Backend()
    backend.candidates = [candidate(f"{i:02}") for i in range(40)]
    for item in backend.candidates[:35]:
        item.document["period_end"] = "2020-01-01"
    result = asyncio.run(service(backend).search(SearchCommand("IT 공모전 찾아줘")))
    assert result.status == "ok"
    assert [card.detail_id for card in result.results] == [f"{i:02}" for i in range(35, 40)]


def test_candidate_stage_log_has_counts_without_question(caplog):
    backend = Backend()
    with caplog.at_level("INFO", logger="taco_infocroll.api"):
        asyncio.run(service(backend).search(SearchCommand("private user question")))
    assert "retrieved=2 fresh=2 matched=2 relevant=2" in caplog.text
    assert "private user question" not in caplog.text


@pytest.mark.parametrize("quote", ["", "원문에 없는 데이터 분석 설명"])
def test_relevance_requires_verbatim_evidence(quote):
    from src.core.services.search_policy import relevant_candidates
    from src.core.types.ai_search import RelevanceSelection, RelevantCandidate

    selection = RelevanceSelection([RelevantCandidate("a", ["a:e"], "관련", quote)])
    with pytest.raises(AIProviderError, match="인용 구절"):
        relevant_candidates(selection, [candidate()], "데이터 분석")


@pytest.mark.parametrize(
    "question,text,expected",
    [
        ("양자 오류 정정 알고리즘 공모전", "양자내성암호 전환 경진대회", False),
        ("양자 오류 정정 알고리즘 공모전", "양자 오류 정정 알고리즘 개발", True),
        ("양자 오류 정정 공모전", "Quantum error correction challenge", True),
        ("양자내성암호 공모전", "양자 오류 정정 연구", False),
        ("양자내성암호 공모전", "양자내성암호 전환 경진대회", True),
        ("IT 공모전", "AI 실무 프로젝트 공모전", True),
    ],
)
def test_explicit_quantum_topic_is_grounded_in_selected_quote(question, text, expected):
    from src.core.services.search_policy import relevant_candidates
    from src.core.types.ai_search import RelevanceSelection, RelevantCandidate

    item = candidate()
    item.evidence[0].original_quote = text
    selected = RelevanceSelection([RelevantCandidate("a", ["a:e"], "직접 관련", text)])
    assert bool(relevant_candidates(selected, [item], question)) is expected


@pytest.mark.parametrize(
    "org,end,source,expected_count",
    [
        ("주식회사 이네이블테크", "2099-10-31", "allcon", 1),
        ("(주)이네이블테크", "2099-10-31", "campuspick", 1),
        ("다른기관", "2099-10-31", "allcon", 2),
        ("이네이블테크", "2099-11-01", "allcon", 2),
        ("", "2099-10-31", "allcon", 2),
    ],
)
def test_duplicate_event_identity_preserves_distinct_hosts_and_deadlines(
    org, end, source, expected_count
):
    from src.core.services.search_duplicates import group_search_duplicates

    first, second = candidate("a"), candidate("b")
    for item in (first, second):
        item.document.update(
            title="탑승머니 광고 디자인 공모전", organization={"name": "이네이블테크"}
        )
    second.document.update(organization={"name": org}, period_end=end, source=source)
    retained, groups = group_search_duplicates([first, second])
    assert len(retained) == expected_count
    if expected_count == 1:
        assert groups["a"] == [second]
        assert first.evidence[0].opportunity_id == "a"


def test_relevance_failure_is_not_described_as_no_matching_announcements():
    class Judge:
        async def select_relevant(self, command, intent, candidates):
            raise AIProviderError("관련성 판정 대상이 올바르지 않습니다.")

    result = asyncio.run(service(Backend(), relevance=Judge()).search(SearchCommand("백엔드 채용")))
    assert result.status == "degraded"
    assert "문제가 발생" in result.answer
    assert "조건에 맞는 결과" not in result.answer


def test_invalid_quote_does_not_discard_other_verified_candidates():
    from src.core.services.search_policy import relevant_candidates
    from src.core.types.ai_search import RelevanceSelection, RelevantCandidate

    first, second = candidate("a"), candidate("b")
    selection = RelevanceSelection(
        [
            RelevantCandidate("a", ["a:e"], "설명", "근거에 없는 구절"),
            RelevantCandidate("b", ["b:e"], "설명", "데이터 분석"),
        ]
    )
    assert relevant_candidates(selection, [first, second], "데이터 분석") == [second]


def test_relevance_pool_preserves_minority_categories_without_changing_rank():
    from src.core.services.search_policy import relevance_pool

    items = [candidate(str(i)) for i in range(14)]
    for c in items[:12]:
        c.document["category"] = "job"
    items[12].document["category"] = "contest"
    items[13].document["category"] = "government-policy"
    intent = SearchIntent("여러 유형 추천")
    pool = relevance_pool(items, intent)
    assert [c.detail_id for c in pool] == [str(i) for i in range(8)] + ["12", "13"]
    assert relevance_pool(items, intent, 0) == []
    assert relevance_pool([], intent) == []
    assert relevance_pool(items[:3], intent) == items[:3]
    items[0].document.pop("category")
    assert len(relevance_pool(items, intent)) == 10
    assert relevance_pool(items, intent, 1) == [items[1]]


@pytest.mark.parametrize("change", ["category", "deadline", "benefit", "compare", "plan"])
def test_relevance_pool_preserves_explicit_constraints(change):
    from src.core.services.search_policy import relevance_pool

    items = [candidate(str(i)) for i in range(12)]
    items[-1].document["category"] = "job"
    intent = SearchIntent("검색")
    if change == "category":
        intent.filters.category = "contest"
    elif change in {"deadline", "benefit"}:
        intent.sort = change
    else:
        intent.mode = change
    assert relevance_pool(items, intent) == items[:10]


def test_minority_category_reaches_judge_but_irrelevant_category_is_not_forced():
    from src.core.types.ai_search import RelevanceSelection, RelevantCandidate

    b = Backend()
    b.candidates = [candidate(str(i)) for i in range(14)]
    for i, c in enumerate(b.candidates):
        c.document["title"] = f"서로 다른 모집 {i}"
        c.document["category"] = "job" if i < 12 else "contest"
        c.source_version = document_version(c.document)

    class Judge:
        async def select_relevant(self, command, intent, candidates):
            assert len(candidates) == 10
            assert "12" in [c.detail_id for c in candidates]
            return RelevanceSelection(
                [RelevantCandidate("12", ["12:e"], "분석 경험", "데이터 분석")]
            )

    result = asyncio.run(service(b, relevance=Judge()).search(SearchCommand("분석 관련 추천")))
    assert result.status == "ok"
    assert [c.detail_id for c in result.results] == ["12"]


@pytest.mark.parametrize(
    "keyword, generic, specific",
    [
        ("IT", "청년 정책 competition", "AI/IT 실무 프로젝트"),
        ("IT", "It's Bolling Time", "IT개발 프로젝트"),
        ("디자인", "청년 아이디어 공모전", "제품 디자인 공모전"),
    ],
)
def test_relevance_pool_prefers_topic_title_within_category(keyword, generic, specific):
    from src.core.services.search_policy import relevance_pool

    items = [candidate(str(i)) for i in range(12)]
    for c in items[:10]:
        c.document.update(category="activity", title="교육")
    items[10].document["title"] = generic
    items[11].document["title"] = specific
    pool = relevance_pool(items, SearchIntent(keyword, [keyword]))
    assert items[11] in pool
    assert items[10] not in pool


def test_topic_representative_reaches_final_cards_and_stages_log_only_counts(caplog):
    from src.core.types.ai_search import RelevanceSelection, RelevantCandidate

    b = Backend()
    b.intent = SearchIntent("IT 취업 공모전 정책", ["IT"])
    b.candidates = [candidate(str(i)) for i in range(14)]
    for i, c in enumerate(b.candidates):
        c.document.update(title=f"IT 프로젝트 {i}", category="activity")
        if i == 12:
            c.document.update(title="청년 정책 공모전", category="contest")
        if i == 13:
            c.document.update(title="AI/IT 실무 공모전", category="contest")
        c.source_version = document_version(c.document)

    class Judge:
        async def select_relevant(self, command, intent, candidates):
            assert "13" in [c.detail_id for c in candidates]
            assert "12" not in [c.detail_id for c in candidates]
            return RelevanceSelection(
                [
                    RelevantCandidate(c.detail_id, [c.detail_id + ":e"], "관련", "데이터 분석")
                    for c in candidates
                ]
            )

    with caplog.at_level("INFO", logger="taco_infocroll.api"):
        result = asyncio.run(service(b, relevance=Judge()).search(SearchCommand("민감한 질문")))
    assert len(result.results) == 10
    assert result.results[-1].detail_id == "13"
    for stage in ("retrieved", "matched", "pool", "relevant", "final"):
        assert f"stage={stage}" in caplog.text
    assert "민감한 질문" not in caplog.text
    assert "AI/IT 실무 공모전" not in caplog.text


@pytest.mark.parametrize("stage", ["keyword", "embedding", "vector"])
def test_retrieval_failure_logs_safe_stage_without_sensitive_exception_text(stage, caplog):
    class FailingBackend(Backend):
        async def within(self, intent):
            return None

        async def retrieve(self, intent, limit):
            if stage == "keyword":
                raise AISearchUnavailableError("secret-keyword")
            return await super().retrieve(intent, limit)

    class Embedding:
        async def embed(self, text):
            if stage == "embedding":
                raise AIProviderError("secret-provider", status_code=503)
            return [1.0]

    class Vector:
        async def search(self, vector, limit, within=None):
            if stage == "vector":
                try:
                    raise TimeoutError("secret-dsn")
                except TimeoutError:
                    raise AISearchUnavailableError("secret-vector") from None
            return []

    b = FailingBackend()
    with caplog.at_level("WARNING", logger="taco_infocroll.api"):
        if stage == "keyword":
            with pytest.raises(AISearchUnavailableError):
                asyncio.run(
                    service(b, embedding=Embedding(), vector=Vector()).search(
                        SearchCommand("private-question")
                    )
                )
        else:
            result = asyncio.run(
                service(b, embedding=Embedding(), vector=Vector()).search(
                    SearchCommand("private-question")
                )
            )
            assert result.status == "degraded"
            assert result.retrieval_mode == "keyword"
            assert result.results
    assert f"stage={stage}" in caplog.text
    assert "request_id=" in caplog.text
    assert "elapsed_ms=" in caplog.text
    assert "secret-" not in caplog.text
    assert "private-question" not in caplog.text
    if stage == "embedding":
        assert "provider_status=503" in caplog.text
    if stage == "vector":
        assert "cause_type=TimeoutError" in caplog.text


def test_ten_results_and_followup_context_are_accepted():
    ids = [f"{i:024x}" for i in range(10)]
    request = AISearchRequest(message="추천", previous_result_ids=ids)
    assert request.limit == 10
    command = to_search_command(request)
    assert command.limit == 10 and command.previous_result_ids == ids
    intent = SearchIntent("IT", reference_indices=list(range(1, 11)))
    assert not resolve_intent(intent, command, TODAY).unresolved_conditions
    for body in ({"limit": 11}, {"limit": 0}, {"previous_result_ids": ids + ["a" * 24]}):
        with pytest.raises(ValidationError):
            AISearchRequest(message="추천", **body)


def test_natural_language_conditions_without_judge_fail_explicitly():
    b = Backend()
    b.intent.required_conditions = ["소득분위 무관"]
    with pytest.raises(AISearchUnavailableError, match="자연어 조건"):
        asyncio.run(service(b).search(SearchCommand("소득분위 무관 장학금")))


@pytest.mark.parametrize("references", [False, True])
def test_natural_language_conditions_search_and_verify_even_referenced_cards(references):
    from src.core.services.search_relevance import GroundedRelevanceJudge
    from src.core.types.ai_search import ConditionEvidence, FragmentSelection, RelevantFragment

    b = Backend()
    b.intent.required_conditions = ["전공 무관"]
    b.intent.use_previous_results = references

    class Selector:
        async def select_fragments(self, instructions, data):
            return FragmentSelection(
                [
                    RelevantFragment(
                        "c0e0p0", "확인", [ConditionEvidence(0, "supported", ["c0e0p0"])]
                    )
                ]
            )

    stages = []
    result = asyncio.run(
        service(b, relevance=GroundedRelevanceJudge(Selector())).search(
            SearchCommand("전공 무관인 것", previous_result_ids=["a", "b"]), progress=stages.append
        )
    )
    assert result.status == "ok"
    assert [c.detail_id for c in result.results] == ["a"]
    assert "searching" in stages


def test_unverified_conditions_explain_empty_results():
    from src.core.services.search_relevance import GroundedRelevanceJudge
    from tests.unit.test_search_relevance import Selector

    b = Backend()
    b.intent.required_conditions = ["소득분위 무관"]
    result = asyncio.run(
        service(b, relevance=GroundedRelevanceJudge(Selector(["c0e0p0"]))).search(
            SearchCommand("장학금")
        )
    )
    assert result.status == "no_results"
    assert "미기재" in result.answer
    assert not result.results


@pytest.mark.parametrize("conditions", [[" "], ["x" * 301], [str(i) for i in range(13)]])
def test_invalid_natural_language_conditions_are_not_silently_dropped(conditions):
    with pytest.raises(AIProviderError):
        resolve_intent(
            SearchIntent("검색", required_conditions=conditions), SearchCommand("검색"), TODAY
        )


@pytest.mark.parametrize(
    "category,title,expected",
    [
        ("youth-policy", "인문100년장학금", True),
        ("government-policy", "소득분위 무관 장학생 모집", True),
        ("activity", "인재 장학 프로그램", True),
        ("activity", "비대면 서포터즈 모집", False),
        ("job", "장학재단 회계직 채용", False),
        ("scholarship", "미래인재 지원", True),
    ],
)
def test_scholarship_matches_legacy_categories(category, title, expected):
    document = candidate().document
    document.update(category=category, title=title)
    intent = SearchIntent("장학금", filters=SearchFilters(category="scholarship"))
    assert matches(document, intent, TODAY) is expected


def test_scholarship_retrieval_does_not_require_missing_category():
    from unittest.mock import Mock

    repository = Mock()
    repository.find_many.return_value = ([], 0)
    retriever = ActivityRetriever(repository, Mock())
    asyncio.run(
        retriever.retrieve(
            SearchIntent("장학금", filters=SearchFilters(category="scholarship")), 40
        )
    )
    # `keyword_match`는 **낱말을 어떻게 맞출지** 고르는 축이다(조합이 정한다). 이 시험이 보는
    # 것은 그 축이 아니라 "없는 분류를 조건으로 넣지 않는다"이므로, 기본값으로 호출되는 것만
    # 확인한다 — 그 축을 빼면 조합 선택이 조용히 무시되는 상태로 돌아간다.
    repository.find_many.assert_called_once_with(
        keyword="장학", keyword_match="text", category=None, limit=40
    )


@pytest.mark.parametrize("fail", [False, True])
def test_expand_keyword_once_after_expiry_filter(fail):
    class Paged(Backend):
        async def within(self, intent):
            return None

        async def retrieve(self, intent, limit):
            limits.append(limit)
            if fail and limit > 40:
                raise AISearchUnavailableError()
            return self.candidates[:limit]

    limits = []
    backend = Paged()
    backend.candidates = [candidate(str(i)) for i in range(43)]
    for item in backend.candidates[:39] + backend.candidates[41:42]:
        item.document["period_end"] = "2020-01-01"
    result = asyncio.run(service(backend).search(SearchCommand("IT 공모전 찾아줘")))
    assert limits == [40, 80]
    assert [c.detail_id for c in result.results] == (["39"] if fail else ["39", "40", "42"])


def test_reload_batches_sources_and_keeps_order(fake_db, monkeypatch):
    from unittest.mock import Mock

    repo = ActivityRepository(fake_db)
    raw = MongoRawDocumentReader(fake_db)
    reader = ActivityRetriever(repo, raw)
    ids = []
    for source, native in [("allcon", "a"), ("allcon", "b"), ("thinkyou", "a")]:
        ids.append(
            str(
                fake_db.common_activities.insert_one(
                    {"source": source, "source_native_id": native, "title": "공모전"}
                ).inserted_id
            )
        )
        fake_db["raw_" + source].insert_one(
            {"source_native_id": native, "content_hash": source + native, "data": {}}
        )
    reads = Mock(wraps=raw.find_raw_documents)
    monkeypatch.setattr(raw, "find_raw_documents", reads)
    common = Mock(wraps=fake_db.common_activities.find)
    monkeypatch.setattr(fake_db.common_activities, "find", common)
    rows = asyncio.run(reader.reload([ids[2], ids[0], ids[2], "invalid", ids[1]]))
    assert [row.detail_id for row in rows] == [ids[2], ids[0], ids[1]]
    assert [row.source_version.split(":")[-1] for row in rows] == [
        "thinkyoua",
        "allcona",
        "allconb",
    ]
    assert common.call_count == 1
    assert reads.call_count == 2


def test_decision_cache_revalidates_evidence_and_skips_personalized_inputs():
    from unittest.mock import AsyncMock

    from src.api.services.ai_search_service import SearchDecisionCache
    from src.core.types.ai_search import RelevanceSelection, RelevantCandidate

    backend = Backend()
    backend.interpret = AsyncMock(wraps=backend.interpret)
    backend.select_relevant = AsyncMock(
        return_value=RelevanceSelection(
            [RelevantCandidate("a", ["a:e"], "직접 관련", "데이터 분석")]
        )
    )
    cache = SearchDecisionCache()

    def run(**kwargs):
        search = service(backend, relevance=backend, decision_cache=cache)
        return asyncio.run(search.search(SearchCommand("추천", **kwargs)))

    assert run().status == "ok"
    backend.candidates[0].evidence[0].verified_at = "changed"
    assert run().status == "ok"
    assert backend.interpret.await_count == backend.select_relevant.await_count == 1
    assert backend.reloads == 4
    backend.candidates[0].evidence[0].original_quote += " 신규"
    assert run().status == "ok"
    assert backend.select_relevant.await_count == 2
    assert run(profile=SearchProfile(age=22)).status == "ok"
    assert backend.interpret.await_count == 2
    assert backend.select_relevant.await_count == 3


def test_decision_cache_expiry_and_copy(monkeypatch):
    from src.api.services.ai_search_service import SearchDecisionCache

    cache = SearchDecisionCache()
    monkeypatch.setattr("time.monotonic", lambda: 10)
    cache.put(b"key", ["first"])
    cache.get(b"key").clear()
    assert cache.get(b"key") == ["first"]
    monkeypatch.setattr("time.monotonic", lambda: 130)
    assert cache.get(b"key") is None


class _ScopedBackend(Backend):
    """먼저 거르는 검색기. 벡터가 가리키는 공고의 원장 내용이 그 뒤 바뀌어 있다."""

    async def within(self, intent):
        return ["a"]


def test_vector_hit_survives_a_later_ledger_change_and_uses_current_content():
    """재색인이 밀린 공고를 버리면 검색에서 사라진다. 내용은 늘 원장의 지금 것을 쓴다."""
    backend = _ScopedBackend()
    seen = []

    class Vector:
        async def search(self, vector, limit, within=None):
            seen.append(within)
            return [SearchCandidate("a", {"title": "옛 제목"}, "old-version")]

    class Embedding:
        async def embed(self, text, *, document=False):
            return [1.0]

    async def nothing(intent, limit):
        return []

    backend.retrieve = nothing
    result = asyncio.run(
        service(backend, embedding=Embedding(), vector=Vector()).search(SearchCommand("데이터"))
    )
    assert seen == [["a"]]
    assert [card.title for card in result.results] == ["데이터 분석 공모전"]
    assert result.status == "ok"


def test_search_answers_with_words_when_the_model_refuses():
    backend = Backend()
    asked = []

    async def refuse(command, as_of):
        raise AIProviderError(status_code=402)

    async def remember(intent, limit):
        asked.append(intent.keywords)
        return backend.candidates

    class Never:
        async def __getattr__(self, name):
            raise AssertionError("모델이 막힌 동안 다른 모델 단계를 부르지 않는다")

    backend.interpret, backend.retrieve = refuse, remember
    search = service(
        backend, embedding=Never(), vector=Never(), reranker=Never(), relevance=Never()
    )
    result = asyncio.run(search.search(SearchCommand("데이터 분석 공모전 추천해줘")))
    assert result.status == "degraded"
    assert [card.detail_id for card in result.results] == ["a", "b"]
    assert asked[0] == ["데이터", "분석", "공모전"]
    assert result.claims == []
    assert len(result.warnings) == 1 and "낱말" in result.warnings[0]
    assert result.fault.status_code == 402


@pytest.mark.parametrize(
    ("status", "previous"), [(429, []), (402, ["a"])], ids=["limit", "follow-up"]
)
def test_words_do_not_replace_a_limit_or_a_follow_up(status, previous):
    backend = Backend()

    async def refuse(command, as_of):
        raise AIProviderError(status_code=status)

    backend.interpret = refuse
    with pytest.raises((AIProviderError, AISearchLimitError)):
        asyncio.run(
            service(backend).search(SearchCommand("그중 두 번째", previous_result_ids=previous))
        )


@pytest.mark.parametrize("stage", ["embedding", "relevance", "reranker", "generate"])
@pytest.mark.parametrize("status", [402, None])
def test_a_refused_stage_is_reported_but_a_rejected_answer_is_not(stage, status):
    backend = Backend()

    async def refuse(*args, **kwargs):
        raise AIProviderError(status_code=status)

    class Part:
        embed = rerank = select_relevant = refuse

    if stage == "generate":
        backend.generate = refuse
        search = service(backend)
    elif stage == "embedding":
        search = service(backend, embedding=Part(), vector=Part())
    else:
        search = service(backend, **{stage: Part()})
    result = asyncio.run(search.search(SearchCommand("데이터")))
    assert result.status == "degraded"
    assert (result.fault is not None) == (status is not None)


def test_words_are_not_remembered_as_the_interpretation():
    from src.api.services.ai_search_service import SearchDecisionCache

    backend, cache, answered = Backend(), SearchDecisionCache(), []

    async def recover(command, as_of):
        answered.append(command)
        if len(answered) == 1:
            raise AIProviderError(status_code=402)
        return backend.intent

    backend.interpret = recover
    search = service(backend, decision_cache=cache)
    assert asyncio.run(search.search(SearchCommand("데이터"))).fault is not None
    assert asyncio.run(search.search(SearchCommand("데이터"))).fault is None
    assert len(answered) == 2


def test_old_and_new_policy_values_do_not_conflict():
    parsed = SearchIntent("월세", filters=SearchFilters(category="youth-policy"))
    asked = SearchCommand("월세", filters=SearchFilters(category="government-policy"))
    assert resolve_intent(parsed, asked, date(2026, 12, 25)).unresolved_conditions == []
