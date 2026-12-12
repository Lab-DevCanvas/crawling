"""
사람인 채용달력 수집 오케스트레이션 + `BaseCollector` 래퍼.

역할/범위: `client.py`(네트워크)와 `parser.py`(순수 파싱)를 엮는 얇은 층이다. API가 월 단위로
응답하므로 "그 달을 받아 그날 키만 고른다"가 수집 흐름의 전부다.

상세 조회는 **값을 덧붙이기만 한다.** 달력에는 기업 자체 주소도 본문도 없어 공고마다 상세를 더
받는데, 그 요청이 실패해도 공고는 남는다(`detail_completes_item = False`) — 달력은 그 날짜에만
그 공고를 싣기 때문에, 주소 하나를 더 얻으려다 공고를 버리면 그 공고는 다음 날 어디에도 없다.
두 종류의 상세를 가르는 근거는 `src/collectors/outcome.py` 머리글이 소유한다.

기간 판정(`judge_period`)은 여기서 하지 않는다. 채용 소스는 raw에 start_date/deadline 원문만 넣고
`src/core/services/collection/schema_mapping.py`가 정규화 시점에 판정한다(`docs/collector-integration.md` 참고).
"""

from __future__ import annotations

from datetime import date

from src.collectors.base import BaseCollector
from src.collectors.job.saramin import client, parser
from src.collectors.period import today_kst


def crawl_saramin(target_date: date) -> list[dict]:
    """사람인 채용달력에서 target_date에 시작하는 공고를 반환한다."""
    raw_json = client.fetch_calendar_raw(target_date.strftime("%Y%m"))
    return parser.parse_calendar(raw_json, target_date.strftime("%Y%m%d"))


class SaraminCollector(BaseCollector):
    """`crawl_saramin()`을 BaseCollector 인터페이스로 감싸는 얇은 래퍼."""

    source = "saramin"
    fetches_detail = True
    detail_completes_item = False
    result_namespace = source

    def fetch_today(self) -> list[dict]:
        return self._with_homepage(crawl_saramin(today_kst()))

    def fetch_all(self) -> list[dict]:
        # 현재 구현 범위는 월간 응답 중 오늘 일정 하나 — fetch_today와 동일하게 둔다.
        # 월 전체를 백필하려면 같은 월간 원본을 날짜 키별로 파싱하도록 확장하면 된다.
        return self.fetch_today()

    def _with_homepage(self, items: list[dict]) -> list[dict]:
        """공고마다 상세를 한 번 받아 기업 자체 주소를 덧붙인다."""
        return self.details.enrich_optional(
            items,
            native_id_of=lambda item: str(item.get("source_job_id")),
            fetch_detail=self._fetch_detail,
        )

    def _fetch_detail(self, item: dict) -> dict:
        """상세 요청 **두 번**으로 기업 주소와 본문을 함께 덧붙인다.

        왜 두 번인가: 두 값이 서로 다른 주소에 있다. 기업 주소는 공고 페이지의 메타에 있고,
        본문은 그 페이지가 빈 iframe으로 비워 둔 다른 주소에 있다(`client.BODY_URL_TMPL`).
        공고 페이지만 받으면 본문을 영원히 얻지 못한다.

        본문 요청이 실패해도 기업 주소는 남긴다 — 이 상세는 값을 덧붙이기만 하므로
        (`detail_completes_item = False`) 한쪽 실패로 다른 쪽을 버릴 이유가 없다."""
        native_id = str(item["source_job_id"])
        enriched: dict = {
            "homepage_url": parser.parse_homepage_url(client.fetch_detail_raw(native_id))
        }
        try:
            enriched.update(parser.parse_body(client.fetch_body_raw(native_id)))
        except Exception:  # noqa: BLE001 — 본문을 못 받아도 기업 주소는 남긴다
            enriched.update({"detail_text": None, "body_image_urls": []})
        return enriched
