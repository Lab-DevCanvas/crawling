"""
사람인 채용달력 수집 오케스트레이션 + `BaseCollector` 래퍼.

역할/범위: `client.py`(네트워크)와 `parser.py`(순수 파싱)를 엮는 얇은 층이다. API가 월 단위로
응답하므로 "그 달을 받아 그날 키만 고른다"가 수집 흐름의 전부다.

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
    fetches_detail = False
    result_namespace = source

    def fetch_today(self) -> list[dict]:
        return crawl_saramin(today_kst())

    def fetch_all(self) -> list[dict]:
        # 현재 구현 범위는 월간 응답 중 오늘 일정 하나 — fetch_today와 동일하게 둔다.
        # 월 전체를 백필하려면 같은 월간 원본을 날짜 키별로 파싱하도록 확장하면 된다.
        return self.fetch_today()
