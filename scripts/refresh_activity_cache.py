"""공개 분류와 첫 페이지를 새 버전에 준비한다.

실행법: python -m scripts.refresh_activity_cache
로직 위치: src/api/services/activity_service.py, src/infra/activity_cache.py
"""

from scripts.console import force_utf8_output
from scripts.env_file import load_env_file
from src.api.presenters.activity_presenter import (
    to_activity_list_response,
    to_browse_response,
    to_categories_response,
    to_home_response,
)
from src.api.services.activity_service import ActivityService
from src.core.services.collection.taxonomy import MainCategory
from src.infra.activity_cache import ActivityCache, StagingCache, redis_client
from src.infra.db import get_batch_db
from src.infra.repositories.activity_repository import ActivityRepository
from src.shared.config import get_settings


def refresh() -> None:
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
        # 홈 최신 목록, 카테고리 목록과 전체 건수, 분야별 추천 후보를 미리 준비한다.
        for group, category, size in [
            (None, None, 100),
            (None, None, 20),
            (None, None, 1),
            *((main, None, 20) for main in MainCategory),
            *((None, kind, 25) for kind in ("contest", "government-policy", "activity", "job")),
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

    ActivityCache(db, redis_client(url)).refresh(populate)


def main() -> None:
    force_utf8_output()
    load_env_file()
    refresh()


if __name__ == "__main__":
    main()
