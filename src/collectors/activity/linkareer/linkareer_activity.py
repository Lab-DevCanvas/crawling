"""
링커리어 대외활동/교육/동아리 목록 수집 (공모전 제외 — 원 요청 항목 ①)

방식: https://linkareer.com/list/{activity|education|club} 정적 SSR 데이터(__NEXT_DATA__ 내
Apollo 캐시) 파싱 + 상세페이지(https://linkareer.com/activity/{id})의 __NEXT_DATA__ 파싱.
기존 `src/collectors/contest/linkareer/linkareer.py`(공모전, activityTypeID=3)와 같은 사이트·같은
파싱 패턴이며, `activityTypeID` 쿼리 필터만 다르다:
    activityTypeID=1 → /list/activity  (대외활동)
    activityTypeID=2 → /list/club      (동아리)
    activityTypeID=6 → /list/education (교육)
세 목록을 한 collector가 순회하며 각 아이템에 sub_category(activity/education/club)를 태그로
남긴다 — 파싱 패턴이 동일한 세 목록을 폴더 3개로 쪼개면 코드만 중복되므로 하나로 묶었다.

source는 기존 공모전 collector(source="linkareer")와 겹치지 않도록 "linkareer_activity"로 구분한다
(같은 사이트라도 도메인이 다른 별도 raw 컬렉션으로 취급 — docs/mongodb-schema.md 참고).

추출 필드(목록): 제목, 주최기관, 상세 URL, 조회수, 하위 카테고리(sub_category)
추출 필드(상세): 접수시작일, 대회 시작/종료일 등 — 기존 linkareer.py의 _fetch_detail()과 동일한
__NEXT_DATA__ 구조(활동 유형이 달라도 Activity 상세 스키마는 공통).

실행법:
    cd <저장소 루트>
    pip install -r requirements.txt
    python -m src.collectors.activity.linkareer

필요 환경변수: 없음(공개 페이지)

출력: 수집 결과는 호출자(`src/core/services/collection/crawl_runner.py`)가 MongoDB에 적재한다.
      `COLLECTOR_SAVE_LOCAL_JSON=1`일 때만 디버그용으로
      src/collectors/activity/linkareer/res/results_YYYY-MM-DD.json에도 남긴다(커밋하지 않는다).

비고: 각 목록 페이지 첫 화면(SSR)에 담긴 항목만 조회한다(페이지네이션 파라미터는 미조사, 기존
linkareer.py와 동일한 제약). fetch_all()은 fetch_today()와 동일 — TODO: 페이지네이션 확장 여지.

출력 데이터 구조 예시(필드별 의미 포함):
{
  "source": "linkareer_activity",        // 고정값 — 공모전 collector(source="linkareer")와 구분되는 별도 출처 식별자
  "sub_category": "activity",             // "activity"(대외활동) | "education"(교육) | "club"(동아리)
  "activity_id": "345069",                // 링커리어 내부 활동 ID
  "title": "...",                         // 활동/프로그램 제목
  "organization": "...",                  // 주최기관명
  "detail_url": "https://...",            // 상세페이지 링크
  "view_count": 714,                      // 조회수
  "period_status": "ongoing",             // 기간 판정 결과 — src/collectors/period.py 참고
  "period_start": null,
  "period_end": "2026-09-14",
  "period_basis": "end_date",
  "raw_period_text": null,                // 판정 근거가 된 원본 텍스트(이 소스는 항상 null)
  "categories": null,                     // (상세) 분야 목록(없으면 null)
  "targets": null,                        // (상세) 응모대상 목록(없으면 null)
  "benefits": null,                       // (상세) 혜택 내역 목록(없으면 null)
  "regions": null,                        // (상세) 지역 제한 목록(없으면 null)
  "homepage_url": null,                   // (상세) 주최기관 홈페이지
  "manager_name": null,                   // (상세) 담당자명
  "manager_email": null,                  // (상세) 담당자 이메일
  "manager_phone": null                   // (상세) 담당자 전화번호
}
"""

import json
import re

import httpx

from src.collectors import http as collector_http
from src.collectors.base import BaseCollector
from src.collectors.http import DEFAULT_HEADERS
from src.collectors.period import is_expired, judge_period, today_kst

DETAIL_URL_TMPL = "https://linkareer.com/activity/{id}"

# sub_category → (목록 페이지 slug, activityTypeID) — 실제 목록 페이지에서 확인한 값.
LIST_TARGETS = {
    "activity": "activity",
    "education": "education",
    "club": "club",
}

_NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json"[^>]*>(.*?)</script>', re.S
)


class LinkareerActivityCollector(BaseCollector):
    source = "linkareer_activity"

    def _fetch_list_raw(self, slug: str) -> str:
        url = f"https://linkareer.com/list/{slug}"
        resp = collector_http.get(url, source=self.source, headers=DEFAULT_HEADERS)
        resp.raise_for_status()
        return resp.text

    def _parse_list(self, html: str, sub_category: str, slug: str) -> list[dict]:
        """__NEXT_DATA__ 파싱만 하는 순수 함수 — 네트워크 호출 없음."""
        m = _NEXT_DATA_RE.search(html)
        if not m:
            raise RuntimeError(
                f"링커리어({slug}) __NEXT_DATA__ 파싱 실패 — 페이지 구조가 바뀌었을 수 있음"
            )

        next_data = json.loads(m.group(1))
        apollo = next_data["props"]["pageProps"]["__APOLLO_STATE__"]

        # activityTypeID가 filterBy의 첫 키로 오는 쿼리를 찾는다(사이트/공모전 collector와 동일 방식,
        # education 목록은 filterBy에 필드가 더 많지만 activityTypeID가 여전히 첫 키로 옴).
        activities_key = next(
            (
                k
                for k in apollo["ROOT_QUERY"]
                if k.startswith('activities({"filterBy":{"activityTypeID":')
            ),
            None,
        )
        if activities_key is None:
            raise RuntimeError(
                f"링커리어({slug}) 목록 쿼리 키를 찾지 못함 — 페이지 구조가 바뀌었을 수 있음"
            )

        nodes = apollo["ROOT_QUERY"][activities_key]["nodes"]

        items = []
        for node in nodes:
            activity = apollo.get(node.get("__ref", ""), {})
            activity_id = activity.get("id")
            period = judge_period(end=activity.get("recruitCloseAt"), today=today_kst())
            item = {
                "source": self.source,
                "sub_category": sub_category,
                "activity_id": activity_id,
                "title": activity.get("title"),
                "organization": activity.get("organizationName"),
                "detail_url": f"https://linkareer.com/activity/{activity_id}"
                if activity_id
                else None,
                "view_count": activity.get("viewCount"),
            }
            item.update(period)
            items.append(item)
        return items

    def _fetch_list(self, sub_category: str, slug: str) -> list[dict]:
        return self._parse_list(self._fetch_list_raw(slug), sub_category, slug)

    def _fetch_detail_raw(self, activity_id: str) -> str | None:
        url = DETAIL_URL_TMPL.format(id=activity_id)
        try:
            resp = collector_http.get(url, source=self.source, headers=DEFAULT_HEADERS)
            resp.raise_for_status()
            return resp.text
        except httpx.HTTPError as e:
            print(f"  [LinkareerActivity] WARN: 상세 조회 실패({activity_id}): {e}")
            return None

    def _parse_detail(self, html: str) -> dict:
        """상세페이지 __NEXT_DATA__ 파싱만 하는 순수 함수 — 네트워크 호출 없음. 파싱 실패해도 예외를
        삼키고 빈 값을 반환한다(상세는 보강 정보 — 목록 필드는 이미 확보돼 있음). 기존
        `src/collectors/contest/linkareer/linkareer.py`의 동일 로직과 같다(같은 사이트, 같은
        Activity 상세 스키마)."""
        try:
            m = _NEXT_DATA_RE.search(html)
            if not m:
                return {}
            data = json.loads(m.group(1))
            activity = data["props"]["pageProps"]["data"]["activityData"]["activity"]
        except (KeyError, ValueError) as e:
            print(f"  [LinkareerActivity] WARN: 상세 파싱 실패: {e}")
            return {}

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
            "homepage_url": activity.get("homepageURL") or None,
            "manager_name": activity.get("managerName") or None,
            "manager_email": activity.get("managerEmail") or None,
            "manager_phone": activity.get("managerPhoneNumber") or None,
        }
        result.update(period)
        return result

    def _fetch_detail(self, activity_id: str) -> dict:
        html = self._fetch_detail_raw(activity_id)
        return self._parse_detail(html) if html is not None else {}

    def _fetch(self) -> list[dict]:
        all_items: list[dict] = []
        for sub_category, slug in LIST_TARGETS.items():
            try:
                items = self._fetch_list(sub_category, slug)
            except (httpx.HTTPError, RuntimeError, KeyError, ValueError) as e:
                # 한 하위 목록이 실패해도 나머지 목록은 계속 수집한다(공모전 collector에는 없는 패턴 —
                # 여기는 목록이 3개라 부분 실패를 허용해야 전체가 죽지 않는다).
                print(f"  [LinkareerActivity] WARN: '{sub_category}' 목록 조회 실패: {e}")
                continue
            alive = [item for item in items if not is_expired(item["period_status"])]
            for item in alive:
                item.update(self._fetch_detail(item["activity_id"]))
            all_items.extend(item for item in alive if not is_expired(item["period_status"]))
        return all_items

    def fetch_today(self) -> list[dict]:
        """activity/education/club 3개 목록의 첫 화면(SSR)을 모두 조회해 마감되지 않은 항목만 반환."""
        return self._fetch()

    def fetch_all(self) -> list[dict]:
        """TODO: 페이지네이션 미구현 — 현재는 fetch_today()와 동일하게 각 목록의 첫 화면만 반환."""
        return self._fetch()
