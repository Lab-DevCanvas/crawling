"""
캠퍼스픽(에브리커리어) 대외활동 목록 수집 (공모전 제외 — 원 요청 항목 ①)

방식: https://www.campuspick.com/activity 정적 SSR fallback(#seo-fallback) HTML 파싱
      + 상세페이지(https://www.campuspick.com/activity/view?id={id})의 `__INITIAL_STATE__`
      스크립트 태그 파싱. 기존 `src/collectors/contest/campuspick/campuspick.py`(공모전)와 같은
      사이트·같은 파싱 패턴이며 URL 경로(`/contest` → `/activity`)만 다르다(캠퍼스픽은 "에브리커리어"로
      리브랜딩됐지만 도메인/구조는 동일).

별도 API 호출이나 headless 브라우저 없이 #seo-fallback 정적 HTML 파싱만으로 수집 가능하다
(api2.campuspick.com은 광고 노출 로그만 호출하고 목록 데이터 자체는 SSR로 내려온다).

추출 필드(목록): 활동 제목, 주최기관, 상세 URL
추출 필드(상세): 시작일/종료일, 홈페이지 링크, 본문 설명(detail_text), 조회수, 등록일
(기존 contest/campuspick.py와 동일한 필드셋 — 상금 관련 필드는 대외활동에 해당 없어 제외)

실행법:
    cd Project/crawling
    pip install -r requirements.txt
    python src/collectors/activity/campuspick/campuspick_activity.py

필요 환경변수: 없음(공개 페이지)

출력: src/collectors/activity/campuspick/res/results_YYYY-MM-DD.json

비고: #seo-fallback 리스트에 담긴 항목만 조회한다(페이지네이션 파라미터는 미조사, 기존 contest
collector와 동일한 제약). fetch_all()은 fetch_today()와 동일 — TODO: 페이지네이션 확장 여지.

기간 판정 및 상세 조회: 목록(#seo-fallback)에는 기간 정보가 전혀 없어 1차 필터링이 불가능하다 —
그래서 목록에 있는 항목 전부를 상세페이지까지 조회한 뒤, 그 결과(start_date/end_date)로 기간을
판정하고 expired만 제외한다(기존 contest/campuspick.py와 동일한 제약).

source는 기존 공모전 collector(source="campuspick")와 겹치지 않도록 "campuspick_activity"로
구분한다(같은 사이트라도 도메인이 다른 별도 raw 컬렉션으로 취급 — docs/mongodb-schema.md 참고).

출력 데이터 구조 예시(필드별 의미 포함):
{
  "source": "campuspick_activity",       // 고정값 — 공모전 collector(source="campuspick")와 구분되는 별도 출처 식별자
  "activity_id": "35726",                // 캠퍼스픽 내부 활동 ID
  "title": "...",                        // 활동 제목
  "organization": "...",                 // 주최기관명(목록 제공)
  "detail_url": "https://...",           // 상세페이지 링크
  "detail_text": "...",                  // (상세) 본문 설명 전문(통짜 텍스트로 보존)
  "homepage_url": "https://...",         // (상세) 지원/홈페이지 링크(없으면 null)
  "view_count": 76,                      // (상세) 조회수
  "created_at": "2026-08-24 18:12:00",   // (상세) 등록일
  "period_status": "ongoing",            // 기간 판정 결과 — src/collectors/period.py 참고
  "period_start": "2026-08-19",          // 판정된 시작일(ISO, 상세의 start_date 기반)
  "period_end": "2026-08-31",            // 판정된 종료일(ISO, 상세의 end_date 기반) — 오늘 이전이면 expired로 제외됨
  "period_basis": "end_date",            // 위 판정을 내린 근거
  "raw_period_text": null                // 판정 근거가 된 원본 텍스트(이 소스는 항상 null)
}
"""

import json
import os
import re
import sys

import httpx
from bs4 import BeautifulSoup

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
from src.collectors import http as collector_http
from src.collectors.base import BaseCollector
from src.collectors.http import DEFAULT_HEADERS
from src.collectors.period import is_expired, judge_period, today_kst

LIST_URL = "https://www.campuspick.com/activity"
DETAIL_URL_TMPL = "https://www.campuspick.com/activity/view?id={id}"

_INITIAL_STATE_RE = re.compile(
    r'<script id="__INITIAL_STATE__" type="application/json">(.*?)</script>', re.S
)
_ID_RE = re.compile(r"[?&]id=(\d+)")


class CampuspickActivityCollector(BaseCollector):
    source = "campuspick_activity"

    def _fetch_list_raw(self) -> str:
        resp = collector_http.get(LIST_URL, source=self.source, headers=DEFAULT_HEADERS)
        resp.raise_for_status()
        return resp.text

    def _parse_list(self, html: str) -> list[dict]:
        """#seo-fallback 파싱만 하는 순수 함수 — 네트워크 호출 없음."""
        soup = BeautifulSoup(html, "html.parser")
        fallback = soup.find("div", id="seo-fallback")
        if fallback is None:
            raise RuntimeError("캠퍼스픽(대외활동) #seo-fallback을 찾지 못함 — 페이지 구조가 바뀌었을 수 있음")

        items = []
        for li in fallback.find_all("li"):
            a = li.find("a")
            if a is None:
                continue
            title = a.find("h3")
            org = a.find("p")
            href_attr = a.get("href", "")
            href = href_attr if isinstance(href_attr, str) else ""
            m = _ID_RE.search(href)
            items.append(
                {
                    "source": self.source,
                    "activity_id": m.group(1) if m else None,
                    "title": title.get_text(strip=True) if title else None,
                    "organization": org.get_text(strip=True) if org else None,
                    "detail_url": f"https://www.campuspick.com{href}" if href else None,
                }
            )
        return items

    def _fetch_list(self) -> list[dict]:
        return self._parse_list(self._fetch_list_raw())

    def _fetch_detail_raw(self, activity_id: str) -> str | None:
        url = DETAIL_URL_TMPL.format(id=activity_id)
        try:
            resp = collector_http.get(url, source=self.source, headers=DEFAULT_HEADERS)
            resp.raise_for_status()
            return resp.text
        except httpx.HTTPError as e:
            print(f"  [CampuspickActivity] WARN: 상세 조회 실패({activity_id}): {e}")
            return None

    def _parse_detail(self, html: str) -> dict:
        """상세페이지 __INITIAL_STATE__ 파싱만 하는 순수 함수 — 네트워크 호출 없음. 이 모듈의 유일한
        기간 판정 근거다(목록에는 기간이 아예 없음)."""
        try:
            m = _INITIAL_STATE_RE.search(html)
            if not m:
                return judge_period(today=today_kst())
            state = json.loads(m.group(1))
            activity = state.get("activity") or {}
        except ValueError as e:
            print(f"  [CampuspickActivity] WARN: 상세 파싱 실패: {e}")
            return {}

        period = judge_period(
            start=activity.get("start_date"), end=activity.get("end_date"), today=today_kst()
        )

        return {
            "detail_text": activity.get("description") or None,
            "homepage_url": activity.get("website") or None,
            "view_count": activity.get("view_count"),
            "created_at": activity.get("created_at") or None,
            **period,
        }

    def _fetch_detail(self, activity_id: str) -> dict:
        html = self._fetch_detail_raw(activity_id)
        return self._parse_detail(html) if html is not None else {}

    def _fetch(self) -> list[dict]:
        items = self._fetch_list()
        for item in items:
            item.update(self._fetch_detail(item["activity_id"]))
        return [item for item in items if not is_expired(str(item.get("period_status")))]

    def fetch_today(self) -> list[dict]:
        """#seo-fallback 정적 리스트를 조회하고, 상세페이지로 기간을 확인해 마감된 항목을 제외한다."""
        return self._fetch()

    def fetch_all(self) -> list[dict]:
        """TODO: 페이지네이션 미구현 — 현재는 fetch_today()와 동일하게 fallback 리스트 전체를 반환."""
        return self._fetch()


if __name__ == "__main__":
    try:
        CampuspickActivityCollector().run(mode="today")
    except Exception as e:
        print(f"[CampuspickActivity] 실패: {e}")
