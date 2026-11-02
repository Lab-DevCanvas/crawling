"""격리된 로컬 DB에 합성 RAG 공고 3건을 적재한다. 실제 공고로 사용하지 않는다.

실행: MONGODB_DB_NAME=taco_rag_demo python scripts/seed_ai_demo.py
실제 저장 로직은 src/infra/repositories/activity_repository.py가 담당한다.
"""

import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.infra.db import get_batch_db  # noqa: E402
from src.infra.repositories.activity_repository import ActivityRepository  # noqa: E402
from src.shared.config import get_settings  # noqa: E402


def main() -> None:
    settings = get_settings()
    if settings.mongodb_db_name != "taco_rag_demo" or not settings.mongodb_uri.startswith(
        ("mongodb://127.0.0.1:", "mongodb://localhost:")
    ):
        raise SystemExit("로컬 taco_rag_demo DB에서만 실행할 수 있습니다.")
    repository = ActivityRepository(get_batch_db())
    today = datetime.now(ZoneInfo("Asia/Seoul")).date()
    for index, (title, region, amount) in enumerate(
        [
            ("데이터 분석 공모전", "SEOUL", 1000000),
            ("AI 서비스 개발 공모전", "NATIONWIDE", 2000000),
            ("청년 데이터 분석 교육", "BUSAN", 0),
        ],
        1,
    ):
        repository.upsert_one(
            {
                "source": "rag-demo",
                "source_native_id": str(index),
                "title": "[로컬 합성 예제] " + title,
                "category": "contest" if index < 3 else "activity",
                "summary": "실제 모집이 아닌 로컬 테스트용 데이터. 데이터 분석 및 AI 실습 경험.",
                "period_status": "ongoing",
                "period_start": today.isoformat(),
                "period_end": (today + timedelta(days=7 * index)).isoformat(),
                "organization": {"name": "테스트 기관", "evidence": None},
                "benefits": [{"type": "상금", "amount": f"{amount}원", "amount_krw": amount}],
                "regions": [region],
                "publish_status": "PUBLISHED",
            }
        )
    print("합성 테스트 공고 3건 적재 완료(taco_rag_demo).")


from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

if __name__ == "__main__":
    main()
