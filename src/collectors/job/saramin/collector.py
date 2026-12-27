"""
사람인 채용달력 수집 오케스트레이션 + `BaseCollector` 래퍼.

역할/범위: `client.py`(네트워크)와 `parser.py`(순수 파싱)를 엮는 얇은 층이다. API가 월 단위로
응답하므로 그 달을 받아 오늘 시작하는 공고를 고른다.

**오늘만 보면 공고가 빠진다.** 사람인은 마지막 회차 뒤에 올라온 공고도, 시작일을 지난 날짜로 적어
늦게 등록한 공고도 그 시작일 칸에 싣는다. 다음 날에는 그 칸을 보지 않으므로 영영 만나지 못한다.
그래서 최근 `LOOKBACK_DAYS`일의 칸에서 저장돼 있지 않고 마감되지 않은 공고도 함께 받는다.

기업 홈페이지와 지원 링크는 모바일 상세에서, 본문은 별도 상세요강에서 읽는다.
받는데, 그 요청이 실패해도 공고는 남는다(`detail_completes_item = False`) — 달력은 그 날짜에만
그 공고를 싣기 때문에, 주소 하나를 더 얻으려다 공고를 버리면 그 공고는 다음 날 어디에도 없다.
두 종류의 상세를 가르는 근거는 `src/collectors/outcome.py` 머리글이 소유한다.

기간 판정(`judge_period`)은 여기서 하지 않는다. 채용 소스는 raw에 start_date/deadline 원문만 넣고
`src/core/services/collection/schema_mapping.py`가 정규화 시점에 판정한다(`docs/collector-integration.md` 참고).
"""

from __future__ import annotations

from datetime import date, timedelta

from src.collectors.base import BaseCollector
from src.collectors.job.saramin import client, parser
from src.collectors.outcome import CollectorContext
from src.collectors.period import today_kst
from src.shared.errors.collection import ItemDetailError

#: 놓친 공고를 찾아 되돌아보는 날짜 수.
LOOKBACK_DAYS = 30

#: 한 회차에 따라잡는 공고 수. 공고마다 요청이 두 번 나가므로, 밀린 것이 많아도 나눠 받는다.
MAX_CATCH_UP = 60


def crawl_saramin(target_date: date) -> list[dict]:
    """사람인 채용달력에서 target_date에 시작하는 공고를 반환한다."""
    raw_json = client.fetch_calendar_raw(target_date.strftime("%Y%m"))
    return parser.parse_calendar(raw_json, target_date.strftime("%Y%m%d"))


def find_missed(today: date, known_ids: frozenset[str]) -> list[dict]:
    """어제까지 시작했고 아직 열려 있는데 저장돼 있지 않은 공고. 최근에 시작한 것이 앞에 온다."""
    first = today - timedelta(days=LOOKBACK_DAYS)
    missed: dict[str, dict] = {}
    for month in sorted({first.strftime("%Y%m"), today.strftime("%Y%m")}):
        raw_json = client.fetch_calendar_raw(month)
        for item in parser.parse_open_between(
            raw_json, first.strftime("%Y%m%d"), today.strftime("%Y%m%d")
        ):
            native_id = item["source_job_id"]
            if native_id and native_id not in known_ids and item["start_date"] != str(today):
                missed[native_id] = item
    return sorted(missed.values(), key=lambda item: item["start_date"] or "", reverse=True)


class SaraminCollector(BaseCollector):
    """`crawl_saramin()`을 BaseCollector 인터페이스로 감싸는 얇은 래퍼."""

    source = "saramin"
    fetches_detail = True
    detail_completes_item = False
    result_namespace = source
    uses_collection_context = True

    def __init__(self) -> None:
        #: 저장된 공고 번호. 읽지 못했으면 `None`이고, 그때는 무엇을 놓쳤는지 알 수 없어 오늘만 본다.
        self._known_ids: frozenset[str] | None = None

    def prepare(self, context: CollectorContext) -> None:
        self._known_ids = frozenset(context.last_collected)

    def fetch_today(self) -> list[dict]:
        today = today_kst()
        items = crawl_saramin(today)
        if self._known_ids is not None:
            already = self._known_ids | {str(item["source_job_id"]) for item in items}
            missed = find_missed(today, already)
            print(f"[Saramin] 놓친 공고 {len(missed)}건 중 {min(len(missed), MAX_CATCH_UP)}건 수집")
            items += missed[:MAX_CATCH_UP]
            self.details.deferred += len(missed[MAX_CATCH_UP:])
        return self._with_homepage(items)

    def fetch_all(self) -> list[dict]:
        # fetch_today()가 이미 놓친 공고까지 되돌아본다.
        return self.fetch_today()

    def _with_homepage(self, items: list[dict]) -> list[dict]:
        """공고마다 모바일 상세를 한 번 받아 기업·지원 주소를 덧붙인다."""
        return self.details.enrich_optional(
            items,
            native_id_of=lambda item: str(item.get("source_job_id")),
            fetch_detail=self._fetch_detail,
        )

    def _fetch_detail(self, item: dict) -> dict:
        """모바일 상세에서 두 주소를 읽고 별도 본문을 덧붙인다."""
        native_id = str(item["source_job_id"])
        html = client.fetch_detail_raw(native_id)
        enriched: dict = {
            "homepage_url": parser.parse_homepage_url(html),
        }
        try:
            enriched["application_url"] = parser.parse_application_url(html, native_id)
        except ItemDetailError as e:
            # 지원 주소만 모른다. 실패로 남기되 기업 주소와 본문은 버리지 않는다.
            self.details.record_failure(native_id, e.kind, e.reason)
        try:
            enriched.update(parser.parse_body(client.fetch_body_raw(native_id)))
        except Exception:  # noqa: BLE001 — 본문을 못 받아도 기업 주소는 남긴다
            enriched.update({"detail_text": None, "body_image_urls": []})
        return enriched
