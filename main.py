"""
크롤링 메인 실행 파일

실행:
    python main.py

출력:
    - 콘솔: 각 카테고리별 결과 요약
    - 파일: res/results_YYYY-MM-DD.json

JSON 구조:
    {
      "date": "YYYY-MM-DD",
      "jobs":       [...],  # 채용 정보
      "contests":   [...],  # 공모전
      "policies":   [...],  # 정부 혜택/정책
      "activities": [...]   # 대외활동
    }
"""

import json
import os
import time
from datetime import date, datetime, timezone, timedelta

import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from job.saramin import crawl_saramin
from job.jobkorea import crawl_jobkorea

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


# ── 카테고리별 크롤링 함수 ────────────────────────────────────────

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


def crawl_contests(_today: date) -> list[dict]:
    """공모전 크롤링 (향후 구현 예정)"""
    # TODO: contest/ 폴더에 크롤러 구현 후 import 및 연결
    return []


def crawl_policies(_today: date) -> list[dict]:
    """정부 혜택/정책 크롤링 (향후 구현 예정)"""
    # TODO: policy/ 폴더에 크롤러 구현 후 import 및 연결
    return []


def crawl_activities(_today: date) -> list[dict]:
    """대외활동 크롤링 (향후 구현 예정)"""
    # TODO: activity/ 폴더에 크롤러 구현 후 import 및 연결
    return []


# ── 결과 저장 ─────────────────────────────────────────────────────

def save_json(data: dict, today: date) -> str:
    res_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "res")
    os.makedirs(res_dir, exist_ok=True)
    output_path = os.path.join(res_dir, f"results_{today}.json")
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return output_path


# ── 메인 ─────────────────────────────────────────────────────────

CATEGORIES = [
    ("jobs",       crawl_jobs,       "채용 정보"),
    ("contests",   crawl_contests,   "공모전"),
    ("policies",   crawl_policies,   "정부 혜택"),
    ("activities", crawl_activities, "대외활동"),
]


def main() -> None:
    today = get_today_kst()
    print(f"크롤링 시작 (Asia/Seoul 기준 오늘: {today})\n")

    output = {"date": str(today)}

    for key, fn, label in CATEGORIES:
        print_section(f"{label} 크롤링")
        # jobs는 내부에서 직접 retry 처리하므로 run_with_retry 불필요
        if key == "jobs":
            items = fn(today)
        else:
            items = run_with_retry(fn, today, label)
        count = sum(1 for item in items if not item.get("error"))
        output[key] = {"count": count, "items": items}
        print()

    # ── 요약 ─────────────────────────────────────────────────────
    print_section("SUMMARY")
    total = 0
    for key, _, label in CATEGORIES:
        count = output[key]["count"]
        total += count
        print(f"{label}: {count}개")
    print(f"합계: {total}개")

    # ── JSON 파일 저장 ────────────────────────────────────────────
    saved_path = save_json(output, today)
    print(f"\n[저장 완료] {saved_path}")


if __name__ == "__main__":
    main()
