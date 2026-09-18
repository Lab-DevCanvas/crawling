"""
올콘 공모전 목록 수집

방식: https://www.all-con.co.kr/page/ajax.contest_list.php POST 호출(목록 테이블이 JS로 채워지므로
      화면이 실제로 쓰는 ajax 엔드포인트를 직접 호출)
      + 상세페이지(https://www.all-con.co.kr/view/contest/{id}) HTML 파싱(2026-08-19 추가)
추출 필드(목록): 공모전 제목, 분야, 진행상태(마감 D-day 포함), 조회수, 상세 URL
추출 필드(상세, 신규): 접수기간(정확한 시작/종료일), 주최, 주관, 후원/협찬, 응모대상, 시상내역
(상세페이지는 `<th class='title_X'>라벨</th><td class='desc_X'>값</td>` 형태로 항목이 나열돼 있어,
이 패턴에 맞는 항목을 전부 일반적으로 파싱한다 — 새 라벨이 추가돼도 코드 수정 없이 자동으로 수집됨)

실행법:
    cd Project/crawling
    pip install -r requirements.txt
    python src/collectors/contest/allcon/allcon.py

필요 환경변수: 없음(공개 엔드포인트)

출력: src/collectors/contest/allcon/res/results_YYYY-MM-DD.json

비고: 응답에 totalPage/totalCount가 있으나, 이 엔드포인트가 광고 슬롯(ad_code='BOT') 조인 쿼리를 쓰는
것으로 보여 페이지를 늘려도 실제 항목이 선형으로 늘어나는지 검증되지 않았다(추가 조사 필요).
fetch_all()은 현재 fetch_today()와 동일 — 안전하게 검증된 1페이지만 반환(TODO: 페이지네이션 검증 후 확장).

기간 판정 및 상세 조회(2026-08-19 확장): 목록의 status 텍스트("접수중"/"접수예정"/"마감" 등)로 1차
판정해 이미 마감으로 보이는 항목은 상세페이지를 조회하지 않고 바로 제외한다. 마감이 아닌 항목만 상세
페이지를 1건씩 추가로 요청해 정확한 접수기간(title_date)으로 기간 판정을 갱신한다.

출력 데이터 구조 예시(필드별 의미 포함, 2026-08-20 추가 — 실제 데이터를 보지 않아도 구조 파악 가능):
{
  "source": "allcon",                   // 고정값 — 데이터 출처 식별자
  "contest_id": "541185",               // 올콘 내부 공모전 ID(cl_srl)
  "title": "...",                       // 공모전 제목
  "category": "과학·공학·학술",           // 분야
  "status": "접수중D-98",                 // 목록 화면의 진행상태 원문(D-day 포함, 참고용 원문 — 정확한 날짜는 period_* 필드 사용)
  "view_count": "1691",                 // 조회수
  "detail_url": "https://...",          // 상세페이지 링크
  "period_status": "ongoing",           // 기간 판정 결과(ongoing/upcoming/always_open/unknown/expired) — src/collectors/period.py 참고
  "period_start": "2026-08-11",         // 판정된 접수 시작일(ISO, 상세페이지 접수기간 기반)
  "period_end": "2026-11-25",           // 판정된 접수 마감일(ISO) — 오늘 이전이면 expired로 제외됨
  "period_basis": "end_date",           // 위 판정을 내린 근거
  "raw_period_text": "26.08.11 ~ 26.11.25",  // 판정 근거가 된 상세페이지 원문 텍스트
  "host": "...",                        // (상세) 주최 기관(들)
  "organizer": "...",                   // (상세) 주관 기관
  "sponsor": "...",                     // (상세) 후원/협찬 기관(없으면 null)
  "target": "제한없음",                   // (상세) 응모대상
  "award": "총 상금 1,300만원(11개 팀 선발)", // (상세) 시상내역 원문
  "extra_fields": {"...": "..."}        // (상세, 선택) 위 5개 이름표 외에 상세페이지가 추가로 제공하는 라벨-값 쌍 전부(사이트가 새 항목을 추가해도 코드 수정 없이 자동 수집됨). 추가 항목이 없으면 이 키 자체가 생략됨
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
from src.collectors.period import PeriodStatus, is_expired, judge_period, today_kst

AJAX_URL = "https://www.all-con.co.kr/page/ajax.contest_list.php"
DETAIL_URL_TMPL = "https://www.all-con.co.kr/view/contest/{id}"
# 목록이 AJAX 엔드포인트라 공통 브라우저 헤더에 XHR 표시를 더한다.
HEADERS = {**DEFAULT_HEADERS, "X-Requested-With": "XMLHttpRequest"}


def _strip_tags(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html or "").strip()


def _judge_from_status_text(status: str) -> dict:
    """목록의 status 텍스트("접수중D-99"/"접수예정D-49"/"마감" 등)로 1차 기간 판정을 만든다.
    정확한 날짜가 아니라 대략적인 상태 문구이므로, 상세페이지 조회 전 "명백히 마감"만 걸러내는 용도다."""
    if "마감" in status or "종료" in status:
        return {
            "period_status": PeriodStatus.EXPIRED,
            "period_start": None,
            "period_end": None,
            "period_basis": "list_status_text",
            "raw_period_text": status,
        }
    # "접수중"/"접수예정"은 정확한 날짜를 모르므로 unknown으로 두고, 상세페이지에서 확정한다.
    return {
        "period_status": PeriodStatus.UNKNOWN,
        "period_start": None,
        "period_end": None,
        "period_basis": "list_status_text",
        "raw_period_text": status,
    }


class AllconCollector(BaseCollector):
    source = "allcon"

    def _fetch_list_raw(self, data_rows: int = 15) -> str:
        payload = {
            "t": "1",
            "currentPage": "1",
            "dataRows": str(data_rows),
            "sortname": "cl_order",
            "sortorder": "asc",
        }
        # all-con.co.kr는 서버가 중간(intermediate) 인증서를 전송하지 않아 기본 인증서 검증이 실패한다
        # (브라우저/curl은 AIA로 보완하지만 httpx/OpenSSL은 안 함 — 서버 측 TLS 설정 문제, 우리 코드 문제 아님).
        # 다른 정부기관 사이트와 달리 이 한 곳만 검증을 끈다.
        resp = collector_http.post(AJAX_URL, source=self.source, data=payload, headers=HEADERS, verify=False)
        resp.raise_for_status()
        return resp.text

    @staticmethod
    def _parse_list(raw_json: str) -> list[dict]:
        data = json.loads(raw_json)

        items = []
        for row in data.get("rows", []):
            title_html = row.get("cl_title", "")
            link_match = re.search(r"href='([^']+)'", title_html)
            detail_url = f"https://www.all-con.co.kr{link_match.group(1)}" if link_match else None
            status = _strip_tags(row.get("cl_status", ""))

            item = {
                "source": "allcon",
                "contest_id": row.get("cl_srl"),
                "title": _strip_tags(title_html),
                "category": _strip_tags(row.get("cl_cate", "")),
                "status": status,
                "view_count": row.get("cl_view"),
                "detail_url": detail_url,
            }
            item.update(_judge_from_status_text(status))
            items.append(item)
        return items

    def _fetch_list(self, data_rows: int = 15) -> list[dict]:
        return self._parse_list(self._fetch_list_raw(data_rows=data_rows))

    def _fetch_detail_raw(self, contest_id: str) -> str:
        url = DETAIL_URL_TMPL.format(id=contest_id)
        resp = collector_http.get(url, source=self.source, headers=HEADERS, verify=False, follow_redirects=True)
        resp.raise_for_status()
        return resp.text

    @staticmethod
    def _parse_detail(html: str) -> dict:
        """상세페이지의 `<th class='title_X'>라벨</th><td class='desc_X'>값</td>` 패턴을 전부 파싱한다."""
        soup = BeautifulSoup(html, "html.parser")
        fields: dict[str, str] = {}
        for th in soup.find_all("th", class_=re.compile(r"^title_")):
            # get_attribute_list()는 class처럼 다중값 속성이든 아니든 항상 list[str]로 반환한다
            # (th.get("class", ...)는 반환 타입이 str|list|None으로 갈려 인덱싱이 안전하지 않음).
            class_names = th.get_attribute_list("class") or ["title_"]
            key = class_names[0][len("title_"):]
            td = th.find_next_sibling("td")
            if td is not None:
                fields[key] = td.get_text(strip=True)

        date_text = fields.pop("date", None)  # "접수기간" → title_date/desc_date
        start, end = None, None
        if date_text:
            parts = date_text.split("~")
            if len(parts) == 2:
                start, end = parts[0].strip(), parts[1].strip()
        period = judge_period(start=start, end=end, today=today_kst(), raw_period_text=date_text)

        result: dict[str, object] = {
            "host": fields.pop("host", None),
            "organizer": fields.pop("organizer", None),
            "sponsor": fields.pop("sponsor", None),
            "target": fields.pop("target", None),
            "award": fields.pop("award", None),
        }
        # 위에서 이름 붙이지 않은 나머지 title_X/desc_X 쌍도 라벨 그대로 보존(사이트가 항목을 추가해도
        # 코드 수정 없이 자동으로 함께 수집됨).
        if fields:
            result["extra_fields"] = fields
        result.update(period)
        return result

    def _fetch_detail(self, contest_id: str) -> dict:
        """실패해도 예외를 삼키고 빈 값을 반환한다(상세는 보강 정보 — 목록 필드는 이미 확보돼 있음)."""
        try:
            html = self._fetch_detail_raw(contest_id)
        except httpx.HTTPError as e:
            print(f"  [Allcon] WARN: 상세 조회 실패({contest_id}): {e}")
            return {}
        return self._parse_detail(html)

    def _fetch(self, data_rows: int = 15) -> list[dict]:
        items = self._fetch_list(data_rows=data_rows)
        # 목록 상태 텍스트로 명백히 마감인 것만 먼저 걸러내 상세 요청을 아낀다.
        alive = [item for item in items if not is_expired(item["period_status"])]
        for item in alive:
            item.update(self._fetch_detail(item["contest_id"]))
        return [item for item in alive if not is_expired(item["period_status"])]

    def fetch_today(self) -> list[dict]:
        """목록 1페이지(검증된 기본값 15건) 중 마감되지 않은 항목만 상세 보강해 조회한다."""
        return self._fetch(data_rows=15)

    def fetch_all(self) -> list[dict]:
        """TODO: 페이지네이션 동작 미검증 — 현재는 fetch_today()와 동일하게 1페이지만 반환."""
        return self._fetch(data_rows=15)


if __name__ == "__main__":
    try:
        AllconCollector().run(mode="today")
    except Exception as e:
        print(f"[Allcon] 실패: {e}")
