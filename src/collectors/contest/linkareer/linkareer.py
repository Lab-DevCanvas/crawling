"""
링커리어 공모전 목록 수집

방식: https://linkareer.com/list/contest 정적 SSR 데이터(__NEXT_DATA__ 내 Apollo 캐시) 파싱
      + 상세페이지(https://linkareer.com/activity/{id})의 __NEXT_DATA__ 파싱(2026-08-19 추가)
추출 필드(목록): 공모전 제목, 주최기관, 접수마감일, 상세 URL, 조회수
추출 필드(상세, 신규): 접수시작일, 대회 시작/종료일, 분야(categories), 응모대상(targets), 시상내역
(benefits), 모집규모, 홈페이지 URL, 담당자명/이메일/전화, 지역

실행법:
    cd Project/crawling
    pip install -r requirements.txt
    python src/collectors/contest/linkareer/linkareer.py

필요 환경변수: 없음(공개 페이지)

출력: src/collectors/contest/linkareer/res/results_YYYY-MM-DD.json

비고: 목록 페이지가 첫 화면에 내려주는 SSR 데이터만 파싱한다(페이지네이션 파라미터는 미조사).
fetch_all()은 현재 fetch_today()와 동일 — 전체 페이지 수집은 후속 조사 필요(TODO).

기간 판정 및 상세 조회(2026-08-19 확장): 목록의 recruit_close_at으로 1차 판정해 이미 마감(expired)인
항목은 상세페이지를 조회하지 않고 바로 제외한다(불필요한 요청 방지). 마감되지 않은 항목만 상세페이지를
1건씩 추가로 요청해 recruitStartAt 등 부가 필드로 기간 판정을 갱신하고 부가 데이터를 채운다.

출력 데이터 구조 예시(필드별 의미 포함, 2026-08-20 추가 — 실제 데이터를 보지 않아도 구조 파악 가능):
{
  "source": "linkareer",                // 고정값 — 데이터 출처 식별자
  "activity_id": "343939",              // 링커리어 내부 공모전 ID
  "title": "...",                       // 공모전 제목
  "organization": "...",                // 주최기관명
  "detail_url": "https://...",          // 상세페이지 링크
  "view_count": 38,                     // 조회수
  "period_status": "ongoing",           // 기간 판정 결과(ongoing/upcoming/always_open/unknown/expired) — src/collectors/period.py 참고
  "period_start": "2026-08-19",         // 판정된 접수 시작일(ISO, recruitStartAt 기반)
  "period_end": "2026-09-14",           // 판정된 접수 마감일(ISO, recruitCloseAt 기반) — 오늘 이전이면 expired로 제외됨
  "period_basis": "end_date",           // 위 판정을 내린 근거
  "raw_period_text": null,              // 판정 근거가 된 원본 텍스트(이 소스는 항상 null)
  "categories": ["디자인/순수미술/공예"],  // (상세) 분야 목록(없으면 null)
  "targets": ["대상 제한 없음"],          // (상세) 응모대상 목록(없으면 null)
  "benefits": ["해외연수, 전시기회"],      // (상세) 시상/혜택 내역 목록(없으면 null)
  "regions": ["..."],                   // (상세) 지역 제한 목록(없으면 null)
  "recruit_scale": "0",                 // (상세) 모집규모(없으면 null)
  "homepage_url": "https://...",        // (상세) 주최기관 홈페이지(없으면 null)
  "manager_name": "...",                // (상세) 담당자명(없으면 null)
  "manager_email": "...",               // (상세) 담당자 이메일(없으면 null)
  "manager_phone": "...",               // (상세) 담당자 전화번호(없으면 null)
  "activity_start_at": "...",           // (상세) 대회 자체 시작일시(접수기간과 다름 — 대회/행사 진행 기간)
  "activity_end_at": "..."              // (상세) 대회 자체 종료일시
}
"""

import json
import os
import re
import sys

import httpx

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
from src.collectors import http as collector_http
from src.collectors.base import BaseCollector
from src.collectors.http import DEFAULT_HEADERS
from src.collectors.period import is_expired, judge_period, today_kst

LIST_URL = "https://linkareer.com/list/contest"
DETAIL_URL_TMPL = "https://linkareer.com/activity/{id}"

_ACTIVITIES_KEY_PREFIX = 'activities({"filterBy":{"activityTypeID":"3"'
_NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json"[^>]*>(.*?)</script>', re.S
)


class LinkareerCollector(BaseCollector):
    source = "linkareer"

    def _fetch_list_raw(self) -> str:
        resp = collector_http.get(LIST_URL, source=self.source, headers=DEFAULT_HEADERS)
        resp.raise_for_status()
        return resp.text

    @staticmethod
    def _parse_list(html: str) -> list[dict]:
        m = _NEXT_DATA_RE.search(html)
        if not m:
            raise RuntimeError("링커리어 __NEXT_DATA__ 파싱 실패 — 페이지 구조가 바뀌었을 수 있음")

        next_data = json.loads(m.group(1))
        apollo = next_data["props"]["pageProps"]["__APOLLO_STATE__"]

        activities_key = next(
            (k for k in apollo["ROOT_QUERY"] if k.startswith(_ACTIVITIES_KEY_PREFIX)),
            None,
        )
        if activities_key is None:
            raise RuntimeError("링커리어 공모전 목록 쿼리 키를 찾지 못함 — 페이지 구조가 바뀌었을 수 있음")

        nodes = apollo["ROOT_QUERY"][activities_key]["nodes"]

        items = []
        for node in nodes:
            activity = apollo.get(node.get("__ref", ""), {})
            activity_id = activity.get("id")
            period = judge_period(end=activity.get("recruitCloseAt"), today=today_kst())
            item = {
                "source": "linkareer",
                "activity_id": activity_id,
                "title": activity.get("title"),
                "organization": activity.get("organizationName"),
                "detail_url": f"https://linkareer.com/activity/{activity_id}" if activity_id else None,
                "view_count": activity.get("viewCount"),
            }
            item.update(period)
            items.append(item)
        return items

    def _fetch_list(self) -> list[dict]:
        return self._parse_list(self._fetch_list_raw())

    def _fetch_detail_raw(self, activity_id: str) -> str:
        url = DETAIL_URL_TMPL.format(id=activity_id)
        resp = collector_http.get(url, source=self.source, headers=DEFAULT_HEADERS)
        resp.raise_for_status()
        return resp.text

    @staticmethod
    def _parse_detail(html: str) -> dict:
        m = _NEXT_DATA_RE.search(html)
        if not m:
            return {}
        data = json.loads(m.group(1))
        activity = data["props"]["pageProps"]["data"]["activityData"]["activity"]

        categories = [c.get("name") for c in (activity.get("categories") or []) if c.get("name")]
        targets = [t.get("name") for t in (activity.get("targets") or []) if t.get("name")]
        benefits = [b.get("name") for b in (activity.get("benefits") or []) if b.get("name")]
        regions = [r.get("name") for r in (activity.get("regions") or []) if r.get("name")]

        period = judge_period(
            start=activity.get("recruitStartAt"),
            end=activity.get("recruitCloseAt"),
            today=today_kst(),
        )

        result = {
            "categories": categories or None,
            "targets": targets or None,
            "benefits": benefits or None,
            "regions": regions or None,
            "recruit_scale": activity.get("recruitScale") or None,
            "homepage_url": activity.get("homepageURL") or None,
            "manager_name": activity.get("managerName") or None,
            "manager_email": activity.get("managerEmail") or None,
            "manager_phone": activity.get("managerPhoneNumber") or None,
            "activity_start_at": activity.get("activityStartAt"),
            "activity_end_at": activity.get("activityEndAt"),
        }
        result.update(period)
        return result

    def _fetch_detail(self, activity_id: str) -> dict:
        """상세페이지에서 부가 필드를 가져온다. 실패해도 예외를 삼키고 빈 값을 반환한다(상세는 보강
        정보이지 필수 정보가 아님 — 목록 필드는 이미 확보돼 있음)."""
        try:
            html = self._fetch_detail_raw(activity_id)
            return self._parse_detail(html)
        except (httpx.HTTPError, KeyError, ValueError) as e:
            print(f"  [Linkareer] WARN: 상세 조회 실패({activity_id}): {e}")
            return {}

    def _fetch(self) -> list[dict]:
        items = self._fetch_list()
        # 목록 단계에서 이미 마감(expired)으로 판정된 항목은 상세 요청 자체를 생략한다(리소스 절약).
        alive = [item for item in items if not is_expired(item["period_status"])]
        for item in alive:
            item.update(self._fetch_detail(item["activity_id"]))
        return [item for item in alive if not is_expired(item["period_status"])]

    def fetch_today(self) -> list[dict]:
        """목록 페이지 첫 화면(SSR)에 담긴 항목 중 마감되지 않은 것만 상세 보강해 조회한다."""
        return self._fetch()

    def fetch_all(self) -> list[dict]:
        """TODO: 페이지네이션 미구현 — 현재는 fetch_today()와 동일하게 첫 화면만 반환."""
        return self._fetch()


if __name__ == "__main__":
    try:
        LinkareerCollector().run(mode="today")
    except Exception as e:
        print(f"[Linkareer] 실패: {e}")
