"""기존 공고의 탐색 분류 분포를 확인하고 선택적으로 반영한다.

실행법: python scripts/backfill_categories.py [--limit 500] [--ai-limit 3] [--apply]
로직 위치: src/core/services/collection/taxonomy.py, src/infra/repositories/activity_repository.py.
"""

import argparse
import json
import sys
from asyncio import Runner
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.console import force_utf8_output  # noqa: E402
from scripts.env_file import load_env_file  # noqa: E402
from scripts.variant_cli import index_settings_or_exit  # noqa: E402
from src.core.services.refinement.category_fallback import CategoryFallback  # noqa: E402
from src.core.services.refinement.structured_extractor import StructuredExtractor  # noqa: E402
from src.infra.ai_google import GoogleAI  # noqa: E402
from src.infra.db import get_batch_db  # noqa: E402
from src.infra.google_category_extractor import GoogleSchemaGuidedText  # noqa: E402
from src.infra.repositories.activity_repository import ActivityRepository  # noqa: E402
from src.shared.config import get_settings  # noqa: E402


def make_fallback(runner: Runner, limit: int) -> CategoryFallback:
    settings = get_settings()
    if not settings.google_ai_studio_api_key:
        raise SystemExit("GOOGLE_AI_STUDIO_API_KEY가 필요합니다.")
    index = index_settings_or_exit(settings.search_variant)
    provider = GoogleAI(
        settings.google_ai_studio_api_key,
        settings.ai_query_model,
        settings.ai_generation_model,
        index.model,
        index.dimension,
        settings.ai_provider_timeout_seconds,
        base_url=settings.google_generative_base_url,
    )
    return CategoryFallback(StructuredExtractor(GoogleSchemaGuidedText(provider, runner)), limit)


def main(argv: list[str] | None = None) -> int:
    force_utf8_output()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="변경된 분류를 저장한다")
    parser.add_argument("--limit", type=int, default=0, help="앞에서부터 확인할 건수(0은 전체)")
    parser.add_argument(
        "--ai-limit",
        type=int,
        default=0,
        help="미분류 AI 호출 상한. 미리보기에서도 비용이 발생할 수 있다",
    )
    args = parser.parse_args(argv)
    if args.ai_limit < 0:
        parser.error("ai-limit은 0 이상이어야 합니다")
    if args.limit < 0:
        parser.error("limit은 0 이상이어야 합니다")
    load_env_file()
    with Runner() as runner:
        fallback = make_fallback(runner, args.ai_limit) if args.ai_limit else None
        stats = ActivityRepository(get_batch_db()).backfill_categories(
            apply=args.apply, limit=args.limit, fallback=fallback
        )
    print(json.dumps({"apply": args.apply, **stats}, sort_keys=True))
    return int(bool(stats.get("conflict") or stats.get("ai_errors")))


if __name__ == "__main__":
    raise SystemExit(main())
