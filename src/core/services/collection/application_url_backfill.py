"""채용 공고 지원 URL 보충 정책. 외부 조회와 저장 구현은 호출자가 주입한다.

원본에 필드가 없으면 미확인, null이면 확인된 홈페이지 지원 없음이다.
기존 URL은 재조회하지 않고 공통 문서에 동기화하므로 두 저장 사이 실패도 재실행으로 복구한다.
"""

from collections.abc import Callable
from time import sleep

from src.core.ports.application_url_backfill import (
    ApplicationUrlActivityRepository,
    ApplicationUrlRawRepository,
)


def backfill_application_urls(
    raw: ApplicationUrlRawRepository,
    activities: ApplicationUrlActivityRepository,
    fetch_url: Callable[[str], str | None],
    *,
    source: str,
    today: str,
    include_expired: bool,
    after: str,
    limit: int,
    delay: float,
    dry_run: bool,
    report: Callable[[dict], None],
) -> dict:
    """최대 limit개를 확인한다. 항목 실패는 보고 후 계속하고 미확인 상태로 남긴다."""
    counts = {"scanned": 0, "found": 0, "no_homepage": 0, "failed": 0, "filled": 0}
    last_id = after
    requested = False
    for item in raw.application_url_candidates(
        today=today, include_expired=include_expired, after=after, limit=limit
    ):
        native_id = str(item["source_native_id"])
        last_id = native_id
        counts["scanned"] += 1
        try:
            if "application_url" not in item or item["application_url"] == "":
                if requested:
                    sleep(delay)
                requested = True
                url = fetch_url(native_id)
                if not dry_run:
                    item = raw.fill_application_url(native_id, url)
                    url = item["application_url"]
            else:
                url = item["application_url"]
            if url is None:
                counts["no_homepage"] += 1
                report({"native_id": native_id, "status": "no_homepage"})
                continue
            counts["found"] += 1
            status = activities.fill_application_url(source, native_id, url, dry_run=dry_run)
            if status in ("filled", "would_fill"):
                counts["filled"] += 1
            elif status == "common_missing":
                counts["failed"] += 1
            report({"native_id": native_id, "status": status, "application_url": url})
        except Exception as exc:
            counts["failed"] += 1
            # 예외 문자열에는 외부 주소·비밀값이 섞일 수 있으므로 클래스명만 보고한다.
            report({"native_id": native_id, "status": "failed", "error": type(exc).__name__})
    return {**counts, "after": last_id, "dry_run": dry_run}
