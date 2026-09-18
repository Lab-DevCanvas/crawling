"""
캠퍼스픽 공모전 목록 수집

방식: https://www.campuspick.com/contest 정적 SSR fallback(#seo-fallback) HTML 파싱
      (본문 화면은 SPA지만, 검색엔진용 정적 목록이 같은 페이지에 숨겨져 있어 이를 사용)
      + 상세페이지(https://www.campuspick.com/contest/view?id={id})의 `__INITIAL_STATE__`
      스크립트 태그 파싱(2026-08-19 추가) — 상세페이지도 SPA라 화면 자체는 비어있지만, 초기 상태
      데이터가 서버 렌더링 시점에 이 script 태그 안에 그대로 박혀 있어 별도 JS 실행 없이 파싱 가능함을
      확인했다(⚠️ 최초 조사 시엔 "JS 렌더링 전용이라 불가능"으로 오판했으나, `__INITIAL_STATE__` 발견
      후 가능한 것으로 정정 — docs/coding-standards.md §6-1 정합성 유지 규칙에 따라 이 정정 경위를 남김).
추출 필드(목록): 공모전 제목, 주최기관, 상세 URL
추출 필드(상세, 신규): 시작일/종료일, 홈페이지 링크, 본문 설명(전체 텍스트, 라벨 없이 자유 서술이라
detail_text로 통짜 보존 — 공모주제/모집부문/응모자격/제출서류/제출방법이 전부 이 안에 섞여 있음),
상금 관련(prize_top/prize_total, 사이트가 0으로 채워 실제 상금 정보 없는 경우도 있음), 조회수, 등록일

실행법:
    cd Project/crawling
    pip install -r requirements.txt
    python src/collectors/contest/campuspick/campuspick.py

필요 환경변수: 없음(공개 페이지)

출력: src/collectors/contest/campuspick/res/results_YYYY-MM-DD.json

비고: #seo-fallback 리스트에 담긴 항목만 조회한다(페이지네이션 파라미터는 미조사).
fetch_all()은 현재 fetch_today()와 동일 — 전체 페이지 수집은 후속 조사 필요(TODO).

기간 판정 및 상세 조회(2026-08-19 확장): 목록(#seo-fallback)에는 기간 정보가 전혀 없어 1차 필터링이
불가능하다 — 그래서 목록에 있는 항목 전부를 상세페이지까지 조회한 뒤, 그 결과(start_date/end_date)로
기간을 판정하고 expired만 제외한다(다른 모듈처럼 "목록에서 먼저 거르기"를 할 수 없는 유일한 모듈).

출력 데이터 구조 예시(필드별 의미 포함, 2026-08-20 추가 — 실제 데이터를 보지 않아도 구조 파악 가능):
{
  "source": "campuspick",               // 고정값 — 데이터 출처 식별자
  "contest_id": "35646",                // 캠퍼스픽 내부 공모전 ID
  "title": "...",                       // 공모전 제목
  "organization": "...",                // 주최기관명(목록 제공)
  "detail_url": "https://...",          // 상세페이지 링크
  "detail_text": "...",                 // (상세) 본문 설명 전문 — 공모주제/모집부문/응모자격/제출방법이 항목별로 분리되어 있지 않고 하나의 서술로 되어 있어 통짜 텍스트로 보존
  "homepage_url": "https://...",        // (상세) 주최기관 홈페이지(없으면 null)
  "prize_top": 1000000,                 // (상세) 최고 상금(원, 정보 없으면 0 또는 null일 수 있음)
  "prize_total": "...",                 // (상세) 총 상금(원, 없으면 null)
  "view_count": "...",                  // (상세) 조회수
  "created_at": "...",                  // (상세) 공모전 등록일
  "period_status": "ongoing",           // 기간 판정 결과(ongoing/upcoming/always_open/unknown/expired) — src/collectors/period.py 참고
  "period_start": "2026-11-02",         // 판정된 접수 시작일(ISO, 상세의 start_date 기반) — 이 모듈은 목록에 기간이 없어 상세 조회 결과가 유일한 판정 근거
  "period_end": "2026-11-13",           // 판정된 접수 마감일(ISO, 상세의 end_date 기반) — 오늘 이전이면 expired로 제외됨
  "period_basis": "end_date",           // 위 판정을 내린 근거
  "raw_period_text": null               // 판정 근거가 된 원본 텍스트(이 소스는 항상 null)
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

LIST_URL = "https://www.campuspick.com/contest"
DETAIL_URL_TMPL = "https://www.campuspick.com/contest/view?id={id}"

_INITIAL_STATE_RE = re.compile(
    r'<script id="__INITIAL_STATE__" type="application/json">(.*?)</script>', re.S
)
_ID_RE = re.compile(r"[?&]id=(\d+)")


class CampuspickCollector(BaseCollector):
    source = "campuspick"

    def _fetch_list_raw(self) -> str:
        resp = collector_http.get(LIST_URL, source=self.source, headers=DEFAULT_HEADERS)
        resp.raise_for_status()
        return resp.text

    @staticmethod
    def _parse_list(html: str) -> list[dict]:
        soup = BeautifulSoup(html, "html.parser")
        fallback = soup.find("div", id="seo-fallback")
        if fallback is None:
            raise RuntimeError("캠퍼스픽 #seo-fallback을 찾지 못함 — 페이지 구조가 바뀌었을 수 있음")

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
                    "source": "campuspick",
                    "contest_id": m.group(1) if m else None,
                    "title": title.get_text(strip=True) if title else None,
                    "organization": org.get_text(strip=True) if org else None,
                    "detail_url": f"https://www.campuspick.com{href}" if href else None,
                }
            )
        return items

    def _fetch_list(self) -> list[dict]:
        return self._parse_list(self._fetch_list_raw())

    def _fetch_detail_raw(self, contest_id: str) -> str:
        url = DETAIL_URL_TMPL.format(id=contest_id)
        resp = collector_http.get(url, source=self.source, headers=DEFAULT_HEADERS)
        resp.raise_for_status()
        return resp.text

    @staticmethod
    def _parse_detail(html: str) -> dict:
        """상세페이지의 __INITIAL_STATE__에서 부가 필드를 파싱한다. 여기서 얻는 기간이 이 모듈의
        유일한 기간 판정 근거다(목록에는 기간이 아예 없음)."""
        m = _INITIAL_STATE_RE.search(html)
        if not m:
            # __INITIAL_STATE__ 자체를 못 찾음(페이지 구조 변경 의심) — 기간을 알 수 없으므로
            # 보수적으로 unknown 처리(제외하지 않음), 나머지 상세 필드는 비워둠.
            return judge_period(today=today_kst())
        state = json.loads(m.group(1))
        activity = state.get("activity") or {}

        period = judge_period(
            start=activity.get("start_date"), end=activity.get("end_date"), today=today_kst()
        )

        return {
            "detail_text": activity.get("description") or None,
            "homepage_url": activity.get("website") or None,
            "prize_top": activity.get("prize_top") or None,
            "prize_total": activity.get("prize_total") or None,
            "view_count": activity.get("view_count"),
            "created_at": activity.get("created_at") or None,
            **period,
        }

    def _fetch_detail(self, contest_id: str) -> dict:
        """실패해도 예외를 삼키고 빈 값을 반환한다(상세는 보강 정보 — 목록 필드는 이미 확보돼 있음)."""
        try:
            html = self._fetch_detail_raw(contest_id)
        except (httpx.HTTPError, ValueError) as e:
            print(f"  [Campuspick] WARN: 상세 조회 실패({contest_id}): {e}")
            return {}
        return self._parse_detail(html)

    def _fetch(self) -> list[dict]:
        items = self._fetch_list()
        # 목록에 기간 정보가 없어 1차 필터링이 불가능 — 전 항목 상세 조회 후 그 결과로만 판정한다.
        for item in items:
            item.update(self._fetch_detail(item["contest_id"]))
        return [item for item in items if not is_expired(str(item.get("period_status")))]

    def fetch_today(self) -> list[dict]:
        """#seo-fallback 정적 리스트를 조회하고, 상세페이지로 기간을 확인해 마감된 항목을 제외한다."""
        return self._fetch()

    def fetch_all(self) -> list[dict]:
        """TODO: 페이지네이션 미구현 — 현재는 fetch_today()와 동일하게 fallback 리스트 전체를 반환."""
        return self._fetch()


if __name__ == "__main__":
    try:
        CampuspickCollector().run(mode="today")
    except Exception as e:
        print(f"[Campuspick] 실패: {e}")
