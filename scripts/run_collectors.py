"""
전체 collector 일괄 실행 + MongoDB 적재 — cron/스케줄러가 매일 호출하는 단일 진입점(데모용 1차 구현).

역할/범위: 각 collector의 run()을 호출해 res/results_YYYY-MM-DD.json 저장까지는 기존과 동일하게 유지하고,
그 결과를 (1) RawRepository(src/common/repositories/raw_repository.py)를 통해 raw_<source> 컬렉션에,
(2) normalize_item()으로 정규화해 common_activities 컬렉션에 upsert한다(등록된 정규화 함수가 없는
source는 raw에만 적재되고 common은 자동 스킵됨). 신규 collector를 추가하면 _build_collectors()에
인스턴스만 추가하면 된다(collector 인스턴스화에 API 키 등 인자가 필요하면 factory 함수로 감싼다, 아래
bokjiro/youthcenter 예시 참고).

실행법:
    cd Project/crawling
    python scripts/run_collectors.py

    (Infisical 사용 시)
    infisical run --env=dev -- python scripts/run_collectors.py

cron 연동: cron/README.md 및 cron/crontab.example 참고 — "임시로 cron을 쓴다고 가정"한 1차 구현이며,
GitHub Actions로 갈지 실제 cron으로 갈지는 아직 미확정(docs/migration.md "다음 단계" 참고).

실패 처리: 한 collector가 실패해도(예: bokjiro 429) 나머지 collector는 계속 실행한다 — 전체가 한 소스
실패로 멈추면 안 되기 때문. 실패한 소스는 콘솔에 요약으로 남긴다.
"""

import os
import sys
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(CRAWLING_ROOT / ".env")

from src.api.core.db import ensure_indexes, get_db  # noqa: E402
from src.common.normalize import normalize_item  # noqa: E402
from src.common.repositories.raw_repository import RawRepository  # noqa: E402


def _build_collectors() -> list:
    """API 키가 필요 없는 collector는 그대로, 필요한 collector는 factory로 감싸 인스턴스를 만든다."""
    from src.collectors.activity.allforyoung.allforyoung import AllforyoungCollector
    from src.collectors.activity.campuspick.campuspick_activity import CampuspickActivityCollector
    from src.collectors.activity.linkareer.linkareer_activity import LinkareerActivityCollector
    from src.collectors.contest.allcon.allcon import AllconCollector
    from src.collectors.contest.campuspick.campuspick import CampuspickCollector
    from src.collectors.contest.data_go_kr.data_go_kr import DataGoKrCollector
    from src.collectors.contest.linkareer.linkareer import LinkareerCollector
    from src.collectors.government_policy.bokjiro.bokjiro import BokjiroCollector
    from src.collectors.government_policy.youthcenter.youthcenter import YouthcenterCollector
    from src.collectors.job.jobkorea import JobkoreaCollector
    from src.collectors.job.saramin import SaraminCollector

    collectors = [
        LinkareerCollector(),
        AllconCollector(),
        CampuspickCollector(),
        DataGoKrCollector(),
        # 대외활동(공모전 제외, 2026-08-24 추가 — docs/migration.md 참고) — common_activities에도
        # category="activity"로 정규화 매핑됨(src/common/normalize.py).
        LinkareerActivityCollector(),
        CampuspickActivityCollector(),
        AllforyoungCollector(),
        # job/(사람인·잡코리아, 2026-08-24 통합) — raw_saramin/raw_jobkorea에는 적재되지만,
        # common_activities 정규화 매핑은 아직 없다(normalize_item이 None을 반환해 자동 스킵됨) —
        # 채용 정보를 공모전/정책과 같은 뷰에 합칠지는 별도 결정 필요(docs/migration.md 참고).
        SaraminCollector(),
        JobkoreaCollector(),
    ]

    bokjiro_key = os.environ.get("DATA_GO_KR_SERVICE_KEY_DECODING")
    if bokjiro_key:
        collectors.append(BokjiroCollector(service_key=bokjiro_key))
    else:
        print("[run_collectors] SKIP bokjiro: DATA_GO_KR_SERVICE_KEY_DECODING 없음")

    youthcenter_key = os.environ.get("YOUTHCENTER_API_KEY")
    if youthcenter_key:
        collectors.append(YouthcenterCollector(api_key=youthcenter_key))
    else:
        print("[run_collectors] SKIP youthcenter: YOUTHCENTER_API_KEY 없음")

    return collectors


def main() -> None:
    db = get_db()
    ensure_indexes()
    failures: list[str] = []

    for collector in _build_collectors():
        source = collector.source
        try:
            items = collector.run(mode="today")
        except Exception as e:  # noqa: BLE001 — 한 소스 실패가 전체를 막지 않게 최상위에서 흡수
            print(f"[run_collectors] {source} 실패(전체 재시도 소진): {e}")
            failures.append(source)
            continue

        raw_repo = RawRepository(db, source)
        raw_count = raw_repo.upsert_many(items)
        normalized = [n for item in items if (n := normalize_item(source, item)) is not None]
        common_count = 0
        for activity in normalized:
            db["common_activities"].find_one_and_update(
                {"source": activity["source"], "source_native_id": activity["source_native_id"]},
                {"$set": activity},
                upsert=True,
            )
            common_count += 1
        print(f"[run_collectors] {source}: raw {raw_count}건, common {common_count}건 적재 완료")

    if failures:
        print(f"[run_collectors] 실패한 소스: {', '.join(failures)}")
    else:
        print("[run_collectors] 전체 소스 성공")


if __name__ == "__main__":
    main()
