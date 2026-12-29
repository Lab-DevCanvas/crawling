"""PDF와 이미지 공고의 빈 본문과 미확인 참여 방식을 보충한다. 인식 실패는 기본 공고 저장을 막지 않는다."""

import logging
from collections.abc import Callable

from src.core.ports.poster_ocr import PosterOCR
from src.core.services.collection.activity_fields import activity_fields
from src.core.services.collection.collected_content import collected_content

PRIORITY_SOURCES = frozenset({"linkareer", "linkareer_activity", "allforyoung"})


class PosterEnricher:
    def __init__(
        self,
        download: Callable[[str], bytes | None],
        engine: PosterOCR | None,
        notice: Callable[[list[dict]], str | None] | None = None,
        *,
        priority_engine: PosterOCR | None = None,
    ):
        self.priority_engine = priority_engine
        self.notice = notice
        self.download = download
        self.engine = engine

    def enrich(self, source: str, items: list[dict]) -> None:
        if source == "lh_apply" and self.notice:
            _add_notices(self.notice, items)
            return
        priority = source in PRIORITY_SOURCES
        engine = (
            self.priority_engine if priority and self.priority_engine is not None else self.engine
        )
        if engine is None or source not in ("saramin", "jobkorea", *PRIORITY_SOURCES):
            return
        field = "description" if source == "allforyoung" else "detail_text"
        for item in items:
            urls = list(dict.fromkeys(item.get("body_image_urls") or []))
            if not 1 <= len(urls) <= (8 if source == "saramin" else 4):
                continue
            if item.get(field) and (
                not priority or (collected_content(source, item) or {}).get("activity_mode")
            ):
                continue
            body = self._read(source, engine, urls)
            if len(body) >= 60000:
                continue
            if priority and (item.get(field) or len(body) < 80):
                _add_activity_fields(item, body)
            elif len(body) >= 80:
                item[field] = body

    def _read(self, source: str, engine, urls: list[str]) -> str:
        """그림들에서 읽은 글. 읽지 못한 그림은 건너뛴다."""
        parts = []
        for url in urls:
            try:
                image = self.download(url)
                if image:
                    parts.append(engine.recognize(image).strip())
            except Exception as exc:
                logging.getLogger(__name__).warning(
                    "poster skipped %s %s", source, type(exc).__name__
                )
        return "\n".join(dict.fromkeys(parts)).strip()


def _add_activity_fields(item: dict, body: str) -> None:
    """그림의 글이 본문을 대신하기에 부족할 때, 활동 방식과 지역만 따로 적는다."""
    evidence = activity_fields({"description": body})
    mode = evidence.get("activity_mode")
    if not mode:
        return
    item["poster_activity_mode"] = mode
    if mode != "ONLINE" and evidence.get("activity_regions"):
        item["poster_activity_regions"] = evidence["activity_regions"]


def _add_notices(notice: Callable[[list[dict]], str | None], items: list[dict]) -> None:
    """본문이 빈 공고를 첨부 공고문의 앞부분으로 채운다."""
    for item in items:
        if item.get("detail_text"):
            continue
        try:
            if intro := notice(item.get("attachments") or []):
                item["detail_text"] = intro
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "notice skipped %s %s", item.get("pan_id"), type(exc).__name__
            )
