"""기존 검색 세대의 벡터 조회 인덱스를 생성하거나 배포 준비를 검증한다.

실행: python scripts/build_vector_index.py [--prepare-only]
로직 위치: src/infra/repositories/search_index_repository.py.
설정된 세대에만 적용하며 임베딩 호출이나 원장 변경은 하지 않는다.
--prepare-only는 스키마·세대를 확인하고 기존 인덱스를 공유 버퍼에 읽는다.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.console import force_utf8_output  # noqa: E402
from scripts.env_file import load_env_file  # noqa: E402
from scripts.variant_cli import index_settings_or_exit  # noqa: E402
from src.infra.repositories.search_index_repository import SearchIndexRepository  # noqa: E402
from src.shared.config import get_settings  # noqa: E402
from src.shared.config.variants import active_variant  # noqa: E402


def main(argv: list[str] | None = None) -> None:
    force_utf8_output()
    parser = argparse.ArgumentParser(description="검색 세대 스키마·조회 인덱스 준비")
    parser.add_argument(
        "--prepare-only", action="store_true", help="스키마 적용·세대 검증·기존 인덱스 캐시 준비"
    )
    args = parser.parse_args(argv)
    load_env_file()
    settings = get_settings()
    if args.prepare_only and (
        not settings.ai_search_enabled
        or not settings.ai_vector_enabled
        or not active_variant(settings.search_variant).uses("vector_retriever")
    ):
        print("벡터 검색 비활성: 검색 DB 준비 생략")
        return
    index = index_settings_or_exit(settings.search_variant)
    repository = SearchIndexRepository(
        settings.ai_postgres_dsn,
        settings.search_index_generation,
        index.model,
        index.dimension,
        # 선언이 말하는 전략을 **넘긴다.** 넘기지 않으면 다른 전략으로 만든 세대를
        # 가리키게 되어, 세대 대조가 어긋난다.
        index.chunker,
    )
    if args.prepare_only:
        try:
            repository.initialize()
            repository.verify_ready()
            blocks = repository.warm_vector_index()
        except Exception as exc:  # noqa: BLE001 - 접속 정보 대신 유형만 출력한다
            raise SystemExit(f"검색 DB 준비 실패: {type(exc).__name__}") from None
        print(f"검색 DB 스키마·세대 검증 완료: 인덱스 {blocks}블록 준비")
        return
    print(f"벡터 조회 인덱스 준비 완료: {repository.build_vector_index()}")


if __name__ == "__main__":
    main()
