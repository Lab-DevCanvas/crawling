"""변경 작업을 공고별로 색인한다. 완료 벡터 재사용·최신 버전 확인·실패 격리를 담당한다."""

from datetime import datetime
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


async def sync_once(
    events: SearchEventReaderPort,
    store: SearchSyncStorePort,
    reader: KeywordRetrieverPort,
    embedding: EmbeddingPort,
    chunker: ChunkerPort,
    limit: int = 20,
) -> dict[str, int]:
    # 작업 예산과 독립적으로 수신하되 계속 유입돼도 처리 단계로 넘어간다.
    received = 0
    for _ in range(20):
        incoming = events.after(store.cursor(), 500)
        if not incoming:
            break
        store.ingest(incoming)
        received += len(incoming)
        if len(incoming) < 500:
            break
    # `deferred`가 필요한 이유: 한도에 걸려 미뤄진 작업은 실패도 완료도 아니라 다른 세 수치가
    # 모두 0이 된다. 그러면 **"할 일이 없었다"와 "할 일이 있었지만 한도 때문에 못 했다"가 같은
    # 모양**이 되고, 부르는 쪽은 큐가 비었다고 판단해 초록으로 끝낸다 — 큐는 그대로다.
    summary = {
        "received": received,
        "done": 0,
        "failed": 0,
        "embedded": 0,
        "reused": 0,
        "skipped_closed": 0,
        "cache_hits": 0,
        "cache_misses": 0,
        "deferred": 0,
        # `abandoned`가 필요한 이유: 몇 번 실패한 작업은 더 집어 들지 않는데, 그 상태를
        # **읽는 곳이 하나도 없었다.** 그래서 그 공고는 영구히 미색인으로 남고 회차는
        # 초록으로 끝났다. 이번 회차에 포기된 수를 올려 부르는 쪽이 알 수 있게 한다.
        "abandoned": 0,
    }
    # 실패 사유를 모은다. 사유는 작업 상태 표의 `error` 열에만 남고 **재시도가 성공하면
    # 지워지므로**, 요약에 실어야 회차가 끝난 뒤에도 남는다(그 근거는 `search_failures`).
    failures = FailureLedger()
    jobs = store.pending(limit)
    if not jobs:
        # 빈 회차에도 **같은 키를 둔다.** 없으면 읽는 쪽이 "사유가 없다"와 "그 키가 없다"를
        # 가려야 하고, 한 번 빠뜨리면 그 회차의 사유가 조용히 안 보인다.
        summary.update(failures.payload())
        return summary
    cache_only = False
    batch = await _read_batch(reader, jobs)
    today = datetime.now(ZoneInfo("Asia/Seoul")).date()
    if batch is not None:
        # 미색인 우선으로 뽑은 창 안에서 모집 중인 공고를 먼저 처리한다.
        def priority(job: dict) -> int:
            item = batch.get(job["detail_id"]) if batch is not None else None
            if not item or is_closed(item.document, today):
                return 0
            return 1 if item.document.get("period_status") in ("ongoing", "always_open") else 2

        jobs.sort(key=priority)
    while jobs:
        job = jobs.pop(0)
        stage = "source_read"
        try:
            detail_id = job["detail_id"]
            if batch is None:
                candidates = await reader.reload([detail_id])
            else:
                candidates = [batch[detail_id]] if detail_id in batch else []
            if candidates and is_closed(candidates[0].document, today):
                stage = "source_recheck"
                current = await reader.reload([detail_id])
                if not current:
                    stage = "finish"
                    store.finish(job, [])
                    summary["done"] += 1
                    continue
                if not is_closed(current[0].document, today):
                    raise ValueError("source reopened")
                stage = "finish"
                store.skip_closed(job)
                summary["skipped_closed"] += 1
                summary["done"] += 1
                continue
            options = [await chunk_options(c, chunker) for c in candidates]
            stage = "cache_read"
            keys = list(dict.fromkeys(k for group in options for option in group for k in option))
            cached = store.cached_embeddings(keys)
            chunks = {k: v for group in options for k, v in select_chunks(group, cached).items()}
            cached = {k: v for k, v in cached.items() if k in chunks}
            # 첫 누락에서 한도에 걸려도 뒤쪽 청크의 적중 여부까지 기록한다.
            summary["cache_hits"] += len(cached)
            summary["cache_misses"] += len(chunks) - len(cached)
            records = []
            for key, (candidate, text) in chunks.items():
                if key in cached:
                    vector = cached[key]
                    summary["reused"] += 1
                else:
                    if cache_only:
                        raise AISearchLimitError()
                    stage = "embedding"
                    vector = await embedding.embed(text, document=True)
                    stage = "checkpoint"
                    store.checkpoint(key, vector)
                    cached[key] = vector
                    summary["embedded"] += 1
                records.append((key, candidate, vector))
            stage = "source_recheck"
            fresh = await reader.reload([job["detail_id"]])
            if [(c.detail_id, c.source_version) for c in candidates] != [
                (c.detail_id, c.source_version) for c in fresh
            ]:
                raise ValueError("source changed during embedding")
            stage = "finish"
            store.finish(job, records)
            summary["done"] += 1
        except AISearchLimitError:
            store.defer(job)
            summary["deferred"] += 1
            if not cache_only:
                # 한도 소진 후에는 원문이 그대로인 기존 공고와 삭제만 처리한다.
                cache_only = True
                jobs = store.indexed_pending(limit)
                batch = await _read_batch(reader, jobs)
        except Exception as exc:
            if isinstance(exc, AIProviderError) and exc.status_code in ACCOUNT_REFUSALS:
                # 공고가 아니라 계정의 문제라 다음 작업도 같은 이유로 실패한다. 계속하면 하루
                # 한도와 공고별 시도 횟수를 모두 쓰고, 정상 공고가 포기 상태가 된다.
                store.defer(job)
                summary["failed"] += 1
                summary["deferred"] += 1
                failures.record(
                    kind=f"{type(exc).__name__}:{exc.status_code}",
                    stage=stage,
                    item_id=str(job["detail_id"]),
                    message=scrub(str(exc)),
                    abandoned=False,
                )
                break
            # 작업 상태 표에는 예외 **종류만** 남긴다. 그 열은 100자이고 재시도가 성공하면
            # 덮여 지워지는 자리라, 긴 글을 둘 곳이 아니다.
            reason = type(exc).__name__
            if isinstance(exc, AIProviderError) and exc.status_code is not None:
                reason += f":{exc.status_code}"
            # 포기한 작업은 다시 집어 들지 않는다 — 여기서 세지 않으면 그 공고는 영구히
            # 미색인으로 남고 회차는 초록으로 끝난다.
            #
            # 이 값은 **같은 호출이 그 자리에서 돌려준다** — 포기는 시도 횟수가 소진될 때
            # 확정되고 그 판정이 실패 기록과 한 트랜잭션에 있다. 그래서 사유 원장에 포기
            # 여부를 나중에 덮어쓰는 경로가 필요하지 않다.
            abandoned = store.fail(job, reason, stage)
            if abandoned:
                summary["abandoned"] += 1
            summary["failed"] += 1
            # 메시지를 함께 남긴다. 종류만으로는 **어느 단계에서** 터졌는지는 알아도 왜
            # 터졌는지가 보이지 않아, 알림을 받은 사람이 기계에 접속해야 했다. 비밀값은
            # 나가는 길목에서 지운다 — 외부 키는 URL 쿼리에 실려 다니므로 HTTP 예외의
            # 문구에 그대로 들어 있다.
            failures.record(
                kind=reason,
                stage=stage,
                item_id=str(job["detail_id"]),
                message=scrub(str(exc)),
                abandoned=abandoned,
            )
    summary.update(failures.payload())
    return summary
