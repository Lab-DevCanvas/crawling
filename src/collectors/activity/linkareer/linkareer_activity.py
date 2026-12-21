"""
링커리어 대외활동/교육/동아리 목록 수집 (공모전 제외 — 원 요청 항목 ①)

방식: https://linkareer.com/list/{activity|education|club} 정적 SSR 데이터(__NEXT_DATA__ 내
Apollo 캐시) 파싱 + 상세페이지(https://linkareer.com/activity/{id})의 __NEXT_DATA__ 파싱.
기존 `src/collectors/contest/linkareer/linkareer.py`(공모전, activityTypeID=3)와 같은 사이트·같은
파싱 패턴이며, 싣는 활동의 유형(`activityTypeID`)만 다르다:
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

상세 HTML에 텍스트가 없으면 본문 이미지 주소를 body_image_urls에 보존한다.

실행법:
    cd <저장소 루트>
    pip install -r requirements.txt
    python -m src.collectors.activity.linkareer

필요 환경변수: 없음(공개 페이지)

출력: 수집 결과는 호출자(`src/core/services/collection/crawl_runner.py`)가 MongoDB에 적재한다.
      `COLLECTOR_SAVE_LOCAL_JSON=1`일 때만 디버그용으로
      src/collectors/activity/linkareer/res/results_YYYY-MM-DD.json에도 남긴다(커밋하지 않는다).

비고: 목록은 최신순으로 한 쪽에 20건이다. 정기 회차는 첫 쪽을 모두 읽고, 처음 보는 공고가 있는 동안만
다음 쪽으로 넘긴다(상한 `MAX_PAGES`). `fetch_all()`은 목록이 끝날 때까지 넘기며 저장돼 있지 않은
공고만 돌려준다.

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

import time

import httpx
from bs4 import BeautifulSoup

from src.collectors import http as collector_http
from src.collectors.base import BaseCollector
from src.collectors.contest.detail_text import body_fields
from src.collectors.http import DEFAULT_HEADERS, describe_error, request_policy
from src.collectors.linkareer_detail import parse_activity
from src.collectors.linkareer_list import list_url, listed_activities
from src.collectors.outcome import CollectorContext
from src.collectors.period import is_expired, judge_period, today_kst
from src.shared.errors.collection import FailureKind

DETAIL_URL_TMPL = "https://linkareer.com/activity/{id}"

#: 목록을 읽다가 날 수 있는 오류. 연결 오류와 구조가 달라진 오류를 함께 잡는다.
_LIST_ERRORS = (httpx.HTTPError, RuntimeError, KeyError, ValueError)

#: 하위 카테고리이자 목록 주소의 이름. 유형 번호는 `src/collectors/linkareer_list.py`가 안다.
SUB_CATEGORIES = ("activity", "education", "club")

#: 정기 회차가 목록 하나에서 넘기는 쪽의 상한. 회차 사이에 올라온 공고가 한 쪽(20건)을 넘어도 놓치지
#: 않되, 처음 보는 공고가 계속 나와도 한 회차가 끝없이 길어지지 않게 한다.
MAX_PAGES = 5
#: 전체 조회(`fetch_all()`)의 상한. 모집 중인 공고만 나오는 목록이라 여기에 닿기 전에 끝난다.
MAX_PAGES_ALL = 100


class LinkareerActivityCollector(BaseCollector):
    source = "linkareer_activity"
    fetches_detail = True
    uses_collection_context = True

    def __init__(self) -> None:
        self._known_ids: frozenset[str] = frozenset()

    def prepare(self, context: CollectorContext) -> None:
        """이미 저장된 활동 번호를 받는다. 새 공고가 없는 쪽에서 넘기기를 멈추는 데 쓴다."""
        self._known_ids = frozenset(context.last_collected)

    def _fetch_list_raw(self, slug: str, page: int = 1) -> str:
        resp = collector_http.get(list_url(slug, page), source=self.source, headers=DEFAULT_HEADERS)
        resp.raise_for_status()
        return resp.text

    def _parse_list(self, html: str, sub_category: str, page: int = 1) -> list[dict]:
        """목록 HTML을 항목으로 바꾸는 순수 함수 — 네트워크 호출 없음."""
        items = []
        for activity in listed_activities(html, sub_category, page):
            activity_id = activity.get("id")
            period = judge_period(end=activity.get("recruitCloseAt"), today=today_kst())
            item = {
                "source": self.source,
                "sub_category": sub_category,
                "activity_id": activity_id,
                "title": activity.get("title"),
                "organization": activity.get("organizationName"),
                "detail_url": DETAIL_URL_TMPL.format(id=activity_id) if activity_id else None,
                "view_count": activity.get("viewCount"),
            }
            item.update(period)
            items.append(item)
        return items

    def _fetch_list(self, sub_category: str, page: int = 1) -> list[dict]:
        return self._parse_list(self._fetch_list_raw(sub_category, page), sub_category, page)

    def _walk_list(self, sub_category: str, *, everything: bool) -> list[dict]:
        """목록 하나를 앞쪽부터 넘기며 모은다.

        첫 쪽은 이미 아는 공고까지 모두 돌려준다(내용이 바뀌었을 수 있다). 그 뒤의 쪽에서는 처음
        보는 공고만 더하고, 처음 보는 공고가 없는 쪽을 만나면 멈춘다. 전체 조회는 목록이 끝날 때까지
        넘긴다.
        """
        items = {str(one["activity_id"]): one for one in self._fetch_list(sub_category)}
        if not items:
            raise RuntimeError(f"링커리어({sub_category}) 목록이 비어 있음")
        fresh = [key for key in items if key not in self._known_ids]
        for page in range(2, (MAX_PAGES_ALL if everything else MAX_PAGES) + 1):
            if not fresh and not everything:
                break
            time.sleep(request_policy(self.source).interval_seconds)
            try:
                rows = {
                    str(one["activity_id"]): one for one in self._fetch_list(sub_category, page)
                }
            except _LIST_ERRORS as error:
                # 앞쪽에서 얻은 공고는 살린다. 받지 못한 쪽은 실패로 남긴다.
                self._record_list_failure(f"list:{sub_category}:{page}", error)
                break
            fresh = [key for key in rows if key not in self._known_ids and key not in items]
            items.update({key: rows[key] for key in fresh})
            if not rows:
                break
        return list(items.values())

    def _record_list_failure(self, native_id: str, error: Exception) -> None:
        """목록을 읽지 못한 사실을 남긴다.

        연결 문제는 다음 회차에 나을 수 있다. 구조가 달라진 것은 고칠 때까지 매 회차 그 목록이
        빠지므로 데이터 품질 문제로 알린다.
        """
        broken = not isinstance(error, httpx.HTTPError)
        reason = describe_error(error)
        self.details.record_failure(
            native_id, FailureKind.PERMANENT if broken else FailureKind.TRANSIENT, reason
        )
        if broken:
            self.details.note(f"목록을 읽지 못해 통째로 빠졌다({native_id}): {reason}")

    def _fetch_detail_raw(self, activity_id: str) -> str:
        url = DETAIL_URL_TMPL.format(id=activity_id)
        return collector_http.get_detail(url, source=self.source, headers=DEFAULT_HEADERS).text

    def _parse_detail(self, html: str, activity_id: str) -> dict:
        """상세 HTML을 부가 필드로 바꾼다. 구조가 기대와 다르면 예외를 던진다(순수 함수)."""
        activity = parse_activity(html, activity_id)
        period = judge_period(
            start=activity.get("recruitStartAt"),
            end=activity.get("recruitCloseAt"),
            today=today_kst(),
        )
        # 본문을 **같은 응답에서** 꺼낸다 — 상세 요청은 이미 하고 있었고, 꺼내지 않아
        # 저장되지 않을 뿐이었다. 그 탓에 통합 문서의 `summary`가 설명 대신 기관명을 담았다.
        raw_body = activity.get("detailText") or ""
        result = {
            **body_fields(BeautifulSoup(raw_body, "html.parser")),
            "categories": activity["categories"] or None,
            "targets": activity["targets"] or None,
            "benefits": activity["benefits"] or None,
            "regions": activity["regions"] or None,
            "homepage_url": activity.get("homepageURL") or None,
            "manager_name": activity.get("managerName") or None,
            "manager_email": activity.get("managerEmail") or None,
            "manager_phone": activity.get("managerPhoneNumber") or None,
        }
        result.update(period)
        return result

    def _fetch_detail(self, item: dict) -> dict:
        activity_id = item["activity_id"]
        return self._parse_detail(self._fetch_detail_raw(activity_id), activity_id)

    def _fetch(self, *, everything: bool = False) -> list[dict]:
        all_items: list[dict] = []
        for sub_category in SUB_CATEGORIES:
            try:
                items = self._walk_list(sub_category, everything=everything)
            except _LIST_ERRORS as error:
                # 한 하위 목록이 실패해도 나머지 목록은 계속 수집한다. 대신 이번 회차의 실패로
                # 남겨, 목록이 통째로 빠진 회차가 성공으로 보이지 않게 한다.
                self._record_list_failure(f"list:{sub_category}", error)
                continue
            alive = [item for item in items if not is_expired(item["period_status"])]
            if everything:
                alive = [one for one in alive if str(one["activity_id"]) not in self._known_ids]
            complete = self.details.enrich(
                alive, lambda i: str(i["activity_id"]), self._fetch_detail
            )
            all_items.extend(item for item in complete if not is_expired(item["period_status"]))
        return all_items

    def fetch_today(self) -> list[dict]:
        """세 목록의 첫 쪽과, 그 뒤에 이어지는 처음 보는 공고를 조회해 마감되지 않은 것만 반환한다."""
        return self._fetch()

    def fetch_all(self) -> list[dict]:
        """세 목록을 끝까지 넘겨 저장돼 있지 않은 공고만 반환한다(빠진 기간을 메우는 용도)."""
        return self._fetch(everything=True)
