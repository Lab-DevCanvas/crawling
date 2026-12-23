"""
`/activities` 응답 변환기 — `ActivityService`가 돌려준 MongoDB 문서(dict)를 HTTP 응답 모델로 바꾼다.

역할/범위: 라우터(`src/api/routers/activities.py`)는 서비스 호출 결과를 여기 함수에 넘기기만 하고,
`_id` → `id` 문자열 변환, 누락 필드 보정, 목록/검색 응답 래퍼 조립은 전부 이 모듈이 맡는다. 응답
모델 정의 자체는 `src/api/schemas/activity.py`에 있고, 이 모듈은 문서 → 모델 매핑만 한다(비즈니스
규칙이나 DB 조회는 하지 않는다 — 순수 함수라 FastAPI 앱 없이 단위 테스트할 수 있다).
"""

from collections.abc import Iterable, Mapping
from typing import Any

from src.api.schemas.activity import (
    ActivityCard,
    ActivityListResponse,
    ActivityRead,
    ActivitySearchResponse,
    BrowseResponse,
    CardPage,
    CategoriesResponse,
    CategoryCount,
    CategoryGroup,
    HomeResponse,
)
from src.core.services.activity_period import current_period_status, today_kst
from src.core.services.collection.taxonomy import LABELS, RULES


def to_activity_read(doc: Mapping[str, Any]) -> ActivityRead:
    """MongoDB 문서 → `ActivityRead`. `_id`(ObjectId)는 문자열 `id`로 바꾸고 나머지 필드는 그대로 옮긴다.

    `opportunity_id`가 없는 문서(이 필드가 생기기 전에 저장돼 아직 재수집을 거치지 않은 문서)는
    `ActivityRepository.upsert_one()`이 저장할 때와 같은 규칙(`f"{source}:{source_native_id}"`)으로
    즉석 계산해 채운다. 재수집이 한 번 지나가면 DB에 실제 값이 저장돼 이 보정은 쓰이지 않는다.

    `period_status`는 읽는 날 기준으로 다시 판정한다(`src/core/services/activity_period.py`)."""
    fields = {k: v for k, v in doc.items() if k != "_id"}
    fields.setdefault("opportunity_id", f"{fields['source']}:{fields['source_native_id']}")
    if fields.get("period_status"):
        fields["period_status"] = current_period_status(
            fields["period_status"], fields.get("period_end"), today_kst()
        )
    return ActivityRead(id=str(doc["_id"]), **fields)


def to_activity_list_response(
    docs: Iterable[Mapping[str, Any]], total: int
) -> ActivityListResponse:
    """오프셋 페이지네이션 목록 응답(`GET /activities`, `GET /activities/review-queue`)을 만든다.
    `total`은 필터 조건에 맞는 전체 건수이고, `docs`는 현재 페이지 분량이다."""
    return ActivityListResponse(total=total, items=[to_activity_read(d) for d in docs])


def to_activity_search_response(
    docs: Iterable[Mapping[str, Any]], next_cursor: str | None
) -> ActivitySearchResponse:
    """커서 페이지네이션 검색 응답(`GET /activities/search`)을 만든다. `next_cursor`가 `None`이면
    마지막 페이지다."""
    return ActivitySearchResponse(
        items=[to_activity_read(d) for d in docs], next_cursor=next_cursor
    )


def to_categories_response(counts: dict[str, int]) -> CategoriesResponse:
    return CategoriesResponse(
        items=[
            CategoryGroup(
                code=main,
                label=label,
                count=counts.get(main, 0),
                sub_categories=[
                    CategoryCount(code=code, label=name, count=counts.get(code, 0))
                    for code, (name, _) in RULES.items()
                    if code.startswith(f"{main}_")
                ],
            )
            for main, label in LABELS.items()
        ]
    )


def _cards(data: dict) -> CardPage:
    items = []
    for row in data["items"]:
        fields = {k: v for k, v in row.items() if k != "_id"}
        fields["period_status"] = current_period_status(
            fields["period_status"], fields.get("period_end"), today_kst()
        )
        items.append(ActivityCard(id=str(row["_id"]), **fields))
    return CardPage(total=data["total"], items=items)


def to_home_response(data: dict) -> HomeResponse:
    return HomeResponse(latest=_cards(data["latest"]), today=_cards(data["today"]))


def to_browse_response(data: dict, page: int, page_size: int) -> BrowseResponse:
    cards = _cards(data)
    labels = {main.value: label for main, label in LABELS.items()}
    labels.update({code: rule[0] for code, rule in RULES.items()})
    return BrowseResponse(
        items=cards.items, total=cards.total, page=page, page_size=page_size, categories=labels
    )


def to_home_candidates(items: list[dict]) -> list[ActivityCard]:
    """제목 이외의 적합도 판정에도 쓰이는 본문과 조건을 보존한다."""
    return [
        card
        for card in _cards({"items": items, "total": len(items)}).items
        if card.period_status != "expired"
    ]
