"""변경 작업을 공고별로 색인한다. 완료 벡터 재사용·최신 버전 확인·실패 격리를 담당한다."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from src.core.ports.ai_search import EmbeddingPort, KeywordRetrieverPort
from src.core.ports.chunking import ChunkerPort
from src.core.ports.search_sync import SearchEventReaderPort, SearchSyncStorePort
from src.core.services.search_failures import FailureLedger
from src.core.services.search_indexing import chunk_options, select_chunks
from src.core.services.search_policy import is_closed
from src.core.types.ai_search import SearchCandidate
from src.shared.errors.ai_search import AIProviderError, AISearchLimitError
from src.shared.secret_scrub import scrub

#: 공급자가 계정 자체를 거절한 응답(인증·결제·권한).
ACCOUNT_REFUSALS = frozenset({401, 402, 403})


async def _read_batch(
    reader: KeywordRetrieverPort, jobs: list[dict]
) -> dict[str, SearchCandidate] | None:
    """묶음 조회 실패 시 단건 조회로 돌아가 실패를 공고별로 격리한다."""
    if len(jobs) < 2:
        return None
    try:
        return {c.detail_id: c for c in await reader.reload([job["detail_id"] for job in jobs])}
    except Exception:
        return None


def _receive(events: SearchEventReaderPort, store: SearchSyncStorePort) -> int:
    """새 변경을 작업으로 옮긴다. 계속 들어와도 처리 단계로 넘어가게 횟수를 묶는다."""
    received = 0
    for _ in range(20):
        incoming = events.after(store.cursor(), 500)
        if not incoming:
            break
        store.ingest(incoming)
        received += len(incoming)
        if len(incoming) < 500:
            break
    return received


def _priority(job: dict, batch: dict[str, SearchCandidate], today: date) -> int:
    """미색인 우선으로 뽑은 창 안에서 모집 중인 공고를 먼저 처리한다."""
    item = batch.get(job["detail_id"])
    if not item or is_closed(item.document, today):
        return 0
    return 1 if item.document.get("period_status") in ("ongoing", "always_open") else 2


def _versions(candidates: list[SearchCandidate]) -> list[tuple[str, str]]:
    return [(c.detail_id, c.source_version) for c in candidates]


class _SyncRound:
    """색인 회차 하나. 작업을 하나씩 처리하며 요약과 실패 사유를 모은다."""

    def __init__(
        self,
        store: SearchSyncStorePort,
        reader: KeywordRetrieverPort,
        embedding: EmbeddingPort,
        chunker: ChunkerPort,
        *,
        received: int,
    ) -> None:
        self._store, self._reader = store, reader
        self._embedding, self._chunker = embedding, chunker
        self._today = datetime.now(ZoneInfo("Asia/Seoul")).date()
        self._batch: dict[str, SearchCandidate] | None = None
        #: 지금 작업이 어느 단계에 있는가. 실패하면 이 이름이 사유와 함께 남는다.
        self._stage = "source_read"
        #: 한도가 소진돼, 새 벡터를 만들지 않고 처리할 수 있는 것만 처리하는 중.
        self._cache_only = False
        # 실패 사유를 모은다. 사유는 작업 상태 표의 `error` 열에만 남고 **재시도가 성공하면
        # 지워지므로**, 요약에 실어야 회차가 끝난 뒤에도 남는다(그 근거는 `search_failures`).
        self._failures = FailureLedger()
        # `deferred`가 필요한 이유: 한도에 걸려 미뤄진 작업은 실패도 완료도 아니라 다른 세 수치가
        # 모두 0이 된다. 그러면 **"할 일이 없었다"와 "할 일이 있었지만 한도 때문에 못 했다"가 같은
        # 모양**이 되고, 부르는 쪽은 큐가 비었다고 판단해 초록으로 끝낸다 — 큐는 그대로다.
        #
        # `abandoned`가 필요한 이유: 몇 번 실패한 작업은 더 집어 들지 않는다. 그 수를 올리지 않으면
        # 그 공고는 영구히 미색인으로 남고 회차는 초록으로 끝난다.
        self._summary = {
            "received": received,
            "done": 0,
            "failed": 0,
            "embedded": 0,
            "reused": 0,
            "skipped_closed": 0,
            "cache_hits": 0,
            "cache_misses": 0,
            "deferred": 0,
            "abandoned": 0,
        }

    async def run(self, limit: int) -> dict[str, int]:
        if jobs := self._store.pending(limit):
            batch = self._batch = await _read_batch(self._reader, jobs)
            if batch is not None:
                jobs.sort(key=lambda job: _priority(job, batch, self._today))
        while jobs:
            job = jobs.pop(0)
            self._stage = "source_read"
            try:
                await self._index(job)
            except AISearchLimitError:
                self._store.defer(job)
                self._summary["deferred"] += 1
                if not self._cache_only:
                    # 한도 소진 후에는 원문이 그대로인 기존 공고와 삭제만 처리한다.
                    self._cache_only = True
                    jobs = self._store.indexed_pending(limit)
                    self._batch = await _read_batch(self._reader, jobs)
            except Exception as exc:
                if isinstance(exc, AIProviderError) and exc.status_code in ACCOUNT_REFUSALS:
                    self._stop_for_account(job, exc)
                    break
                self._fail(job, exc)
        # 빈 회차에도 **같은 키를 둔다.** 없으면 읽는 쪽이 "사유가 없다"와 "그 키가 없다"를
        # 가려야 하고, 한 번 빠뜨리면 그 회차의 사유가 조용히 안 보인다.
        return {**self._summary, **self._failures.payload()}

    async def _index(self, job: dict) -> None:
        """공고 하나를 읽고 벡터를 갖춰 끝낸다."""
        detail_id = job["detail_id"]
        if self._batch is None:
            candidates = await self._reader.reload([detail_id])
        else:
            candidates = [self._batch[detail_id]] if detail_id in self._batch else []
        if candidates and is_closed(candidates[0].document, self._today):
            await self._close(job)
            return
        records = await self._vectors(candidates)
        self._stage = "source_recheck"
        if _versions(candidates) != _versions(await self._reader.reload([detail_id])):
            raise ValueError("source changed during embedding")
        self._finish(job, records)

    async def _close(self, job: dict) -> None:
        """마감된 공고는 벡터를 만들지 않는다. 그사이 다시 열렸으면 실패로 두어 다음에 다시 본다."""
        self._stage = "source_recheck"
        current = await self._reader.reload([job["detail_id"]])
        if not current:
            self._finish(job, [])
            return
        if not is_closed(current[0].document, self._today):
            raise ValueError("source reopened")
        self._stage = "finish"
        self._store.skip_closed(job)
        self._summary["skipped_closed"] += 1
        self._summary["done"] += 1

    def _finish(self, job: dict, records: list[tuple[str, SearchCandidate, list[float]]]) -> None:
        self._stage = "finish"
        self._store.finish(job, records)
        self._summary["done"] += 1

    async def _vectors(
        self, candidates: list[SearchCandidate]
    ) -> list[tuple[str, SearchCandidate, list[float]]]:
        """조각마다 벡터 하나. 이미 값을 치른 것은 다시 만들지 않는다."""
        options = [await chunk_options(c, self._chunker) for c in candidates]
        self._stage = "cache_read"
        keys = list(dict.fromkeys(k for group in options for option in group for k in option))
        cached = self._store.cached_embeddings(keys)
        chunks = {k: v for group in options for k, v in select_chunks(group, cached).items()}
        cached = {k: v for k, v in cached.items() if k in chunks}
        # 첫 누락에서 한도에 걸려도 뒤쪽 청크의 적중 여부까지 기록한다.
        self._summary["cache_hits"] += len(cached)
        self._summary["cache_misses"] += len(chunks) - len(cached)
        records = []
        for key, (candidate, text) in chunks.items():
            if key in cached:
                self._summary["reused"] += 1
            else:
                cached[key] = await self._embed(key, text)
            records.append((key, candidate, cached[key]))
        return records

    async def _embed(self, key: str, text: str) -> list[float]:
        if self._cache_only:
            raise AISearchLimitError()
        self._stage = "embedding"
        vector = await self._embedding.embed(text, document=True)
        self._stage = "checkpoint"
        self._store.checkpoint(key, vector)
        self._summary["embedded"] += 1
        return vector

    def _stop_for_account(self, job: dict, exc: AIProviderError) -> None:
        """공고가 아니라 계정의 문제라 다음 작업도 같은 이유로 실패한다.

        계속하면 하루 한도와 공고별 시도 횟수를 모두 쓰고, 정상 공고가 포기 상태가 된다.
        """
        self._store.defer(job)
        self._summary["deferred"] += 1
        self._note(job, exc, f"{type(exc).__name__}:{exc.status_code}", abandoned=False)

    def _fail(self, job: dict, exc: Exception) -> None:
        # 작업 상태 표에는 예외 **종류만** 남긴다. 그 열은 100자이고 재시도가 성공하면
        # 덮여 지워지는 자리라, 긴 글을 둘 곳이 아니다.
        reason = type(exc).__name__
        if isinstance(exc, AIProviderError) and exc.status_code is not None:
            reason += f":{exc.status_code}"
        # 포기 여부는 **같은 호출이 그 자리에서 돌려준다** — 포기는 시도 횟수가 소진될 때
        # 확정되고 그 판정이 실패 기록과 한 트랜잭션에 있다. 그래서 사유 원장에 포기
        # 여부를 나중에 덮어쓰는 경로가 필요하지 않다.
        abandoned = self._store.fail(job, reason, self._stage)
        if abandoned:
            self._summary["abandoned"] += 1
        self._note(job, exc, reason, abandoned=abandoned)

    def _note(self, job: dict, exc: Exception, kind: str, *, abandoned: bool) -> None:
        """실패 하나를 센다. 종류만으로는 왜 터졌는지 보이지 않아 메시지도 남긴다.

        비밀값은 나가는 길목에서 지운다 — 외부 키는 URL 쿼리에 실려 다니므로 HTTP 예외의 문구에
        그대로 들어 있다.
        """
        self._summary["failed"] += 1
        self._failures.record(
            kind=kind,
            stage=self._stage,
            item_id=str(job["detail_id"]),
            message=scrub(str(exc)),
            abandoned=abandoned,
        )


async def sync_once(
    events: SearchEventReaderPort,
    store: SearchSyncStorePort,
    reader: KeywordRetrieverPort,
    embedding: EmbeddingPort,
    chunker: ChunkerPort,
    limit: int = 20,
) -> dict[str, int]:
    """변경을 받아 작업으로 옮기고 `limit`건까지 색인한다. 요약을 돌려준다."""
    received = _receive(events, store)
    return await _SyncRound(store, reader, embedding, chunker, received=received).run(limit)
