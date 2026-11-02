"""
재색인 명령 — `common_activities`의 검색용 MongoDB 네이티브 인덱스를 (재)생성한다.

역할/범위: 이 저장소는 별도 검색 엔진/인덱서 워커를 두지 않는다 — 검색 "인덱스"가 곧 MongoDB
자체의 `$text` 인덱스 + 필터 필드 인덱스이므로(`src/infra/db.py`의 `_ensure_search_indexes()`),
쓰기 경로(`ActivityRepository.upsert_one()` 등)가 MongoDB에 값을 쓰는 순간 인덱스도 즉시 함께
갱신된다. 이 스크립트가 필요한 경우는 딱 두 가지뿐이다:

1. 최초 배포 시 인덱스를 한 번 만들어둬야 할 때(앱을 아직 띄우지 않았거나, `ensure_indexes()`가
   자동으로 도는 `main.py`/`run_collectors.py`를 아직 한 번도 실행하지 않은 신규 환경).
2. 운영 중 실수로 인덱스가 삭제됐거나(`db.common_activities.dropIndexes()` 등), 인덱스 정의
   자체가 바뀌어(예: 텍스트 인덱스 weights 조정) 기존 인덱스를 지우고 새로 만들어야 할 때.

`ensure_indexes()`는 이미 `main.py`(FastAPI `lifespan`)와 `scripts/run_collectors.py`(cron)가
매번 호출하므로 평상시에는 이 스크립트를 따로 실행할 필요가 없다 — 그래도 "재색인 명령"을 명시적
CLI로 두는 이유는 앱을 띄우거나 크롤러를 돌리지 않고도 인덱스 상태만 즉시 확인/재생성하고 싶을 때
(예: 배포 직후 헬스체크, 인덱스 드롭 사고 복구) 그 목적 하나만 하는 진입점이 필요하기 때문이다.

실행법:
    cd <저장소 루트>
    python scripts/reindex_search.py

    설정값(MONGODB_URI 등)은 저장소 루트의 .env에서 읽는다(.env.example 참고). 배포 서버에서는
    컨테이너 환경변수로 주입된 값을 쓴다 — docs/secrets-and-config.md.
"""

import sys
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from dotenv import load_dotenv  # noqa: E402

load_dotenv(CRAWLING_ROOT / ".env")

from src.infra.db import ensure_indexes, get_batch_db  # noqa: E402


def main() -> None:
    db = get_batch_db()
    ensure_indexes(db)  # dedup 유니크 인덱스 + validator + 검색 인덱스 전부 포함

    info = db["common_activities"].index_information()
    search_index_names = (
        "idx_text_search",
        "idx_category",
        "idx_regions",
        "idx_period_status",
        "idx_period_range",
        "idx_publish_status",
    )
    print("[reindex_search] common_activities 인덱스 재생성 완료:")
    for name in search_index_names:
        status = "OK" if name in info else "MISSING"
        print(f"  - {name}: {status}")

    total = db["common_activities"].count_documents({})
    published = db["common_activities"].count_documents(
        {"$or": [{"publish_status": "PUBLISHED"}, {"publish_status": {"$exists": False}}]}
    )
    print(f"[reindex_search] 전체 문서 {total}건 중 공개(PUBLISHED 취급) 문서 {published}건")


if __name__ == "__main__":
    main()
