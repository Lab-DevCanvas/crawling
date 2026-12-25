"""기존 공고 저장소 Port를 AI 후보와 근거로 변환하는 어댑터. Mongo 쿼리를 복제하지 않는다."""

import asyncio
import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from zoneinfo import ZoneInfo

from src.core.ports.activity_repository import ActivityRepositoryPort
from src.core.ports.raw_document_reader import RawDocumentReaderPort
from src.core.services.activity_period import today_kst
from src.core.services.refinement.text_extraction import extract_raw_text
from src.core.services.search_enrichment import enrich_search_document
from src.core.services.search_policy import POLICY_CATEGORIES, document_version, fuse
from src.core.types.ai_search import Evidence, SearchCandidate, SearchIntent
from src.infra.search_catalog import OpenPostingCatalog
from src.shared.errors.ai_search import AISearchUnavailableError


class ActivityRetriever:
    def __init__(
        self,
        repository: ActivityRepositoryPort,
        raw: RawDocumentReaderPort,
        keyword_match: str = "text",
    ):
        self.repository = repository
        self.raw = raw
        #: 낱말을 어떻게 맞추는가 — 선언이 고른다(`keyword_retriever` 단계의 구현 이름).
        #: 기본은 색인을 타는 전문 검색이고, `"substring"`은 조사가 붙은 한국어를 더 잡는 대신
        #: 관련도 순위가 없고 색인을 타지 못한다. 그 차이는 순위 합성에 들어가는 신호를 바꾼다.
        self.keyword_match = keyword_match

    def _candidate(self, document: dict, raw: dict | None) -> SearchCandidate:
        detail_id = str(document["_id"])
        # JSON roundtrip makes storage-specific IDs and dates portable without leaking them to core.
        doc = json.loads(json.dumps(document, default=str))
        source_text = extract_raw_text(doc["source"], raw.get("data", raw)) if raw else ""
        raw_version = str((raw or {}).get("content_hash", ""))
        version = document_version(doc) + ":" + raw_version
        doc = enrich_search_document(doc, raw.get("data", raw) if raw else {})
        now = datetime.now(ZoneInfo("Asia/Seoul")).isoformat()
        fields = {
            k: doc.get(k)
            for k in (
                "title",
                "organization",
                "summary",
                "benefits",
                "period_start",
                "period_end",
                "period_status",
                "application",
                "regions",
                "eligibility_description",
                "search_age_bounds",
            )
        }
        evidence = [
            Evidence(
                f"{detail_id}:fields",
                detail_id,
                doc.get("detail_url"),
                json.dumps(fields, ensure_ascii=False),
                version,
                now,
            )
        ]
        if source_text:
            # Bound online context. Full source chunking belongs to the indexing batch.
            evidence.append(
                Evidence(
                    f"{detail_id}:source",
                    detail_id,
                    doc.get("detail_url"),
                    source_text[:6000],
                    version,
                    now,
                    "source_text",
                )
            )
        return SearchCandidate(detail_id, doc, version, evidence)

    def _candidates(self, documents: list[dict]) -> list[SearchCandidate]:
        """수집처별로 원문을 묶어 읽고 검색 순서대로 근거를 조립한다."""
        groups: dict[str, set[str]] = {}
        for doc in documents:
            groups.setdefault(doc["source"], set()).add(doc["source_native_id"])
        with ThreadPoolExecutor(max_workers=8) as pool:
            jobs = {
                source: pool.submit(self.raw.find_raw_documents, source, list(ids))
                for source, ids in groups.items()
            }
            raw = {source: job.result() for source, job in jobs.items()}
        return [
            self._candidate(doc, raw[doc["source"]].get(doc["source_native_id"]))
            for doc in documents
        ]

    async def retrieve(self, intent: SearchIntent, limit: int) -> list[SearchCandidate]:
        def read():
            rankings = []
            keywords: list[str | None] = list(intent.keywords) or [None]
            if intent.filters.category == "scholarship":
                # 원장의 기존 정책·활동 분류에 들어 있는 장학 공고도 검증할 기회를 준다.
                keywords = list(dict.fromkeys(["장학", *intent.keywords]))
            # 원장의 분류 값 하나로 좁힐 수 없는 유형이다. 부르는 쪽이 `matches`로 거른다.
            spans_categories = (
                intent.filters.category in {"internship", "scholarship"} | POLICY_CATEGORIES
            )
            for keyword in keywords:
                docs, _ = self.repository.find_many(
                    keyword=keyword,
                    keyword_match=self.keyword_match,
                    category=None if spans_categories else intent.filters.category,
                    limit=limit,
                )
                rankings.append([SearchCandidate(str(d["_id"]), d, "") for d in docs])
            return self._candidates([c.document for c in fuse(rankings, limit)])

        try:
            return await asyncio.to_thread(read)
        except Exception:
            raise AISearchUnavailableError("공고 검색 저장소를 조회할 수 없습니다.") from None

    async def within(self, intent: SearchIntent) -> list[str] | None:
        return None

    async def scan(self, page_size: int = 100) -> list[SearchCandidate]:
        """공개·미병합 원장을 불변 ID 커서로 전수 조회한다. MongoDB에는 쓰지 않는다."""
        if not 1 <= page_size <= 1000:
            raise ValueError("page_size must be 1..1000")

        candidates: list[SearchCandidate] = []
        cursor = None
        while True:
            docs, cursor = await asyncio.to_thread(
                self.repository.find_many_cursor, cursor=cursor, limit=page_size
            )
            candidates.extend(await asyncio.to_thread(self._candidates, docs))
            if cursor is None:
                return candidates

    async def reload(self, ids: list[str]) -> list[SearchCandidate]:
        def read():
            docs = self.repository.find_by_ids(ids)
            return self._candidates(
                [
                    d
                    for d in docs
                    if d is not None
                    and d.get("publish_status", "PUBLISHED") == "PUBLISHED"
                    and not d.get("merged_into")
                    and not d.get("source_unavailable")
                ]
            )

        try:
            return await asyncio.to_thread(read)
        except Exception:
            raise AISearchUnavailableError("공고 최신 상태를 확인할 수 없습니다.") from None


class CatalogRetriever:
    """목차에서 고르고 원장에서 확인하는 검색기.

    조건을 먼저 적용하므로 지난 공고가 후보 자리를 차지하지 않는다. 돌려주는 후보에는 근거가
    없다 — 부르는 쪽이 `reload`로 원장을 다시 읽어 채운다. 지난 공고까지 찾는 질문은 목차에 없는
    것을 묻는 것이라 `ledger`가 그대로 맡는다.
    """

    def __init__(self, ledger: ActivityRetriever, catalog: OpenPostingCatalog):
        self.ledger = ledger
        self.catalog = catalog

    async def within(self, intent: SearchIntent) -> list[str] | None:
        if intent.filters.include_expired:
            return None
        return await self._read(lambda: self.catalog.allowed(intent, today_kst()))

    async def retrieve(self, intent: SearchIntent, limit: int) -> list[SearchCandidate]:
        if intent.filters.include_expired:
            return await self.ledger.retrieve(intent, limit)
        keywords = list(intent.keywords)
        if intent.filters.category == "scholarship":
            keywords.append("장학")
        rows = await self._read(
            lambda: self.catalog.rank(" ".join(keywords), intent, today_kst(), limit)
        )
        return [SearchCandidate(key, document, "") for key, document in rows]

    async def reload(self, ids: list[str]) -> list[SearchCandidate]:
        return await self.ledger.reload(ids)

    @staticmethod
    async def _read[T](read: Callable[[], T]) -> T:
        try:
            return await asyncio.to_thread(read)
        except Exception:
            raise AISearchUnavailableError("공고 검색 저장소를 조회할 수 없습니다.") from None
