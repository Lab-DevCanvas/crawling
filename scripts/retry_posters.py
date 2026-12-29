"""수집 후 미완료 포스터 본문을 로컬 OCR로 보충한다.

실행법: python -m scripts.retry_posters
이미지 선택은 PosterEnricher, 재시도 기록과 원본·공통 문서 갱신은 저장소가 담당한다.
"""

import logging
from collections import Counter
from datetime import UTC, datetime, timedelta
from functools import partial
from time import monotonic

from scripts.console import force_utf8_output
from scripts.env_file import load_env_file
from src.core.services.collection.collected_content import collected_content
from src.core.services.collection.poster import PosterEnricher
from src.infra.db import get_batch_db
from src.infra.local_ocr import TesseractOCR
from src.infra.repositories.activity_repository import ActivityRepository
from src.infra.repositories.poster_repository import BudgetedOCR, PosterRetries, VerifiedPosters
from src.infra.repositories.raw_repository import RawRepository
from src.infra.repositories.source_config_repository import SourceConfigRepository
from src.infra.vision_ocr import poster_candidate
from src.shared.config import get_settings

SOURCES = ("saramin", "jobkorea", "linkareer", "linkareer_activity", "allforyoung")


def retry(db, posters: PosterEnricher) -> Counter[str]:
    """재수집되지 않은 공고도 확인한다. 작업별 실패는 다음 회차로 넘긴다."""
    activities = ActivityRepository(db)
    retries = PosterRetries(db)
    configs = SourceConfigRepository(db)
    since = datetime.now(UTC) - timedelta(days=45)
    deadline = monotonic() + 600
    counts: Counter[str] = Counter()
    for source in SOURCES:
        if not configs.is_enabled(source):
            continue
        raw = RawRepository(db, source, ensure_indexes=False)
        field = "description" if source == "allforyoung" else "detail_text"
        ids = activities.missing_poster_content(source, since)
        for start in range(0, len(ids), 50):
            if monotonic() > deadline or counts.total() >= 20:
                return counts
            items = raw.find_by_native_ids(ids[start : start + 50])
            for native_id, item in items.items():
                urls = item.get("body_image_urls") or []
                if not urls or len(set(urls)) > (8 if source == "saramin" else 4):
                    continue
                if monotonic() > deadline or counts.total() >= 20:
                    return counts
                key = retries.claim(source, native_id, urls)
                if not key:
                    continue
                status = "unreadable"
                try:
                    if not item.get(field):
                        posters.enrich(source, [item])
                        if item.get(field):
                            item = raw.fill_missing_details(
                                native_id, {field: item[field]}, expected_images=urls
                            )
                    if item.get(field):
                        status = activities.fill_collected_content(
                            source, native_id, collected_content(source, item), {}, dry_run=False
                        )
                except Exception as exc:
                    status = type(exc).__name__
                retries.finish(key, status)
                counts[status] += 1
                if status not in ("filled", "unchanged"):
                    logging.warning(
                        "poster_retry source=%s id=%s status=%s", source, native_id, status
                    )
    return counts


def main() -> None:
    force_utf8_output()
    load_env_file()
    if get_settings().poster_ocr_monthly_limit <= 0:
        print("poster_retry disabled")
        return
    db = get_batch_db()
    local = TesseractOCR()
    posters = PosterEnricher(
        partial(poster_candidate, verified=VerifiedPosters(db)),
        BudgetedOCR(db, local, 0, fallback=local),
    )
    print("poster_retry", dict(retry(db, posters)))


if __name__ == "__main__":
    main()
