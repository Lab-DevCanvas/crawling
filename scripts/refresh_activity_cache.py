"""공개 분류와 첫 페이지를 새 버전에 준비한다.

실행법: python -m scripts.refresh_activity_cache
로직 위치: src/api/services/activity_service.py, src/infra/activity_cache.py
"""

import argparse
import base64
import json
import zlib
from uuid import uuid4

from scripts.console import force_utf8_output
from scripts.env_file import load_env_file
from src.api.presenters.activity_presenter import (
    to_activity_list_response,
    to_activity_search_response,
    to_browse_response,
    to_categories_response,
    to_home_response,
)
from src.api.services.activity_service import HOME_CATEGORIES, ActivityService
from src.core.services.collection.taxonomy import MainCategory
from src.infra.activity_cache import ActivityCache, StagingCache, redis_client
from src.infra.db import get_batch_db
from src.infra.repositories.activity_repository import ActivityRepository
from src.shared.config import get_settings


def refresh(matrix: str = "") -> None:
    url = get_settings().activity_redis_url
    if not url:
        raise RuntimeError("ACTIVITY_REDIS_URL 설정 필요")
    db = get_batch_db()
    repository = ActivityRepository(db)

    def populate(stage: StagingCache) -> None:
        service = ActivityService(repository, stage)
        to_categories_response(service.category_counts())
        to_home_response(service.home())
        for main in [None, *MainCategory]:
            to_browse_response(service.browse(main=main), 1, 20)
            to_activity_search_response(*service.search_activities(main_category=main))
        # 홈 최신 목록, 카테고리 목록과 전체 건수, 분야별 추천 후보를 미리 준비한다.
        candidates = []
        for group, category, size in [
            (None, None, 100),
            (None, None, 20),
            (None, None, 1),
            *((main, None, size) for main in MainCategory for size in (20, 100)),
            *((None, kind, 25) for kind in HOME_CATEGORIES),
        ]:
            items, total = service.list_activities(
                source=None,
                category=category,
                main_category=group,
                period_status=None,
                page=1,
                page_size=size,
            )
            to_activity_list_response(items, total)
            if category:
                candidates.extend(items)
        to_activity_list_response(candidates, len(candidates))
        data = json.loads(zlib.decompress(base64.urlsafe_b64decode(matrix))) if matrix else {}
        ids = {str(row["_id"]) for row in candidates}
        if ids != set(data.get("ids", [])):
            data = {}
        stage.read(
            "candidates:1",
            86400,
            lambda: {
                "generation": uuid4().hex,
                "items": candidates,
                "presets": data.get("presets", []),
                "scores": {k: v for k, v in data.get("scores", {}).items() if k in ids},
            },
        )

    ActivityCache(db, redis_client(url)).refresh(populate)


def main() -> None:
    force_utf8_output()
    load_env_file()
    parser = argparse.ArgumentParser()
    parser.add_argument("--matrix", default="")
    refresh(parser.parse_args().matrix)


if __name__ == "__main__":
    main()
