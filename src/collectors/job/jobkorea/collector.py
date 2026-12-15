"""
잡코리아 신입공채 달력 수집 오케스트레이션 + `BaseCollector` 래퍼.

역할/범위: `client.py`(네트워크) → `parser.py`(순수 파싱) → `classification.py`(직무명 룩업)를
어떤 순서로 엮을지만 결정한다. 이 파일에는 HTML 선택자도 엔드포인트 URL도 없다.

수집 흐름(하루치):
    1. 일간 상세 팝업 HTML을 받아(`client.fetch_day_raw`) `시작` 일정만 추린다(`parser.parse_day`).
       월간 달력은 하루 앞 6건만 노출하므로 일간 응답을 쓴다.
    2. 공고 ID 기준으로 중복을 제거한다.
    3. 공고마다 상세페이지를 받아(`client.fetch_detail_raw`) 제목·마감일·지역·경력·고용형태·직무·홈페이지 지원 주소를
       채우고 설명 프레임의 글과 이미지 주소를 추출한다(`parser.parse_detail`).
       상세를 받지 못하면 그 공고는 이번 회차에서 제외한다 — 한 공고의 실패가 하루치 수집 전체를 버리게 두지 않는다.

기간 판정(`judge_period`)은 여기서 하지 않는다. 채용 소스는 raw에 start_date/deadline 원문만 넣고
`src/core/services/collection/schema_mapping.py`가 정규화 시점에 판정한다(`docs/collector-integration.md` 참고).
"""

from __future__ import annotations

from datetime import date
from functools import partial

from src.collectors.base import BaseCollector
from src.collectors.http import describe_error
from src.collectors.job.jobkorea import client, parser
from src.collectors.job.jobkorea.classification import ClassificationTable
from src.collectors.outcome import DetailTracker
from src.collectors.period import today_kst
from src.shared.errors.collection import FailureKind, ItemDetailError


def fetch_detail(url: str, classification: ClassificationTable) -> dict:
    """상세페이지를 조회해 필드를 추출한다. 제목 또는 주요 조건 전체가 없으면 구조 실패로 올린다."""
    try:
        detail = parser.parse_detail(
            client.fetch_detail_raw(url), classification.as_dict(), parser.extract_job_id(url)
        )
    except RuntimeError as e:
        raise ItemDetailError(FailureKind.PERMANENT, describe_error(e)) from e
    if not detail.get("title"):
        raise ItemDetailError(FailureKind.PERMANENT, "상세페이지에서 제목을 찾지 못했다")
    if not any(
        detail.get(key) for key in ("deadline", "location", "experience", "employment_type")
    ):
        raise ItemDetailError(FailureKind.PERMANENT, "상세 주요 조건을 모두 찾지 못했다")
    return detail


def crawl_jobkorea(
    target_date: date,
    classification: ClassificationTable | None = None,
    tracker: DetailTracker | None = None,
) -> list[dict]:
    """target_date에 시작하는 잡코리아 공고 목록을 반환한다(위 docstring의 3단계를 그대로 실행)."""
    table = classification if classification is not None else ClassificationTable()
    details = tracker if tracker is not None else DetailTracker("jobkorea")

    raw_html = client.fetch_day_raw(target_date)
    start_entries = parser.parse_day(raw_html, client.CALENDAR_DAY_URL)

    if not start_entries:
        print(f"[JobKorea] INFO: {target_date}에 시작하는 공고 없음")
        return []

    print(f"[JobKorea] 달력에서 시작 공고 {len(start_entries)}개 발견, 상세페이지 조회 시작...")

    results: list[dict] = []
    seen: set[str] = set()

    for entry in start_entries:
        dedup_key = entry["job_id"] or entry["detail_url"]
        if dedup_key in seen:
            continue
        seen.add(dedup_key)

        native_id = str(dedup_key)
        detail_url = entry["detail_url"]
        if not detail_url:
            details.record_failure(native_id, FailureKind.PERMANENT, "상세 주소가 없다")
            continue
        detail = details.fetch(native_id, partial(fetch_detail, detail_url, table))
        if detail is None:
            continue
        print(
            f"  [JobKorea] ID={entry['job_id']} "
            f"회사={detail.get('company') or entry['company']} "
            f"제목={detail.get('title', '(없음)')} "
            f"지역={detail.get('location')} "
            f"경력={detail.get('experience')}"
        )

        results.append(
            {
                "source": "jobkorea",
                "source_job_id": entry["job_id"],
                "company": detail.get("company") or entry["company"],
                "title": detail.get("title"),
                "start_date": detail.get("start_date") or target_date.strftime("%Y-%m-%d"),
                "deadline": detail.get("deadline"),
                "detail_url": entry["detail_url"],
                "application_url": detail.get("application_url"),
                "location": detail.get("location"),
                "experience": detail.get("experience"),
                "employment_type": detail.get("employment_type"),
                "job_category": detail.get("job_category", []),
                "detail_text": detail.get("detail_text"),
                **(
                    {"body_image_urls": detail["body_image_urls"]}
                    if detail.get("body_image_urls")
                    else {}
                ),
                "positions": detail.get("positions", []),
                "position_count": detail.get("position_count"),
            }
        )

    return results


class JobkoreaCollector(BaseCollector):
    """`crawl_jobkorea()`를 BaseCollector 인터페이스로 감싸는 얇은 래퍼.

    직무 코드 룩업 테이블은 인스턴스가 들고 있어, 같은 collector로 여러 번 수집해도 CDN 조회는
    한 번만 일어난다.
    """

    source = "jobkorea"
    fetches_detail = True
    result_namespace = source

    def __init__(self) -> None:
        self._classification = ClassificationTable()

    def fetch_today(self) -> list[dict]:
        return crawl_jobkorea(
            today_kst(), classification=self._classification, tracker=self.details
        )

    def fetch_all(self) -> list[dict]:
        # 현재 구현 범위는 일간 상세 목록 하나 — fetch_today와 동일하게 둔다.
        return self.fetch_today()
