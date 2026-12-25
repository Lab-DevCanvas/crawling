"""추천·비교·지원 계획의 검색/생성 조정. 모든 외부 동작은 주입된 Port를 사용한다."""

import asyncio
import hashlib
import json
import logging
import time
from collections import Counter, deque
from collections.abc import Awaitable, Callable
from copy import deepcopy
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime
from threading import Lock
from typing import Any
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
from src.core.ports.product_analytics import ProductAnalyticsPort
from src.core.ports.search_query_log import SearchQueryLogPort
from src.core.ports.search_stages import (
    SearchCallRecorderPort,
    SearchStageRecorderPort,
)
from src.core.ports.search_trace import SearchTracePort
from src.core.services.search_duplicates import group_search_duplicates
from src.core.services.search_interpretation_decision import plain_intent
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
from src.core.services.search_trace import SearchTrace, active_trace, record
from src.core.types.ai_search import (
    DuplicateSource,
    GeneratedAnswer,
    SearchCandidate,
    SearchCard,
    SearchCommand,
    SearchFilters,
    SearchIntent,
    SearchProfile,
    SearchResult,
)
from src.shared.config.product_events import TEXT_LIMIT
from src.shared.errors.ai_search import (
    AIProviderError,
    AIProviderLimitError,
    AISearchBusyError,
    AISearchDailyLimitError,
    AISearchRateLimitError,
    AISearchUnavailableError,
)
from src.shared.errors.base import AppError

logger = logging.getLogger("taco_infocroll.api")


def _condition_count(filters: SearchFilters) -> int:
    """채워진 조건의 수. 조건의 값은 바깥으로 나가지 않는다."""
    return sum(value not in (None, False) for value in asdict(filters).values())


class SearchDecisionCache:
    """운영 프로세스에서 짧게 공유한다. 키에는 요청 원문 대신 해시만 둔다."""

    def __init__(self):
        self.entries: dict[bytes, tuple[float, Any]] = {}
        self.lock = Lock()

    @staticmethod
    def key(*parts: object) -> bytes:
        return hashlib.sha256(
            json.dumps(parts, ensure_ascii=False, sort_keys=True).encode()
        ).digest()

    def get(self, key: bytes):
        with self.lock:
            item = self.entries.get(key)
            if item and item[0] > time.monotonic():
                return deepcopy(item[1])
            self.entries.pop(key, None)
            return None

    def put(self, key: bytes, value: Any) -> None:
        with self.lock:
            now = time.monotonic()
            self.entries.pop(key, None)
            while self.entries:
                oldest = next(iter(self.entries))
                if len(self.entries) < 256 and self.entries[oldest][0] > now:
                    break
                del self.entries[oldest]
            self.entries[key] = (now + 120, deepcopy(value))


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


@dataclass
class _SearchRun:
    """검색 한 번이 단계 사이에 들고 다니는 것. 단계 메서드가 읽고 고친다."""

    command: SearchCommand
    today: date
    as_of: str
    request_id: str
    #: 이 시각(단조 시계)까지 끝내야 한다.
    deadline: float
    intent: SearchIntent
    result: SearchResult
    profile: SearchProfile
    #: 이 요청에 캐시를 써도 될 때만 있다. 개인 조건이나 앞선 대화가 있으면 쓰지 않는다.
    cache: SearchDecisionCache | None
    query_key: bytes
    #: 모델이 질문을 해석하지 못해 낱말만으로 찾는 중. 판정·재정렬·문장 생성을 건너뛴다.
    words_only: bool
    #: 재정렬이 정한 순서를 그대로 보여 준다.
    ranked: bool = False
    #: 재정렬이 후보를 모두 보고 맞는 공고가 없다고 했다.
    nothing_fits: bool = False
    candidates: list[SearchCandidate] = field(default_factory=list)
    duplicates: dict[str, list[SearchCandidate]] = field(default_factory=dict)
    #: 답을 내기 직전에 다시 읽은 원장.
    final: dict[str, SearchCandidate] = field(default_factory=dict)
    keyword_full: bool = False
    retrieved_count: int = 0
    fresh_count: int = 0
    matched_count: int = 0

    @property
    def references(self) -> bool:
        """새로 찾지 않고 앞선 결과를 가리키는 질문인가."""
        return self.intent.use_previous_results or bool(self.intent.reference_indices)

    def ask(self, question: str) -> SearchResult:
        """결과 대신 되묻는다."""
        self.result.status = "needs_clarification"
        self.result.answer = self.result.clarifying_question = question
        return self.result

    def rejection(self, candidate: SearchCandidate) -> list[str]:
        """이 후보를 빼야 하는 이유. 비어 있으면 통과다."""
        if not candidate_matches(candidate, self.intent, self.today):
            return ["structured_filter"]
        check_age = not self.references and self.intent.profile.age is not None
        if self.intent.require_eligible or check_age:
            eligible = eligibility(candidate.document, self.profile)
            if self.intent.require_eligible and eligible != "eligible":
                return ["eligibility_" + eligible]
            if check_age and eligible == "ineligible":
                return ["profile_age"]
        return []

    def still_current(self, candidate: SearchCandidate) -> bool:
        """다시 읽은 원장에서도 내용이 그대로인가."""
        latest = self.final.get(candidate.detail_id)
        return latest is not None and latest.source_version == candidate.source_version


def _note_refusal(result: SearchResult, error: BaseException) -> None:
    """공급자가 거절한 단계를 결과에 남긴다. 답은 나가지만 부르는 쪽이 그 거절을 알린다.

    상태 코드가 없으면 거절이 아니라 모델의 답이 근거와 어긋나 우리가 버린 것이다. 장애로 알리지 않는다.
    """
    if isinstance(error, AIProviderError) and error.status_code is not None:
        result.fault = error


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
        call_recorder: SearchCallRecorderPort | None = None,
        trace_store: SearchTracePort | None = None,
        trace_metadata: dict | None = None,
        analytics: ProductAnalyticsPort | None = None,
        decision_cache: SearchDecisionCache | None = None,
    ):
        self.decision_cache = decision_cache
        self.interpreter, self.keyword, self.generator = interpreter, keyword, generator
        self.admission, self.enabled, self.timeout = admission, enabled, timeout
        self.embedding, self.vector, self.reranker = embedding, vector, reranker
        self.relevance = relevance
        #: 실사용 질문을 남기는 자리. 없으면 남기지 않는다 — 기록은 검색의 전제가 아니다.
        self.query_log = query_log
        #: 평가용 후보 관측은 기존 계약을 유지한다. 운영 진단은 별도 trace_store에 기록한다.
        self.stage_recorder = stage_recorder
        #: 공급자 호출 시간을 평가 회차로 내보내는 자리. 운영 조립은 끼우지 않는다.
        self.call_recorder = call_recorder
        self.trace_store = trace_store
        self.trace_metadata = trace_metadata or {}
        #: 제품 이벤트를 남기는 수단. 요청 경로만 넘긴다.
        self.analytics = analytics

    async def search(
        self,
        command: SearchCommand,
        progress: Callable[[str], None] | None = None,
        *,
        request_id: str | None = None,
    ) -> SearchResult:
        now = datetime.now(ZoneInfo("Asia/Seoul"))
        request_id = request_id or str(uuid4())
        trace = SearchTrace(
            request_id,
            self.trace_store,
            command.conversation_id,
            command.message_id,
            call_recorder=self.call_recorder,
        )
        token = active_trace.set(trace)
        admitted = False

        async def report(stage: str) -> None:
            if progress:
                progress(stage)
            await record(stage, "started")

        try:
            await record(
                "request",
                "started",
                {
                    "message": command.message,
                    "history": [asdict(h) for h in command.history],
                    "filters": asdict(command.filters),
                    "previous_result_ids": command.previous_result_ids,
                    "profile_fields": [
                        k for k, v in asdict(command.profile).items() if v is not None
                    ]
                    if command.profile
                    else [],
                    "limit": command.limit,
                    "configuration": self.trace_metadata,
                },
            )
            if not self.enabled:
                raise AISearchUnavailableError("AI_SEARCH_ENABLED 설정을 켜주세요.")
            trace.stage = "admission"
            self.admission.enter(now.date().isoformat())
            admitted = True
            async with asyncio.timeout(self.timeout):
                result = await self._search(command, now, request_id, report)
            await record(
                "result",
                result.status,
                {
                    "answer": result.answer,
                    "result_ids": [c.detail_id for c in result.results],
                    "claims": [asdict(c) for c in result.claims],
                    "citation_ids": [c.evidence_id for c in result.citations],
                    "warnings": result.warnings,
                    "clarifying_question": result.clarifying_question,
                    "retrieval_mode": result.retrieval_mode,
                },
                (time.monotonic() - trace.started) * 1000,
            )
            await trace.flush()
            logger.info(
                "ai_search request_id=%s status=%s count=%d trace_storage=%s",
                request_id,
                result.status,
                len(result.results),
                trace.storage_status,
            )
            self._remember(command, result)
            self._announce(command, result)
            return result
        except asyncio.CancelledError:
            self._announce_unfinished(command, "cancelled")
            await record(trace.stage, "cancelled")
            raise
        except Exception as exc:
            self._announce_unfinished(command, "failed")
            error = exc
            if isinstance(exc, AIProviderError) and exc.status_code == 429:
                error = AIProviderLimitError()
            elif isinstance(exc, TimeoutError):
                error = AISearchUnavailableError("검색 처리 시간이 초과되었습니다.")
            await record(
                getattr(exc, "search_stage", trace.stage),
                "failed",
                {
                    "error_type": type(exc).__name__,
                    "code": getattr(error, "code", "INTERNAL_ERROR"),
                    "provider_status": getattr(exc, "status_code", None),
                },
                (time.monotonic() - trace.started) * 1000,
            )
            if isinstance(error, AppError):
                error.details = {**(error.details or {}), **trace.payload()}
            if error is not exc:
                raise error from None
            raise
        finally:
            if admitted:
                self.admission.leave()
            active_trace.reset(token)
            # 실패·취소·시간 초과로 끝난 요청의 기록은 여기서 저장된다.
            await trace.flush()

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

    def _announce(self, command: SearchCommand, result: SearchResult) -> None:
        """끝난 검색을 제품 이벤트로 남긴다. 질문은 로그인한 사람의 것만 바깥으로 나간다(선언이 정한다)."""
        if self.analytics is None:
            return
        found = len(result.results)
        conditions = _condition_count(result.interpreted_filters)
        try:
            self.analytics.track(
                "search.submitted",
                {
                    "status": result.status,
                    "mode": result.mode,
                    "result_count": found,
                    "condition_count": conditions,
                    "search_text": command.message[:TEXT_LIMIT],
                },
            )
            if result.status == "no_results":
                self.analytics.track(
                    "search.empty", {"mode": result.mode, "condition_count": conditions}
                )
            if command.history or command.previous_result_ids:
                self.analytics.track(
                    "search.refined", {"status": result.status, "condition_count": conditions}
                )
            if result.mode == "compare":
                self.analytics.track(
                    "compare.started", {"status": result.status, "result_count": found}
                )
            if result.plan:
                self.analytics.track("plan.created", {"result_count": found})
        except Exception:  # noqa: BLE001 - 분석 실패가 검색을 깨뜨리지 않게 한다
            logger.warning("제품 이벤트 기록 실패", exc_info=True)

    def _announce_unfinished(self, command: SearchCommand, status: str) -> None:
        """결과 없이 끝난 검색. 유형과 결과 수는 모르므로 적지 않는다."""
        if self.analytics is None:
            return
        try:
            self.analytics.track(
                "search.submitted",
                {
                    "status": status,
                    "condition_count": _condition_count(command.filters),
                    "search_text": command.message[:TEXT_LIMIT],
                },
            )
        except Exception:  # noqa: BLE001 - 분석 실패가 원래 실패를 가리지 않게 한다
            logger.warning("제품 이벤트 기록 실패", exc_info=True)

    def _marks(self, candidates: list[SearchCandidate]) -> tuple[str, ...]:
        """단계에 들어온 후보의 식별자. 적을 자리가 없으면 만들지 않는다."""
        if self.stage_recorder is None and active_trace.get() is None:
            return ()
        return tuple(candidate.detail_id for candidate in candidates)

    async def _observe(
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
        """
        left_ids = [c.detail_id for c in left]
        await record(
            name,
            "completed",
            {
                "entered": list(entered),
                "left": left_ids,
                "removed": [i for i in entered if i not in set(left_ids)],
            },
            (time.monotonic() - started) * 1000,
        )
        if self.stage_recorder is None:
            return
        try:
            self.stage_recorder.observe(
                request_id=request_id,
                name=name,
                entered=entered,
                left=[candidate.detail_id for candidate in left],
                elapsed_ms=(time.monotonic() - started) * 1000,
            )
        except Exception:  # noqa: BLE001 - 관측 기록 실패가 검색을 깨뜨리지 않게 한다
            logger.warning("검색 단계 관측 기록 실패 stage=%s", name, exc_info=True)

    async def _search(
        self,
        command: SearchCommand,
        now: datetime,
        request_id: str,
        progress: Callable[[str], Awaitable[None]],
    ) -> SearchResult:
        """단계를 순서대로 부른다. 단계가 결과를 확정하면(되묻기·결과 없음) 거기서 끝난다."""
        deadline = time.monotonic() + self.timeout
        await progress("interpreting")
        run = await self._interpret(command, now, request_id, deadline)
        if run.intent.unresolved_conditions:
            return run.ask(" ".join(run.intent.unresolved_conditions))
        await progress("searching")
        if not await self._collect(run):
            return run.ask("대상 공고를 먼저 검색하거나 선택해주세요.")
        await progress("filtering")
        await self._confirm(run)
        await self._filter(run)
        await self._judge(run)
        await self._rerank(run)
        await self._order(run)
        if not run.candidates:
            return self._nothing_found(run)
        if run.intent.mode == "compare" and len(run.candidates) < 2:
            return run.ask("비교하려면 확인 가능한 공고가 두 개 이상 필요합니다.")
        await progress("generating")
        generated = await self._generate(run)
        await progress("verifying")
        generated = await self._recheck(run, generated)
        return self._compose(run, generated)

    async def _interpret(
        self, command: SearchCommand, now: datetime, request_id: str, deadline: float
    ) -> _SearchRun:
        """질문을 검색 조건으로 바꾼다. 모델이 답하지 못하면 질문의 낱말로 대신한다."""
        started = time.monotonic()
        cache = self.decision_cache
        if command.profile is not None or command.history or command.previous_result_ids:
            cache = None
        parsed = followup_intent(command)
        if parsed is not None:
            cache = None
        query_key = b""
        if cache:
            request = replace(command, conversation_id=None, message_id=None)
            query_key = cache.key(self.trace_metadata, now.date().isoformat(), asdict(request))
            parsed = cache.get(query_key)
            await record("interpret_cache", "miss" if parsed is None else "hit")
        words_only, fault = False, None
        if parsed is None:
            try:
                parsed = await self.interpreter.interpret(command, now.isoformat())
            except AIProviderError as exc:
                # 한도(429)는 잠시 뒤 풀리므로 그대로 알린다. 앞선 결과를 가리키는 질문은 낱말로
                # 대신할 수 없다 — "그중 두 번째"를 낱말로 찾으면 엉뚱한 공고가 나온다.
                if exc.status_code == 429 or command.previous_result_ids:
                    raise
                logger.error(
                    "ai_search_words_only request_id=%s provider_status=%s",
                    request_id,
                    exc.status_code,
                )
                await record("interpreting", "failed", {"provider_status": exc.status_code})
                parsed, words_only, cache = plain_intent(command), True, None
                fault = exc
            if cache:
                cache.put(query_key, parsed)
        intent = resolve_intent(parsed, command, now.date())
        if words_only:
            # 유형 조건이 없으므로 "공모전" 같은 유형 낱말이 순위를 가르는 유일한 신호다.
            intent.keywords = parsed.keywords
        await record(
            "interpreting",
            "completed",
            {
                "semantic_query": intent.semantic_query,
                "keywords": intent.keywords,
                "filters": asdict(intent.filters),
                "required_conditions": intent.required_conditions,
                "preferences": intent.preferences,
                "unresolved_conditions": intent.unresolved_conditions,
                "mode": intent.mode,
                "reference_indices": intent.reference_indices,
                "use_previous_results": intent.use_previous_results,
                "words_only": words_only,
            },
            (time.monotonic() - started) * 1000,
        )
        result = SearchResult(
            request_id, now.isoformat(), "ok", "", intent.filters, mode=intent.mode, fault=fault
        )
        if words_only:
            result.warnings.append(
                "AI가 질문을 해석하지 못해 낱말이 맞는 공고만 표시합니다. "
                "대상과 조건은 원문에서 확인해주세요."
            )
        return _SearchRun(
            command=command,
            today=now.date(),
            as_of=now.isoformat(),
            request_id=request_id,
            deadline=deadline,
            intent=intent,
            result=result,
            profile=merged_profile(command, intent),
            cache=cache,
            query_key=query_key,
            words_only=words_only,
        )

    async def _collect(self, run: _SearchRun) -> bool:
        """후보를 모은다. 앞선 결과를 가리키는데 그 결과가 없으면 `False`."""
        started = time.monotonic()
        intent, command = run.intent, run.command
        if run.references:
            ids = (
                [command.previous_result_ids[i - 1] for i in intent.reference_indices]
                if intent.reference_indices
                else command.previous_result_ids
            )
            if not ids:
                return False
            run.candidates = await self.keyword.reload(ids)
            # 요청한 식별자가 들어오고, 원장에 아직 남아 있는 것이 나간다.
            entered = tuple(ids)
        else:
            run.candidates, run.keyword_full = await self._retrieve(run)
            # 출발점이라 들어온 것이 없다. 찾아낸 것을 그대로 들어온 것으로 두면 단계 지표가
            # 맡는 범위가 "찾았는데 잃은 것"으로 분명해진다 — 못 찾은 것은 재현율이 말한다.
            entered = self._marks(run.candidates)
        await self._observe(run.request_id, "retrieval", entered, run.candidates, started)
        self._log_categories(run.request_id, "retrieved", run.candidates)
        return True

    async def _ledger(self, batch: list[SearchCandidate]) -> list[SearchCandidate]:
        """후보를 원장의 지금 내용으로 바꾼다. 원장에 없는 것은 빠진다.

        벡터를 만든 뒤에 공고가 바뀌었어도 빼지 않는다. 벡터는 "비슷한가"를 고르는 데만 쓰였고
        조건·근거·답변은 모두 여기서 읽은 내용으로 다시 판정한다. 바뀐 것을 빼면 재색인이 밀린
        동안 대부분의 공고가 검색에서 사라진다.
        """
        fresh = {c.detail_id: c for c in await self.keyword.reload([c.detail_id for c in batch])}
        return [fresh[c.detail_id] for c in batch if c.detail_id in fresh]

    async def _confirm(self, run: _SearchRun) -> None:
        """원장의 지금 내용으로 바꾸고, 쓸 후보가 모자라면 낱말 검색을 한 번 넓힌다."""
        started, entered = time.monotonic(), self._marks(run.candidates)
        run.retrieved_count = len(run.candidates)
        await record("freshness", "started")
        seen = {c.detail_id for c in run.candidates}
        run.candidates = await self._ledger(run.candidates)
        # 기존 순위와 생성 시간을 보전하고, 더 읽을 가능성이 있는 키워드 경로만 한 번 확장한다.
        if (
            not run.references
            and run.keyword_full
            and run.intent.mode == "recommend"
            and sum(not run.rejection(c) for c in run.candidates) < run.command.limit
            and run.deadline - time.monotonic() > self.timeout / 2
        ):
            try:
                async with asyncio.timeout(min(3.0, (run.deadline - time.monotonic()) / 3)):
                    wider = await self.keyword.retrieve(run.intent, 80)
                    extra = [c for c in wider if c.detail_id not in seen][:40]
                    if extra:
                        run.candidates.extend(await self._ledger(extra))
                        run.retrieved_count += len(extra)
                        entered += self._marks(extra)
                await record("keyword_expansion", "completed", {"count": len(extra)})
            except (TimeoutError, AISearchUnavailableError) as exc:
                await record("keyword_expansion", "failed", {"error_type": type(exc).__name__})
        await self._observe(run.request_id, "freshness", entered, run.candidates, started)
        run.fresh_count = len(run.candidates)

    async def _filter(self, run: _SearchRun) -> None:
        """조건에 어긋나는 후보와 같은 공고의 사본을 뺀다."""
        started, entered = time.monotonic(), self._marks(run.candidates)
        await record("filter", "started")
        verdicts = [(c, run.rejection(c)) for c in run.candidates]
        run.candidates = [c for c, reasons in verdicts if not reasons]
        await record(
            "filter_decisions",
            "completed",
            {"decisions": [{"id": c.detail_id, "removed_by": r} for c, r in verdicts]},
        )
        await self._observe(run.request_id, "filter", entered, run.candidates, started)
        self._log_categories(run.request_id, "matched", run.candidates)
        run.matched_count = len(run.candidates)
        if not run.references:
            started, entered = time.monotonic(), self._marks(run.candidates)
            run.candidates, run.duplicates = group_search_duplicates(run.candidates)
            await self._observe(run.request_id, "duplicates", entered, run.candidates, started)

    async def _judge(self, run: _SearchRun) -> None:
        """질문을 직접 충족하는 후보만 남긴다. 판정하지 못하면 아무것도 통과시키지 않는다."""
        intent = run.intent
        if intent.required_conditions and self.relevance is None:
            raise AISearchUnavailableError("자연어 조건을 검증하는 검색 기능을 사용할 수 없습니다.")
        if (
            self.relevance
            and run.candidates
            and not run.words_only
            and (not run.references or intent.required_conditions)
        ):
            started, entered = time.monotonic(), self._marks(run.candidates)
            try:
                run.candidates = await self._relevant(run)
            except AIProviderError as exc:
                await record(
                    "relevance",
                    "failed",
                    {"error_type": type(exc).__name__, "provider_status": exc.status_code},
                )
                if exc.status_code == 429:
                    raise
                logger.warning("ai_relevance request_id=%s error=%s", run.request_id, str(exc))
                run.candidates = []
                _note_refusal(run.result, exc)
                run.result.warnings.append(
                    "질문과 공고의 관련성을 확인하지 못했습니다. 다시 시도해주세요."
                )
            await self._observe(run.request_id, "relevance", entered, run.candidates, started)
        logger.info(
            "ai_search_candidates request_id=%s retrieved=%d fresh=%d matched=%d relevant=%d",
            run.request_id,
            run.retrieved_count,
            run.fresh_count,
            run.matched_count,
            len(run.candidates),
        )
        self._log_categories(run.request_id, "relevant", run.candidates)

    async def _relevant(self, run: _SearchRun) -> list[SearchCandidate]:
        """판정기를 부르거나, 같은 후보·같은 질문의 앞선 판정을 다시 쓴다."""
        assert self.relevance is not None
        pool = relevance_pool(run.candidates, run.intent)
        self._log_categories(run.request_id, "pool", pool)
        await record("relevance", "started")
        selected, key = None, b""
        if run.cache:
            # 매 조회마다 달라지는 확인 시각만 제외한다. 순위와 실제 인용 문구도 키에 포함한다.
            evidence = [
                (
                    c.detail_id,
                    c.source_version,
                    [asdict(replace(e, verified_at="")) for e in c.evidence],
                )
                for c in pool
            ]
            key = run.cache.key(run.query_key.hex(), asdict(run.intent), evidence)
            selected = run.cache.get(key)
            await record("relevance_cache", "miss" if selected is None else "hit")
        hit = selected is not None
        if selected is None:
            selected = await self.relevance.select_relevant(run.command, run.intent, pool)
        chosen = relevant_candidates(selected, pool, run.command.message)
        if run.cache and not hit and chosen and selected.grounded:
            run.cache.put(key, selected)
        return chosen

    async def _rerank(self, run: _SearchRun) -> None:
        """앞자리를 다시 매긴다. 실패하면 앞선 순위를 그대로 쓰고, 빈 답이면 맞는 공고가 없는 것이다."""
        if not self.reranker or not run.candidates or run.references or run.words_only:
            return
        started, entered = time.monotonic(), self._marks(run.candidates)
        try:
            await record("reranker", "started")
            ranked = await self.reranker.rerank(run.intent.semantic_query, run.candidates, 10)
            allowed = {c.detail_id: c for c in run.candidates}
            if len({c.detail_id for c in ranked}) != len(ranked) or any(
                c.detail_id not in allowed for c in ranked
            ):
                raise AIProviderError()
            run.candidates = [allowed[c.detail_id] for c in ranked]
            run.ranked, run.nothing_fits = self.reranker.final_order, not ranked
            if run.result.retrieval_mode == "hybrid":
                run.result.retrieval_mode = "hybrid_rerank"
        except AIProviderError as exc:
            await record(
                "reranker",
                "failed",
                {"error_type": type(exc).__name__, "provider_status": exc.status_code},
            )
            if exc.status_code == 429:
                raise
            _note_refusal(run.result, exc)
            run.result.warnings.append("재정렬 실패로 기존 검색 순위를 사용했습니다.")
        await self._observe(run.request_id, "reranker", entered, run.candidates, started)

    async def _order(self, run: _SearchRun) -> None:
        """질문이 원한 순서로 세우고 보여 줄 수만 남긴다."""
        if run.intent.sort == "deadline":
            run.candidates.sort(key=lambda c: str(c.document.get("period_end") or "9999"))
        elif run.intent.sort == "benefit":
            run.candidates.sort(
                key=lambda c: max(
                    [b.get("amount_krw") or 0 for b in c.document.get("benefits", [])] or [0]
                ),
                reverse=True,
            )
        started, entered = time.monotonic(), self._marks(run.candidates)
        # 낱말로만 찾을 때는 유형별로 한 자리씩 주지 않는다. 판정이 없어 무관한 공고가 그대로 남는다.
        # 재정렬이 최종 순서를 정했을 때도 주지 않는다. 유형이 다르다는 이유로 그 순서를 뒤집게 된다.
        run.candidates = (
            run.candidates[: run.command.limit]
            if run.references or run.words_only or run.ranked
            else relevance_pool(run.candidates, run.intent, run.command.limit)
        )
        await self._observe(run.request_id, "limit", entered, run.candidates, started)
        self._log_categories(run.request_id, "final", run.candidates)

    @staticmethod
    def _nothing_found(run: _SearchRun) -> SearchResult:
        """결과가 없는 답. **못 찾은 것과 처리에 실패한 것을 가른다.**

        검색 일부가 실패했어도 재정렬이 후보를 보고 맞는 것이 없다고 했으면 다시 시도하라고 하지 않는다.
        """
        result = run.result
        failed = bool(result.warnings) and not run.nothing_fits
        result.status = "degraded" if result.warnings else "no_results"
        result.answer = (
            "검색 처리 중 문제가 발생했습니다. 잠시 후 다시 시도해주세요."
            if failed
            else "현재 확인 가능한 공고 중 조건에 맞는 결과를 찾지 못했습니다."
        )
        if run.intent.required_conditions and not result.warnings:
            result.answer = (
                "검색한 후보의 근거에서 요청하신 필수 조건을 모두 확인할 수 있는 공고를 "
                "찾지 못했습니다. 조건이 미기재된 공고는 충족으로 판단하지 않았습니다."
            )
        return result

    async def _generate(self, run: _SearchRun) -> GeneratedAnswer | None:
        """답변 문장을 만든다. 만들지 못하거나 근거와 어긋나면 `None`이고 공고만 보여 준다."""
        if run.words_only:
            return None
        intent, candidates, result = run.intent, run.candidates, run.result
        try:
            # 끝의 원장 재확인과 문장 없는 답을 만들 시간을 남긴다.
            async with asyncio.timeout(max(1, self.timeout / 2)):
                generated = await self.generator.generate(
                    run.command, intent, candidates, run.as_of
                )
            await record("generating", "completed", asdict(generated))
            await record("generation_validation", "started")
            if intent.mode == "plan":
                schedule_plan_dates(generated, candidates, run.today)
            if clear_invalid_plan_dates(generated, candidates, run.today):
                result.warnings.append("공고 기간으로 확인할 수 없는 제안 날짜를 제외했습니다.")
            validate_generated(generated, candidates, run.today, intent.mode)
        except (AIProviderError, TimeoutError) as exc:
            if isinstance(exc, AIProviderError) and exc.status_code == 429:
                raise
            logger.warning(
                "ai_generation request_id=%s error=%s reason=%s",
                run.request_id,
                type(exc).__name__,
                str(exc),
            )
            trace = active_trace.get()
            await record(
                trace.stage if trace else "generating", "failed", {"error_type": type(exc).__name__}
            )
            _note_refusal(result, exc)
            result.warnings.append("답변 생성 또는 근거 검증 실패로 공고 정보만 표시합니다.")
            return None
        await record("generation_validation", "completed")
        return generated

    async def _recheck(
        self, run: _SearchRun, generated: GeneratedAnswer | None
    ) -> GeneratedAnswer | None:
        """처리하는 동안 바뀐 공고를 뺀다. 하나라도 빠지면 그것을 근거로 쓴 문장도 버린다."""
        started, entered = time.monotonic(), self._marks(run.candidates)
        ids = [c.detail_id for c in run.candidates]
        ids.extend(d.detail_id for c in run.candidates for d in run.duplicates.get(c.detail_id, []))
        await record("recheck", "started")
        run.final = {c.detail_id: c for c in await self.keyword.reload(ids)}
        unchanged = [
            c
            for c in run.candidates
            if run.still_current(c)
            and candidate_matches(run.final[c.detail_id], run.intent, run.today)
        ]
        if len(unchanged) != len(run.candidates):
            generated = None
            run.result.warnings.append("처리 중 변경된 공고를 제외했습니다. 다시 검색해주세요.")
        run.candidates = unchanged
        await self._observe(run.request_id, "recheck", entered, run.candidates, started)
        return generated

    @staticmethod
    def _compose(run: _SearchRun, generated: GeneratedAnswer | None) -> SearchResult:
        """화면에 보낼 카드와 답변을 채운다."""
        result = run.result
        reasons = {r.detail_id: r for r in generated.recommendations} if generated else {}
        for c in run.candidates:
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
                    eligibility(d, run.profile),
                    reason.citation_ids if reason else [e.evidence_id for e in c.evidence],
                    regions=d.get("regions") or [],
                    eligibility_description=d.get("eligibility_description"),
                    duplicate_sources=[
                        DuplicateSource(
                            duplicate.detail_id,
                            duplicate.document.get("source", ""),
                            duplicate.document.get("detail_url"),
                        )
                        for duplicate in run.duplicates.get(c.detail_id, [])
                        if run.still_current(duplicate)
                    ],
                )
            )
        result.citations = [e for c in run.candidates for e in c.evidence]
        if generated:
            result.claims = generated.claims
            result.comparisons, result.plan = generated.comparisons, generated.plan
            result.answer = "\n".join(c.text for c in generated.claims)
        else:
            result.answer = (
                f"현재 확인 가능한 공고 {len(run.candidates)}건을 표시합니다. "
                "생성 설명은 제공하지 못했습니다."
            )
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

    async def _retrieve(self, run: _SearchRun) -> tuple[list[SearchCandidate], bool]:
        intent, result = run.intent, run.result

        async def run_stage(stage, operation):
            started = time.monotonic()
            try:
                await record(stage, "started")
                outcome = await operation
                await record(stage, "completed", {"count": len(outcome)})
                return outcome
            except Exception as exc:
                await record(
                    stage,
                    "failed",
                    {
                        "error_type": type(exc).__name__,
                        "cause_type": type(exc.__cause__ or exc.__context__).__name__
                        if exc.__cause__ or exc.__context__
                        else None,
                        "provider_status": getattr(exc, "status_code", None),
                    },
                )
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
            vector, within = await asyncio.gather(
                run_stage("embedding", self.embedding.embed(intent.semantic_query)),
                self.keyword.within(intent),
            )
            return await run_stage("vector", self.vector.search(vector, 40, within))

        tasks = [run_stage("keyword", self.keyword.retrieve(intent, 40))]
        # 해석이 막힌 계정은 임베딩도 막혀 있다. 낱말만 쓴다고 이미 알렸으므로 부르지 않는다.
        if self.embedding and self.vector and not run.words_only:
            tasks.append(vector_search())
        outcomes = await asyncio.gather(*tasks, return_exceptions=True)
        rankings = []
        for index, outcome in enumerate(outcomes):
            if isinstance(outcome, AIProviderError) and outcome.status_code == 429:
                raise outcome
            if isinstance(outcome, BaseException):
                _note_refusal(result, outcome)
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
        return fuse(rankings, limit=sum(len(ranking) for ranking in rankings)), len(
            outcomes[0]
        ) == 40
