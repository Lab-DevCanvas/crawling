"""추천·비교·지원 계획의 검색/생성 조정. 모든 외부 동작은 주입된 Port를 사용한다."""

import asyncio
import logging
import time
from collections import Counter, deque
from collections.abc import Callable
from contextvars import ContextVar
from datetime import datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

from src.core.ports.ai_search import (
    EmbeddingPort,
    GeneratorPort,
    KeywordRetrieverPort,
    QueryInterpreterPort,
    RelevancePort,
    RerankerPort,
    VectorRetrieverPort,
)
from src.core.ports.search_query_log import SearchQueryLogPort
from src.core.ports.search_stages import SearchStageRecorderPort
from src.core.ports.search_trace import SearchTracePort
from src.core.services.search_duplicates import group_search_duplicates
from src.core.services.search_policy import (
    candidate_matches,
    clear_invalid_plan_dates,
    eligibility,
    followup_intent,
    fuse,
    merged_profile,
    relevance_pool,
    relevant_candidates,
    resolve_intent,
    schedule_plan_dates,
    validate_generated,
)
from src.core.types.ai_search import (
    DuplicateSource,
    SearchCandidate,
    SearchCard,
    SearchCommand,
    SearchResult,
)
from src.core.types.search_trace import SearchTrace, StageTrace
from src.shared.errors.ai_search import (
    AIProviderError,
    AIProviderLimitError,
    AISearchBusyError,
    AISearchDailyLimitError,
    AISearchRateLimitError,
    AISearchUnavailableError,
)
from src.shared.identifiers import UNKNOWN_CORRELATION_ID

logger = logging.getLogger("taco_infocroll.api")

#: 요청 하나의 단계 기록을 모으는 자리.
#:
#: 문맥 변수인 이유가 둘이다. (1) **요청 하나의 수명만 산다** — 서비스 인스턴스에 두면 요청마다
#: 쌓여 프로세스 수명 동안 자라고, 그것이 평가 수집기를 운영에 끼우지 않는 이유였다.
#: (2) 단계를 적는 자리가 여덟 곳인데, 인자로 넘기면 그 여덟 곳과 그 사이의 함수 서명이 모두
#: 바뀐다. 비동기 작업마다 문맥이 복사되므로 동시에 도는 요청이 서로의 기록에 섞이지 않는다.
#:
#: `None`은 "적을 자리가 없다"는 뜻이다 — 기록을 쓰지 않는 조립에서는 식별자 목록조차 만들지 않는다.
_TRACE_STAGES: ContextVar[list[StageTrace] | None] = ContextVar("search_trace_stages", default=None)


class SearchAdmission:
    """단일 프로세스 로컬 파일럿 한도. 다중 worker 배포에는 공유 한도 저장소가 필요하다."""

    def __init__(self, per_minute: int, per_day: int, concurrency: int):
        self.per_minute, self.per_day, self.concurrency = per_minute, per_day, concurrency
        self.recent: deque[float] = deque()
        self.day = ""
        self.used = 0
        self.active = 0

    def enter(self, day: str) -> None:
        now = time.monotonic()
        while self.recent and self.recent[0] <= now - 60:
            self.recent.popleft()
        if day != self.day:
            self.day, self.used = day, 0
        if self.used >= self.per_day:
            raise AISearchDailyLimitError()
        if self.active >= self.concurrency:
            raise AISearchBusyError()
        if len(self.recent) >= self.per_minute:
            raise AISearchRateLimitError()
        self.recent.append(now)
        self.used += 1
        self.active += 1

    def leave(self) -> None:
        self.active -= 1


class AISearchService:
    def __init__(
        self,
        interpreter: QueryInterpreterPort,
        keyword: KeywordRetrieverPort,
        generator: GeneratorPort,
        admission: SearchAdmission,
        *,
        enabled: bool,
        timeout: float = 15,
        embedding: EmbeddingPort | None = None,
        vector: VectorRetrieverPort | None = None,
        reranker: RerankerPort | None = None,
        relevance: RelevancePort | None = None,
        query_log: SearchQueryLogPort | None = None,
        stage_recorder: SearchStageRecorderPort | None = None,
        trace: SearchTracePort | None = None,
        variant: str = "",
        trace_source: str = "operational",
    ):
        self.interpreter, self.keyword, self.generator = interpreter, keyword, generator
        self.admission, self.enabled, self.timeout = admission, enabled, timeout
        self.embedding, self.vector, self.reranker = embedding, vector, reranker
        self.relevance = relevance
        #: 실사용 질문을 남기는 자리. 없으면 남기지 않는다 — 기록은 검색의 전제가 아니다.
        self.query_log = query_log
        #: 단계별 관측을 적는 자리. **평가 회차만 끼운다** — 그 수집기는 회차 동안 메모리에
        #: 쌓여 증거 파일로 나가는 것이라, 운영 요청 경로가 끼우면 프로세스 수명 동안 자란다.
        #: 운영의 요청별 기록은 아래 `trace`가 맡는다(docs/evaluation-platform.md 4절).
        self.stage_recorder = stage_recorder
        #: 운영 요청 한 건을 되짚을 수 있게 내보내는 자리. 없으면 내보내지 않는다.
        self.trace = trace
        #: 이 서비스가 조립된 조합의 이름. 기록에 실어야 **무엇이 돌았는지**를 나중에 안다.
        self.variant = variant
        #: 기록에 실을 출처. 평가 회차가 운영과 같은 조립을 쓰므로 구별해야 집계가 성립한다.
        self.trace_source = trace_source

    async def search(
        self,
        command: SearchCommand,
        progress: Callable[[str], None] | None = None,
        correlation_id: str | None = None,
    ) -> SearchResult:
        """검색 한 건.

        `correlation_id`를 받는 이유: 이 서비스는 요청마다 자기 식별자(`request_id`)를 만들고
        그것만 로그와 응답에 싣는데, 오류 응답에 실려 나가는 것은 **미들웨어가 만든 다른
        식별자**다. 둘이 같은 줄에 적힌 곳이 없어서, 사용자가 신고한 오류 식별자로는 그 요청의
        성공 로그·단계 기록을 찾을 수 없었다. 두 식별자를 한 줄에 적어 그 틈을 메운다.
        부르는 쪽이 넘기지 않으면 미들웨어가 쓰는 것과 같은 값("unknown")으로 적는다.
        """
        if not self.enabled:
            raise AISearchUnavailableError("AI_SEARCH_ENABLED 설정을 켜주세요.")
        now = datetime.now(ZoneInfo("Asia/Seoul"))
        self.admission.enter(now.date().isoformat())
        start = time.monotonic()
        request_id = str(uuid4())
        # 단계 기록을 모을 자리. **요청 하나의 수명만** 살도록 문맥 변수에 둔다 — 인스턴스에
        # 두면 요청마다 쌓여 프로세스 수명 동안 자라고(평가 수집기가 그래서 운영에 끼지 않는다),
        # 모든 단계에 인자로 넘기면 여덟 자리를 고쳐야 한다. 기록할 자리가 없으면 만들지 않는다.
        token = _TRACE_STAGES.set([] if self.trace is not None else None)
        try:
            async with asyncio.timeout(self.timeout):
                result = await self._search(
                    command, now, request_id, progress or (lambda stage: None)
                )
            logger.info(
                "ai_search request_id=%s correlation_id=%s mode=%s status=%s "
                "count=%d total_ms=%.0f",
                request_id,
                correlation_id or UNKNOWN_CORRELATION_ID,
                result.retrieval_mode,
                result.status,
                len(result.results),
                (time.monotonic() - start) * 1000,
            )
            self._remember(command, result)
            self._trace(
                request_id,
                correlation_id,
                status=result.status,
                retrieval_mode=result.retrieval_mode,
                total_ms=(time.monotonic() - start) * 1000,
            )
            return result
        except AIProviderError as exc:
            if exc.status_code == 429:
                raise AIProviderLimitError() from None
            raise
        except TimeoutError:
            raise AISearchUnavailableError("검색 처리 시간이 초과되었습니다.") from None
        finally:
            # 실패한 요청도 기록한다 — **되짚을 값이 가장 큰 쪽이 그쪽이다.** 성공했을 때는 위에서
            # 이미 넘겼으므로, 여기서는 아직 넘기지 않은 경우만 넘긴다.
            self._trace(
                request_id,
                correlation_id,
                status="failed",
                retrieval_mode="unknown",
                total_ms=(time.monotonic() - start) * 1000,
            )
            _TRACE_STAGES.reset(token)
            self.admission.leave()

    def _remember(self, command: SearchCommand, result: SearchResult) -> None:
        """실사용 질문을 남긴다. **실패를 삼킨다.**

        삼키는 이유: 기록은 나중에 평가 질문과 대조하려고 두는 것이고, 검색의 전제가 아니다.
        여기서 올리면 저장소가 흔들릴 때 **사용자의 검색이 실패한다** — 쓸모와 대가가 맞지 않는다.
        무엇이 왜 실패했는지는 로그에 남겨, 기록이 조용히 비어 가는 것을 알 수 있게 한다.
        """
        if self.query_log is None:
            return
        try:
            self.query_log.record(
                message=command.message, result_count=len(result.results), status=result.status
            )
        except Exception:  # noqa: BLE001 - 기록 실패가 검색을 깨뜨리지 않게 한다
            logger.warning("검색 질문 기록 실패", exc_info=True)

    def _trace(
        self,
        request_id: str,
        correlation_id: str | None,
        *,
        status: str,
        retrieval_mode: str,
        total_ms: float,
    ) -> None:
        """요청 하나의 기록을 내보낸다. **실패를 삼키고, 한 요청에 한 번만 내보낸다.**

        한 번만 내보내는 장치가 필요한 이유: 성공 경로와 `finally`가 **둘 다** 부른다(실패한
        요청도 남겨야 하고, 되짚을 값은 그쪽이 더 크다). 모은 자리를 비워 두 번째 호출이 스스로
        돌아가게 한다 — 부르는 쪽이 "이미 넘겼나"를 기억하지 않아도 된다.
        """
        stages = _TRACE_STAGES.get()
        if self.trace is None or stages is None:
            return
        _TRACE_STAGES.set(None)
        try:
            self.trace.record(
                SearchTrace(
                    request_id=request_id,
                    correlation_id=correlation_id or UNKNOWN_CORRELATION_ID,
                    variant=self.variant,
                    source=self.trace_source,
                    status=status,
                    retrieval_mode=retrieval_mode,
                    total_ms=total_ms,
                    stages=tuple(stages),
                )
            )
        except Exception:  # noqa: BLE001 - 기록 실패가 검색을 깨뜨리지 않게 한다
            logger.warning("검색 기록 실패 request_id=%s", request_id, exc_info=True)

    def _marks(self, candidates: list[SearchCandidate]) -> tuple[str, ...]:
        """단계에 들어온 후보의 식별자. 적을 자리가 없으면 만들지 않는다."""
        if self.stage_recorder is None and self.trace is None:
            return ()
        return tuple(candidate.detail_id for candidate in candidates)

    def _observe(
        self,
        request_id: str,
        name: str,
        entered: tuple[str, ...],
        left: list[SearchCandidate],
        started: float,
    ) -> None:
        """단계 하나가 받은 후보와 내보낸 후보를 적는다. **실패를 삼킨다.**

        삼키는 이유는 `_remember()`와 같다 — 적는 일은 나중에 범인을 지목하려고 두는 것이고
        검색의 전제가 아니다. 떨어진 후보를 따로 넘기지 않는다: 들어온 것에서 나간 것을 뺀
        것이라, 두 벌로 담으면 한쪽만 고쳐질 수 있다.

        받는 자리가 둘이다 — 평가 회차의 수집기와 운영의 요청별 기록. **같은 값을 두 번 만들지
        않고** 한 번 만들어 양쪽에 넘긴다.
        """
        elapsed_ms = (time.monotonic() - started) * 1000
        left_ids = tuple(candidate.detail_id for candidate in left)
        stages = _TRACE_STAGES.get()
        if stages is not None:
            # 이 목록은 **요청 하나의 수명**만 산다. 인스턴스에 두면 프로세스 수명 동안 자란다.
            stages.append(StageTrace(name, entered, left_ids, elapsed_ms))
        if self.stage_recorder is None:
            return
        try:
            self.stage_recorder.observe(
                request_id=request_id,
                name=name,
                entered=entered,
                left=list(left_ids),
                elapsed_ms=elapsed_ms,
            )
        except Exception:  # noqa: BLE001 - 관측 기록 실패가 검색을 깨뜨리지 않게 한다
            logger.warning("검색 단계 관측 기록 실패 stage=%s", name, exc_info=True)

    async def _search(
        self,
        command: SearchCommand,
        now: datetime,
        request_id: str,
        progress: Callable[[str], None],
    ) -> SearchResult:
        progress("interpreting")
        intent = resolve_intent(
            followup_intent(command) or await self.interpreter.interpret(command, now.isoformat()),
            command,
            now.date(),
        )
        result = SearchResult(
            request_id, now.isoformat(), "ok", "", intent.filters, mode=intent.mode
        )
        if intent.unresolved_conditions:
            result.status = "needs_clarification"
            result.clarifying_question = " ".join(intent.unresolved_conditions)
            result.answer = result.clarifying_question
            return result
        progress("searching")
        references = intent.use_previous_results or bool(intent.reference_indices)
        started = time.monotonic()
        if references:
            ids = (
                [command.previous_result_ids[i - 1] for i in intent.reference_indices]
                if intent.reference_indices
                else command.previous_result_ids
            )
            if not ids:
                result.status = "needs_clarification"
                result.answer = result.clarifying_question = (
                    "대상 공고를 먼저 검색하거나 선택해주세요."
                )
                return result
            candidates = await self.keyword.reload(ids)
            # 요청한 식별자가 들어오고, 원장에 아직 남아 있는 것이 나간다.
            entered = tuple(ids) if self.stage_recorder is not None else ()
        else:
            candidates = await self._retrieve(intent, result)
            # 출발점이라 들어온 것이 없다. 찾아낸 것을 그대로 들어온 것으로 두면 단계 지표가
            # 맡는 범위가 "찾았는데 잃은 것"으로 분명해진다 — 못 찾은 것은 재현율이 말한다.
            entered = self._marks(candidates)
        self._observe(request_id, "retrieval", entered, candidates, started)
        self._log_categories(request_id, "retrieved", candidates)
        progress("filtering")
        retrieved_count = len(candidates)
        started, entered = time.monotonic(), self._marks(candidates)
        # Vector index only supplies IDs/versions; current ledger is the authority for all content.
        fresh = {
            c.detail_id: c for c in await self.keyword.reload([c.detail_id for c in candidates])
        }
        candidates = [
            fresh[c.detail_id]
            for c in candidates
            if c.detail_id in fresh and c.source_version == fresh[c.detail_id].source_version
        ]
        self._observe(request_id, "freshness", entered, candidates, started)
        fresh_count = len(candidates)
        profile = merged_profile(command, intent)
        started, entered = time.monotonic(), self._marks(candidates)
        candidates = [
            c
            for c in candidates
            if candidate_matches(c, intent, now.date())
            and (not intent.require_eligible or eligibility(c.document, profile) == "eligible")
        ]
        if not references and intent.profile.age is not None:
            candidates = [c for c in candidates if eligibility(c.document, profile) != "ineligible"]
        self._observe(request_id, "filter", entered, candidates, started)
        self._log_categories(request_id, "matched", candidates)
        matched_count = len(candidates)
        duplicate_groups: dict[str, list[SearchCandidate]] = {}
        if not references:
            started, entered = time.monotonic(), self._marks(candidates)
            candidates, duplicate_groups = group_search_duplicates(candidates)
            self._observe(request_id, "duplicates", entered, candidates, started)
        if self.relevance and candidates and not references:
            started, entered = time.monotonic(), self._marks(candidates)
            try:
                pool = relevance_pool(candidates, intent)
                self._log_categories(request_id, "pool", pool)
                selected = await self.relevance.select_relevant(command, intent, pool)
                candidates = relevant_candidates(selected, pool, command.message)
            except AIProviderError as exc:
                if exc.status_code == 429:
                    raise
                logger.warning("ai_relevance request_id=%s error=%s", request_id, str(exc))
                candidates = []
                result.warnings.append(
                    "질문과 공고의 관련성을 확인하지 못했습니다. 다시 시도해주세요."
                )
            self._observe(request_id, "relevance", entered, candidates, started)
        logger.info(
            "ai_search_candidates request_id=%s retrieved=%d fresh=%d matched=%d relevant=%d",
            request_id,
            retrieved_count,
            fresh_count,
            matched_count,
            len(candidates),
        )
        self._log_categories(request_id, "relevant", candidates)
        if self.reranker and candidates and not references:
            started, entered = time.monotonic(), self._marks(candidates)
            try:
                ranked = await self.reranker.rerank(intent.semantic_query, candidates[:30], 10)
                allowed = {c.detail_id: c for c in candidates}
                if (
                    not ranked
                    or len({c.detail_id for c in ranked}) != len(ranked)
                    or any(c.detail_id not in allowed for c in ranked)
                ):
                    raise AIProviderError()
                candidates = [allowed[c.detail_id] for c in ranked]
                if result.retrieval_mode == "hybrid":
                    result.retrieval_mode = "hybrid_rerank"
            except AIProviderError as exc:
                if exc.status_code == 429:
                    raise
                result.warnings.append("재정렬 실패로 기존 검색 순위를 사용했습니다.")
            self._observe(request_id, "reranker", entered, candidates, started)
        if intent.sort == "deadline":
            candidates.sort(key=lambda c: str(c.document.get("period_end") or "9999"))
        elif intent.sort == "benefit":
            candidates.sort(
                key=lambda c: max(
                    [b.get("amount_krw") or 0 for b in c.document.get("benefits", [])] or [0]
                ),
                reverse=True,
            )
        started, entered = time.monotonic(), self._marks(candidates)
        candidates = (
            candidates[: command.limit]
            if references
            else relevance_pool(candidates, intent, command.limit)
        )
        self._observe(request_id, "limit", entered, candidates, started)
        self._log_categories(request_id, "final", candidates)
        if not candidates:
            result.status = "degraded" if result.warnings else "no_results"
            result.answer = (
                "검색 처리 중 문제가 발생했습니다. 잠시 후 다시 시도해주세요."
                if result.warnings
                else "현재 확인 가능한 공고 중 조건에 맞는 결과를 찾지 못했습니다."
            )
            return result
        if intent.mode == "compare" and len(candidates) < 2:
            result.status = "needs_clarification"
            result.answer = result.clarifying_question = (
                "비교하려면 확인 가능한 공고가 두 개 이상 필요합니다."
            )
            return result
        progress("generating")
        try:
            # Leave time for final ledger recheck and a deterministic fallback.
            async with asyncio.timeout(max(1, self.timeout / 2)):
                generated = await self.generator.generate(
                    command, intent, candidates, now.isoformat()
                )
            if intent.mode == "plan":
                schedule_plan_dates(generated, candidates, now.date())
            if clear_invalid_plan_dates(generated, candidates, now.date()):
                result.warnings.append("공고 기간으로 확인할 수 없는 제안 날짜를 제외했습니다.")
            validate_generated(generated, candidates, now.date(), intent.mode)
        except (AIProviderError, TimeoutError) as exc:
            if isinstance(exc, AIProviderError) and exc.status_code == 429:
                raise
            logger.warning(
                "ai_generation request_id=%s error=%s reason=%s",
                request_id,
                type(exc).__name__,
                str(exc),
            )
            generated = None
            result.warnings.append("답변 생성 또는 근거 검증 실패로 공고 정보만 표시합니다.")
        progress("verifying")
        started, entered = time.monotonic(), self._marks(candidates)
        final_ids = [c.detail_id for c in candidates]
        final_ids.extend(
            d.detail_id for c in candidates for d in duplicate_groups.get(c.detail_id, [])
        )
        final = {c.detail_id: c for c in await self.keyword.reload(final_ids)}
        unchanged = [
            c
            for c in candidates
            if c.detail_id in final
            and c.source_version == final[c.detail_id].source_version
            and candidate_matches(final[c.detail_id], intent, now.date())
        ]
        if len(unchanged) != len(candidates):
            generated = None
            result.warnings.append("처리 중 변경된 공고를 제외했습니다. 다시 검색해주세요.")
        candidates = unchanged
        self._observe(request_id, "recheck", entered, candidates, started)
        reasons = {r.detail_id: r for r in generated.recommendations} if generated else {}
        for c in candidates:
            d = c.document
            reason = reasons.get(c.detail_id)
            result.results.append(
                SearchCard(
                    c.detail_id,
                    d.get("title", ""),
                    (d.get("organization") or {}).get("name"),
                    [b.get("amount") or b.get("type") or "" for b in d.get("benefits", [])],
                    d.get("period_start"),
                    d.get("period_end"),
                    d.get("detail_url"),
                    reason.reason
                    if reason
                    else "검색 조건으로 찾은 공고입니다. 세부 자격은 원문에서 확인해주세요.",
                    eligibility(d, profile),
                    reason.citation_ids if reason else [e.evidence_id for e in c.evidence],
                    regions=d.get("regions") or [],
                    eligibility_description=d.get("eligibility_description"),
                    duplicate_sources=[
                        DuplicateSource(
                            duplicate.detail_id,
                            duplicate.document.get("source", ""),
                            duplicate.document.get("detail_url"),
                        )
                        for duplicate in duplicate_groups.get(c.detail_id, [])
                        if duplicate.detail_id in final
                        and duplicate.source_version == final[duplicate.detail_id].source_version
                    ],
                )
            )
        result.citations = [e for c in candidates for e in c.evidence]
        if generated:
            result.claims = generated.claims
            result.comparisons, result.plan = generated.comparisons, generated.plan
            result.answer = "\n".join(c.text for c in generated.claims)
        else:
            result.answer = f"현재 확인 가능한 공고 {len(candidates)}건을 표시합니다. 생성 설명은 제공하지 못했습니다."
        if result.warnings:
            result.status = "degraded"
        return result

    @staticmethod
    def _log_categories(request_id: str, stage: str, candidates: list[SearchCandidate]) -> None:
        logger.info(
            "ai_search_categories request_id=%s stage=%s counts=%s",
            request_id,
            stage,
            dict(Counter(c.document.get("category") or "unknown" for c in candidates)),
        )

    async def _retrieve(self, intent, result: SearchResult) -> list[SearchCandidate]:
        async def run_stage(stage, operation):
            started = time.monotonic()
            try:
                return await operation
            except Exception as exc:
                cause = exc.__cause__ or exc.__context__
                logger.warning(
                    "ai_search_retrieval_failed request_id=%s stage=%s error_type=%s "
                    "cause_type=%s provider_status=%s elapsed_ms=%.0f",
                    result.request_id,
                    stage,
                    type(exc).__name__,
                    type(cause).__name__ if cause is not None else "none",
                    exc.status_code if isinstance(exc, AIProviderError) else None,
                    (time.monotonic() - started) * 1000,
                )
                raise

        async def vector_search():
            assert self.embedding is not None and self.vector is not None
            vector = await run_stage("embedding", self.embedding.embed(intent.semantic_query))
            return await run_stage("vector", self.vector.search(vector, 40))

        tasks = [run_stage("keyword", self.keyword.retrieve(intent, 40))]
        if self.embedding and self.vector:
            tasks.append(vector_search())
        outcomes = await asyncio.gather(*tasks, return_exceptions=True)
        rankings = []
        for index, outcome in enumerate(outcomes):
            if isinstance(outcome, AIProviderError) and outcome.status_code == 429:
                raise outcome
            if isinstance(outcome, BaseException):
                result.warnings.append(
                    "키워드 검색 실패"
                    if index == 0
                    else "의미 검색 실패로 키워드 검색을 사용합니다."
                )
            else:
                rankings.append(outcome)
        if not rankings:
            raise AISearchUnavailableError()
        # A vector-only fallback would need an explicit vector-only public mode; fail closed instead.
        if isinstance(outcomes[0], BaseException):
            raise AISearchUnavailableError("키워드 검색을 사용할 수 없습니다.")
        if len(outcomes) == 2 and not isinstance(outcomes[1], BaseException):
            result.retrieval_mode = "hybrid"
        # 최신성·마감·명시 조건을 검사하기 전에 후보를 30개로 잘라 버리지 않는다.
        # 각 검색기는 최대 40건이므로 합집합도 최대 80건으로 제한된다.
        return fuse(rankings, limit=sum(len(ranking) for ranking in rankings))
