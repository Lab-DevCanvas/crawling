"""
채용 정보(사람인/잡코리아) 크롤링 실행 파일 — ⚠️ 레거시(2026-08-24부로 사실상 대체됨).

2026-08-24 갱신: job/(사람인·잡코리아)도 `SaraminCollector`/`JobkoreaCollector`(BaseCollector 계열,
crawl_saramin/crawl_jobkorea 로직 자체는 변경 없음)로 리팩토링되어 `scripts/run_collectors.py`에
통합됐다 — 이제 res/ 파일 저장뿐 아니라 MongoDB `raw_saramin`/`raw_jobkorea` 컬렉션 적재까지 그
스크립트 하나로 된다(`docs/collector-integration.md`, `docs/migration.md` 참고). 이 파일(`main.py`)은
과거 출력 포맷(`res/results_YYYY-MM-DD.json`에 `{"date","jobs":{"count","items"}}`)이 필요할 때만
쓰고, 신규 자동화(cron 등)는 `scripts/run_collectors.py`를 쓴다.

실행:
    python main.py

출력:
    - 콘솔: 결과 요약
    - 파일: res/results_YYYY-MM-DD.json ({"date", "jobs": {"count", "items"}})
"""

import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.collectors.job.jobkorea import crawl_jobkorea
from src.collectors.job.saramin import crawl_saramin

KST = timezone(timedelta(hours=9))

RETRY_COUNT = 3
RETRY_DELAY = 180  # 초 (3분)

JOB_SCHEMA_FIELDS = [
    "source",
    "source_job_id",
    "company",
    "title",
    "start_date",
    "deadline",
    "detail_url",
    "location",
    "experience",
    "employment_type",
    "job_category",
]


def get_today_kst() -> date:
    return datetime.now(KST).date()


def normalize(job: dict) -> dict:
    """스키마 필드 순서를 통일하고 누락 필드를 None 으로 채운다."""
    return {field: job.get(field) for field in JOB_SCHEMA_FIELDS}


def print_section(title: str) -> None:
    print("=" * 30)
    print(title)
    print("=" * 30)


def run_with_retry(fn, today: date, label: str) -> list:
    """
    크롤링 함수를 실행하고, 예외 발생 시 RETRY_DELAY초 간격으로
    최대 RETRY_COUNT번 재시도한다. 모두 실패하면 에러 객체를 담은 배열을 반환한다.
    """
    last_error = None
    for attempt in range(RETRY_COUNT + 1):
        try:
            return fn(today)
        except Exception as e:
            last_error = e
            if attempt < RETRY_COUNT:
                wait_min = RETRY_DELAY // 60
                print(f"[{label}] 오류 발생: {e}")
                print(f"[{label}] {wait_min}분 후 재시도... ({attempt + 1}/{RETRY_COUNT})")
                time.sleep(RETRY_DELAY)
            else:
                print(f"[{label}] {RETRY_COUNT}회 재시도 모두 실패.")
                return [{"error": True, "source": label.lower(), "message": str(last_error)}]


def crawl_jobs(today: date) -> list[dict]:
    """채용 정보 크롤링 (사람인 + 잡코리아)"""
    results = []

    saramin_jobs = run_with_retry(
        lambda d: [normalize(j) for j in crawl_saramin(d)],
        today,
        "Saramin",
    )
    saramin_count = sum(1 for j in saramin_jobs if not j.get("error"))
    print(f"[Saramin] {saramin_count}개 수집\n")
    results.extend(saramin_jobs)

    jobkorea_jobs = run_with_retry(
        lambda d: [normalize(j) for j in crawl_jobkorea(d)],
        today,
        "JobKorea",
    )
    jobkorea_count = sum(1 for j in jobkorea_jobs if not j.get("error"))
    print(f"[JobKorea] {jobkorea_count}개 수집\n")
    results.extend(jobkorea_jobs)

    return results


def save_json(data: dict, today: date) -> str:
    res_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "res")
    os.makedirs(res_dir, exist_ok=True)
    output_path = os.path.join(res_dir, f"results_{today}.json")
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return output_path


def main() -> None:
    today = get_today_kst()
    print(f"크롤링 시작 (Asia/Seoul 기준 오늘: {today})\n")

    print_section("채용 정보 크롤링")
    items = crawl_jobs(today)
    count = sum(1 for item in items if not item.get("error"))

    print_section("SUMMARY")
    print(f"채용 정보: {count}개")

    saved_path = save_json({"date": str(today), "jobs": {"count": count, "items": items}}, today)
    print(f"\n[저장 완료] {saved_path}")


if __name__ == "__main__":
    main()
