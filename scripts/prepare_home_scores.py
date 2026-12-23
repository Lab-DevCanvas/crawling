"""홈 후보에 대한 기본 관심 분야별 유사도를 읽기 전용으로 준비한다.

실행법: python -m scripts.prepare_home_scores
로직 위치: src/infra/repositories/search_index_repository.py
"""

import asyncio
import base64
import json
import zlib
from pathlib import Path

from scripts.console import force_utf8_output
from scripts.variant_cli import index_settings_or_exit
from src.api.services.activity_service import HOME_CATEGORIES
from src.infra.db import get_batch_db
from src.infra.repositories.activity_repository import ActivityRepository
from src.infra.repositories.search_index_repository import SearchIndexRepository
from src.shared.config import get_settings


async def prepare() -> str:
    s = get_settings()
    index = index_settings_or_exit(s.search_variant)
    artifact = json.loads(
        (Path(__file__).resolve().parents[1] / "pipelines/interest_embeddings.json").read_text(
            encoding="utf-8"
        )
    )
    if (artifact["model"], artifact["dimension"]) != (index.model, index.dimension):
        raise ValueError("interest embedding model mismatch")
    store = SearchIndexRepository(
        s.ai_postgres_dsn, s.search_index_generation, index.model, index.dimension, index.chunker
    )
    repository = ActivityRepository(get_batch_db())
    ids = [
        str(row["_id"])
        for category in HOME_CATEGORIES
        for row in repository.find_many(category=category, limit=25)[0]
    ]
    vectors = artifact["vectors"]
    scores = await store.similarities(vectors, ids) if ids else {}
    matrix = {"presets": list(vectors), "scores": scores, "ids": ids}
    return base64.urlsafe_b64encode(
        zlib.compress(json.dumps(matrix, ensure_ascii=False).encode())
    ).decode()


if __name__ == "__main__":
    force_utf8_output()
    print("HOME_MATRIX=" + asyncio.run(prepare()))
