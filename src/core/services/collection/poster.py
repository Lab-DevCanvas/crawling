"""이미지 공고의 빈 본문만 보충한다. 인식 실패는 기본 공고 저장을 막지 않는다."""

import logging
from collections.abc import Callable

from src.core.ports.poster_ocr import PosterOCR


class PosterEnricher:
    def __init__(self, download: Callable[[str], bytes], engine: PosterOCR):
        self.download = download
        self.engine = engine

    def enrich(self, source: str, items: list[dict]) -> None:
        if source not in ("saramin", "jobkorea"):
            return
        for item in items:
            urls = item.get("body_image_urls") or []
            if item.get("detail_text") or not 1 <= len(urls) <= 4:
                continue
            try:
                parts = [
                    self.engine.recognize(self.download(url)).strip() for url in dict.fromkeys(urls)
                ]
                body = "\n".join(dict.fromkeys(parts)).strip()
                if 80 <= len(body) < 60000:
                    item["detail_text"] = body
            except Exception as e:
                logging.getLogger(__name__).warning(
                    "poster OCR skipped %s %s %s",
                    source,
                    item.get("source_job_id"),
                    type(e).__name__,
                )
