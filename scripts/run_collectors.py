"""
전체 collector 일괄 실행 + MongoDB 적재 — cron이 매일 2회 호출하는 단일 진입점(OS cron으로 스케줄링
확정, cron/README.md 참고).

역할/범위: 실제 "collector를 만들고 실행하고 저장하는" 로직은 `src/core/services/crawl_runner.py`에 있다
(scripts/는 재사용 가능한 로직을 두지 않고 호출만 한다는 원칙 — docs/directory-structure.md
"폴더별 역할" 표 참고). 이 파일은 저장 구현체(`MongoCrawlStorage`)를 조립해 `run_all()`에 넘기고
콘솔에 소스별 결과를 출력하는 CLI 래퍼다 — 배치 경로의 조립 지점이다(API 경로의 조립 지점은
`src/api/deps.py`).
`src/api/routers/crawl_jobs.py`(수동 크롤링 트리거 API)도 같은 `crawl_runner`를 호출해 cron과 API가
"collector를 어떻게 실행/저장하는지"에 대해 항상 같은 동작을 보장한다.

실행법:
    cd <저장소 루트>
    python scripts/run_collectors.py

    (Infisical 사용 시)
    infisical run --env=dev -- python scripts/run_collectors.py

cron 연동: `cron/README.md` 및 `cron/crontab.example` 참고 — 배포 서버의 OS cron으로 KST
12:00/18:00에 실행한다.

중복 방지: `store_collector_result()`가 쓰는 `RawRepository`/`ActivityRepository`의 upsert가
(source, source_native_id) 기준으로 이미 있는 문서를 갱신할 뿐 새 문서를 만들지 않으므로, 매일
"오늘자 데이터만" 재수집해도 내용이 같으면 중복 저장되지 않는다(DB 유니크 인덱스로 이중 방어 —
docs/mongodb-schema.md "중복 방지 키" 참고).

실패 처리: 한 collector가 실패해도(예: bokjiro 429) 나머지 collector는 계속 실행한다 — 전체가 한 소스
실패로 멈추면 안 되기 때문. 실패한 소스는 콘솔에 요약으로 남긴다.
"""

import sys
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(CRAWLING_ROOT / ".env")

from src.core.services.crawl_runner import (  # noqa: E402,F401 — store_collector_result는 tests/unit/test_run_collectors.py가 여전히 이 모듈 이름으로 import함
    run_all,
    store_collector_result,
)
from src.infra.crawl_storage import MongoCrawlStorage  # noqa: E402
from src.infra.db import ensure_indexes, get_db  # noqa: E402


def main() -> None:
    db = get_db()
    ensure_indexes()

    summary = run_all(MongoCrawlStorage(db))

    for source, result in summary["results"].items():
        print(
            f"[run_collectors] {source}: raw {result['raw_count']}건, common {result['common_count']}건 적재 완료"
        )

    skipped = summary.get("skipped", [])
    if skipped:
        print(
            f"[run_collectors] 운영자가 비활성화(SourceConfig.enabled=False)해 건너뛴 소스: {', '.join(skipped)}"
        )

    failures = summary["failures"]
    if failures:
        for source, error in failures.items():
            print(f"[run_collectors] {source} 실패(전체 재시도 소진): {error}")
        print(f"[run_collectors] 실패한 소스: {', '.join(failures)}")
    else:
        print(
            "[run_collectors] 전체 소스 성공(비활성화된 소스 제외)"
            if skipped
            else "[run_collectors] 전체 소스 성공"
        )


if __name__ == "__main__":
    main()
