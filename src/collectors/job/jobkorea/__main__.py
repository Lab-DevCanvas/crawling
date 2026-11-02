"""`python -m src.collectors.job.jobkorea` 단독 실행 진입점.

수집기 하나만 손으로 돌려 원본 응답을 확인할 때 쓴다(`docs/collector-integration.md` 참고).
정식 실행 경로는 `scripts/run_collectors.py`(cron)와 `/crawl-jobs` API다.
"""

from src.collectors.http import describe_error
from src.collectors.job.jobkorea.collector import JobkoreaCollector

if __name__ == "__main__":
    try:
        JobkoreaCollector().run(mode="today")
    except Exception as e:
        print(f"[JobKorea] 실패: {describe_error(e)}")
