"""
ActivityService — 라우터와 리포지토리 사이의 비즈니스 로직 계층.

역할/범위: "무엇을, 왜" 하는지(예: 페이지네이션 상한 강제, 존재하지 않는 ID 처리)는 여기서 결정한다.
"어떻게 DB에서 가져오는지"는 모른다(ActivityRepository에 위임). 공개 검색·목록·달력과 분류 집계에 공유 캐시를 적용한다.
"""

import json
from hashlib import sha256

from src.core.ports.activity_cache import ActivityCachePort
from src.core.ports.activity_repository import ActivityRepositoryPort
from src.core.services.activity_period import today_kst
from src.core.services.refinement.quality_gate import HIDDEN, PUBLISHED, REVIEW_REQUIRED
from src.shared.errors.activity import (
    ActivityNotFoundError,
    ActivityNotMergedError,
    InvalidCursorError,
    InvalidPublishStatusError,
)

HOME_CATEGORIES = ("contest", "government-policy", "activity", "job")
MAX_PAGE_SIZE = 100

# 관리자가 publish_status에 수동으로 지정할 수 있는 값 전체(품질 게이트가 자동으로 매기는
# PUBLISHED/REVIEW_REQUIRED뿐 아니라, 게이트가 절대 자동으로 매기지 않는 HIDDEN도 포함 —
# HIDDEN은 이 경로로만 지정 가능하다, src/core/services/refinement/quality_gate.py 모듈 docstring 참고).
ALLOWED_PUBLISH_STATUSES = {PUBLISHED, REVIEW_REQUIRED, HIDDEN}


class ActivityService:
    def __init__(self, repository: ActivityRepositoryPort, cache: ActivityCachePort | None):
        self._cache = cache
        self._repository = repository

    def _candidate_bundle(self) -> dict:
        """달력과 회원 추천이 같은 공개 공고 버전을 읽는다."""

        def load() -> dict:
            items = [
                row
                for kind in HOME_CATEGORIES
                for row in self._repository.find_many(category=kind, limit=25)[0]
            ]
            return {"items": items, "presets": [], "scores": {}}

        return self._cache.read("candidates:1", 86400, load) if self._cache else load()

    def calendar(self) -> list[dict]:
        """기존 달력의 분야별 25건 표본을 한 번에 반환한다."""
        return self._candidate_bundle()["items"]

    def member_candidates(self, account_id: str, revision: str, interests: list[str]) -> dict:
        """캐시는 공고와 선택한 점수만 보관한다. 계정·프로필 원문은 넣지 않는다."""

        bundle = self._candidate_bundle()
        selected = [name for name in interests if name in bundle["presets"]]

        def match() -> dict:
            return {
                key: {name: values[name] for name in selected if name in values}
                for key, values in bundle["scores"].items()
            }

        scores = {}
        if selected:
            identity = json.dumps([account_id, revision, selected, bundle["generation"]])
            key = "personal:" + sha256(identity.encode()).hexdigest()
            scores = self._cache.read(key, 1800, match) if self._cache else match()
        return {"items": bundle["items"], "similarities": scores, "prepared": selected}

    def home(self) -> dict:
        """한 버전의 최근 공고와 한국 시간 기준 오늘 처음 수집된 공고."""
        day = today_kst()

        def load() -> dict:
            return {
                name: self._repository.card_page(
                    day=day,
                    main=None,
                    subs=[],
                    include_expired=True,
                    today_only=name == "today",
                    skip=0,
                    limit=size,
                )
                for name, size in (("latest", 100), ("today", 20))
            }

        return self._cache.read(f"home:{day}", 86400, load) if self._cache else load()

    def browse(
        self,
        *,
        main: str | None = None,
        subs: list[str] | None = None,
        page: int = 1,
        page_size: int = 20,
        include_expired: bool = False,
        today_only: bool = False,
        keyword: str | None = None,
    ) -> dict:
        day = today_kst()
        codes = sorted(set(subs or []))
        term = (keyword or "").strip() or None

        def load() -> dict:
            return self._repository.card_page(
                day=day,
                main=main,
                subs=codes,
                keyword=term,
                include_expired=include_expired,
                today_only=today_only,
                skip=(page - 1) * page_size,
                limit=page_size,
            )

        if not self._cache:
            return load()
        filters = [str(day), main, codes, page, page_size, include_expired, today_only, term]
        key = sha256(json.dumps(filters).encode()).hexdigest()
        return self._cache.read(
            f"browse:{key}", 900 if term else 86400 if page == 1 else 3600, load
        )

    def category_counts(self) -> dict[str, int]:
        if self._cache is None:
            return self._repository.category_counts()
        return self._cache.read("categories", 86400, self._repository.category_counts)

    def list_activities(
        self,
        *,
        source: str | None,
        category: str | None,
        main_category: str | None = None,
        sub_categories: list[str] | None = None,
        period_status: str | None,
        region: str | None = None,
        keyword: str | None = None,
        include_merged: bool = False,
        include_unpublished: bool = False,
        page: int,
        page_size: int,
    ) -> tuple[list[dict], int]:
        """`region`/`keyword`는 `ActivityRepository`의 필터·검색 파라미터를
        그대로 전달한다 — 실제 이 파라미터를 받는 공개 검색 API(`GET /activities/search` 등)는
        `GET /activities/search` 라우터로 노출한다. 이 메서드는 그 API가 호출할 서비스
        메서드까지만 준비해둔다."""
        page_size = min(page_size, MAX_PAGE_SIZE)
        skip = max(page - 1, 0) * page_size

        def load() -> dict:
            items, total = self._repository.find_many(
                source=source,
                category=category,
                main_category=main_category,
                sub_categories=sub_categories,
                period_status=period_status,
                region=region,
                keyword=keyword,
                include_merged=include_merged,
                include_unpublished=include_unpublished,
                skip=skip,
                limit=page_size,
            )
            return {"items": items, "total": total}

        if self._cache is None or include_unpublished or include_merged or keyword or region:
            result = load()
        else:
            filters = [
                source,
                category,
                main_category,
                sorted(set(sub_categories or [])),
                period_status,
                today_kst().isoformat() if period_status else None,
                skip,
                page_size,
            ]
            digest = sha256(json.dumps(filters).encode()).hexdigest()
            ttl = 3600 if skip or period_status else 21600 if sub_categories else 86400
            result = self._cache.read(f"list:{digest}", ttl, load)
        return result["items"], result["total"]

    def search_activities(
        self,
        *,
        query: str | None = None,
        category: str | None = None,
        main_category: str | None = None,
        sub_categories: list[str] | None = None,
        region: str | None = None,
        deadline_before: str | None = None,
        deadline_after: str | None = None,
        eligibility_field: str | None = None,
        include_unpublished: bool = False,
        cursor: str | None = None,
        limit: int = 20,
    ) -> tuple[list[dict], str | None]:
        """웹 화면/AI Agent가 공유하는 공개 검색. `list_activities()`(오프셋)와
        달리 커서 기반이라 순회 도중 삽입/삭제가 있어도 중복·누락이 없다(설계 근거는
        `ActivityRepository.find_many_cursor()` docstring 참고). REVIEW_REQUIRED/HIDDEN/삭제된
        공고는 품질 게이트가 쓰는 `include_unpublished` 패턴을 그대로 재사용해 기본적으로 제외한다
        (처리 규칙 3 "검토중·삭제·비공개 공고는 일반 응답에서 제외한다") — 새 플래그를 만들지 않는다."""
        limit = min(limit, MAX_PAGE_SIZE)

        def load() -> dict:
            items, next_cursor = self._repository.find_many_cursor(
                category=category,
                main_category=main_category,
                sub_categories=sub_categories,
                region=region,
                keyword=query,
                eligibility_field=eligibility_field,
                deadline_before=deadline_before,
                deadline_after=deadline_after,
                include_unpublished=include_unpublished,
                cursor=cursor,
                limit=limit,
            )
            return {"items": items, "next_cursor": next_cursor}

        try:
            if self._cache is None or include_unpublished:
                result = load()
            else:
                filters = [
                    query,
                    category,
                    main_category,
                    sorted(set(sub_categories or [])),
                    region,
                    deadline_before,
                    deadline_after,
                    eligibility_field,
                    cursor,
                    limit,
                    str(today_kst()),
                ]
                digest = sha256(json.dumps(filters).encode()).hexdigest()
                result = self._cache.read(
                    f"search:{digest}", 900 if query or cursor else 86400, load
                )
            return result["items"], result["next_cursor"]
        except ValueError as e:
            raise InvalidCursorError(cursor or "") from e

    def get_activity(self, activity_id: str) -> dict:
        doc = self._repository.find_by_id(activity_id)
        if doc is None or doc.get("source_unavailable"):
            raise ActivityNotFoundError(activity_id)
        return doc

    def create_or_update_activity(self, activity: dict) -> dict:
        """단건 upsert 후 최신 문서를 반환한다(수동 등록/수정용 CRUD 엔드포인트에서 사용)."""
        activity_id = self._repository.upsert_one(activity, manual=True)
        doc = self._repository.find_by_id(activity_id)
        assert doc is not None  # 방금 upsert한 문서라 반드시 존재함
        return doc

    def delete_activity(self, activity_id: str) -> None:
        deleted = self._repository.delete_by_id(activity_id)
        if not deleted:
            raise ActivityNotFoundError(activity_id)

    def unmerge_activity(self, activity_id: str) -> dict:
        """`activity_id`(Mongo `_id`)로 지정한, 다른 문서에 흡수된 복제본을
        원복한다. 원복된 문서 자신을 반환한다(원복 후에는 `merged_into`가 `None`이라
        `GET /activities`에도 다시 나타난다)."""
        doc = self._repository.find_by_id(activity_id)
        if doc is None:
            raise ActivityNotFoundError(activity_id)
        unmerged = self._repository.unmerge_document(doc["opportunity_id"])
        if not unmerged:
            raise ActivityNotMergedError(activity_id)
        refreshed = self._repository.find_by_id(activity_id)
        assert refreshed is not None  # 방금 조회에 성공한 문서라 반드시 존재함
        return refreshed

    def list_review_queue(self, *, page: int, page_size: int) -> tuple[list[dict], int]:
        """publish_status가 REVIEW_REQUIRED인 문서만 모아 관리자 품질 검토 화면에
        보여준다. `list_activities()`와 페이지네이션 규칙(MAX_PAGE_SIZE 상한)을 그대로 공유하되,
        `ActivityRepository.find_many()`의 `publish_status` 필터를 직접 지정해 REVIEW_REQUIRED
        하나만 정확히 조회한다(include_unpublished=True로 "PUBLISHED 이외 전부"를 받아온 뒤
        서비스 계층에서 다시 걸러내는 우회는 하지 않는다)."""
        page_size = min(page_size, MAX_PAGE_SIZE)
        skip = max(page - 1, 0) * page_size
        return self._repository.find_many(
            publish_status=REVIEW_REQUIRED, skip=skip, limit=page_size
        )

    def set_publish_status(self, activity_id: str, publish_status: str) -> dict:
        """관리자가 `activity_id`(Mongo `_id`) 문서의 publish_status를 수동으로
        지정한다. `publish_status`가 `ALLOWED_PUBLISH_STATUSES` 밖이면 대상 존재 여부를 확인하기
        전에 `InvalidPublishStatusError`를 던진다(입력 형식 자체가 잘못됐으므로 404보다 우선 —
        중앙 핸들러가 이를 400으로 변환한다)."""
        if publish_status not in ALLOWED_PUBLISH_STATUSES:
            raise InvalidPublishStatusError(publish_status)
        updated = self._repository.set_publish_status(activity_id, publish_status=publish_status)
        if not updated:
            raise ActivityNotFoundError(activity_id)
        doc = self._repository.find_by_id(activity_id)
        assert doc is not None  # 방금 갱신에 성공한 문서라 반드시 존재함
        return doc
