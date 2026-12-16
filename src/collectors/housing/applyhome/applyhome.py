"""
청약홈 APT 분양·임대 공고 목록 수집

방식: https://www.applyhome.co.kr/ai/aia/selectAPTLttotPblancListView.do 서버 렌더링 HTML 표 파싱
      (목록 1개, 행마다 `data-pbno` 공고번호가 붙어 있다)
추출 필드: 공고번호, 지역, 주택구분(민영/국민), 분양·임대 구분, 주택명, 시공사, 문의처,
      모집공고일, 청약기간, 당첨자발표일, 기간 판정 메타데이터

실행법:
    cd <저장소 루트>
    pip install -r requirements.txt
    python -m src.collectors.housing.applyhome

필요 환경변수: 없음(공개 페이지)

출력: MongoDB(raw_applyhome + common_activities, src/core/services/collection/crawl_runner.py 경유).
      로컬 확인용 JSON은 COLLECTOR_SAVE_LOCAL_JSON=1일 때만
      src/collectors/housing/applyhome/res/results_YYYY-MM-DD.json에 추가로 남는다(커밋하지 않는다).

비고:
- **상세 페이지는 조회하지 않는다.** 필요한 필드(분양·임대 구분, 청약기간, 당첨자발표일 등)는
  목록 행에 모두 들어 있어 목록만으로 충분하다.
- 목록의 주택명 링크는 `href="#b"`이고 실제 이동은 외부 스크립트가 처리한다. 그 스크립트가 여는
  상세 화면은 주택관리번호(`data-hmno`)와 공고번호(`data-pbno`)를 받는 GET 주소로도 열리므로
  `detail_url`은 두 번호로 만든다(`DETAIL_URL`). 번호가 없으면 만들지 않는다.
- 이 목록은 마감된 과거 공고까지 날짜 역순으로 모두 담는 게시판이다(저장 시점에 29쪽). 그래서
  청약기간 원문을 파싱해 오늘(KST) 기준으로 판정하고 이미 끝난(expired) 공고는 저장에서 제외한다.
- `fetch_all()`은 쪽을 넘기며 "그 쪽의 공고가 전부 마감"인 쪽을 만나면 멈춘다 — 목록이 모집공고일
  역순이라 그 뒤는 더 오래된 공고뿐이다. `fetch_today()`는 첫 쪽만 본다.

출력 데이터 구조 예시:
{
  "source": "applyhome",
  "pblanc_no": "2026000498",          // 행의 data-pbno — 사이트가 공고에 부여한 번호(dedup 키)
  "region": "충남",                    // 지역
  "house_kind": "민영",                // 주택구분 원문(민영/국민) — 어휘 매핑은 정제 단계의 몫
  "supply_type": "분양주택",            // 분양/임대 구분 원문
  "title": "천안 아이파크 시티 2단지(2회차)",
  "constructor": "아이파크현대산업개발 주식회사",
  "contact": "1551-6013",             // 문의처(표시용 ☎ 기호는 떼고 번호만)
  "notice_date": "2026-10-02",        // 모집공고일 원문
  "application_period": "2026-10-12 ~ 2026-10-14",  // 청약기간 원문
  "winner_announce_date": "2026-10-20",             // 당첨자발표 원문
  "detail_url": "https://www.applyhome.co.kr/ai/aia/selectAPTLttotPblancDetail.do?...",  // 위 비고 참고
  "period_status": "ongoing",         // 청약기간 판정 결과(expired는 저장 제외)
  "period_start": "2026-10-12",
  "period_end": "2026-10-14",
  "period_basis": "end_date",
  "raw_period_text": "2026-10-12 ~ 2026-10-14"
}
"""

from __future__ import annotations

from bs4 import BeautifulSoup, Tag

from src.collectors import http as collector_http
from src.collectors.base import BaseCollector
from src.collectors.http import DEFAULT_HEADERS
from src.collectors.period import is_expired, judge_period, parse_period_range_text, today_kst

LIST_URL = "https://www.applyhome.co.kr/ai/aia/selectAPTLttotPblancListView.do"
DETAIL_URL = (
    "https://www.applyhome.co.kr/ai/aia/selectAPTLttotPblancDetail.do"
    "?houseManageNo={house_no}&pblancNo={pblanc_no}"
)

# 쪽 넘김 루프의 안전장치 — 목록이 모집공고일 역순이라 정상적으로는 첫 몇 쪽에서 멈춘다.
# 정렬이 바뀌거나 마감 판정이 실패해도 게시판 전체를 무한정 긁지 않도록 상한을 둔다.
_MAX_PAGES = 10

# 데이터 행에서 셀 순서로 읽는 필드 — 표 헤더가 고정이라 위치로 집는다.
_CELL_FIELDS = (
    (0, "region"),
    (1, "house_kind"),
    (2, "supply_type"),
    (4, "constructor"),
    (6, "notice_date"),
    (7, "application_period"),
    (8, "winner_announce_date"),
)
_MIN_CELLS = 9


class ApplyhomeCollector(BaseCollector):
    source = "applyhome"
    fetches_detail = False

    def _fetch_list_raw(self, page_index: int) -> str:
        resp = collector_http.get(
            LIST_URL,
            source=self.source,
            params={"pageIndex": page_index},
            headers=DEFAULT_HEADERS,
        )
        resp.raise_for_status()
        return resp.text

    @staticmethod
    def _parse_list(html: str) -> list[dict]:
        """목록 HTML 한 쪽을 파싱한다. 마감 여부로 걸러내지 않는다 — 쪽 넘김을 멈출 시점을
        판단하려면 호출부가 "이 쪽에 마감 아닌 공고가 있었는가"를 알아야 하기 때문이다."""
        soup = BeautifulSoup(html, "html.parser")
        rows = soup.select("tr[data-pbno]")
        if not rows:
            raise RuntimeError(
                "청약홈 분양정보 행(tr[data-pbno])을 찾지 못함 — 페이지 구조가 바뀌었을 수 있음"
            )

        today = today_kst()
        items = []
        for row in rows:
            cells = row.find_all("td")
            if len(cells) < _MIN_CELLS:
                continue  # 공고 행이 아닌 안내 행(검색 결과 없음 등)

            item: dict = {"source": "applyhome", "pblanc_no": row.get("data-pbno")}
            for index, field in _CELL_FIELDS:
                item[field] = cells[index].get_text(" ", strip=True) or None

            item["title"] = _row_title(row, cells[3])
            item["contact"] = _contact(cells[5])
            item["detail_url"] = detail_url(row.get("data-pbno"), row.get("data-hmno"))

            start, end = parse_period_range_text(item["application_period"])
            item.update(
                judge_period(
                    start=start,
                    end=end,
                    today=today,
                    raw_period_text=item["application_period"],
                )
            )
            items.append(item)
        return items

    def _fetch_pages(self, max_pages: int) -> list[dict]:
        """첫 쪽부터 최대 `max_pages`쪽까지 읽고, 마감되지 않은 공고만 모아 반환한다."""
        collected: list[dict] = []
        for page_index in range(1, max_pages + 1):
            parsed = self._parse_list(self._fetch_list_raw(page_index))
            alive = [item for item in parsed if not is_expired(str(item["period_status"]))]
            collected.extend(alive)
            if not alive:
                break  # 이 쪽이 전부 마감 — 뒤쪽은 더 오래된 공고뿐이다
        return collected

    def fetch_today(self) -> list[dict]:
        """목록 첫 쪽에서 마감되지 않은 공고를 조회한다(새 공고가 맨 위에 쌓이는 순서)."""
        return self._fetch_pages(max_pages=1)

    def fetch_all(self) -> list[dict]:
        """마감 공고만 나오는 쪽을 만날 때까지 쪽을 넘기며 조회한다(상한 `_MAX_PAGES`쪽)."""
        return self._fetch_pages(max_pages=_MAX_PAGES)


def detail_url(pblanc_no: object, house_no: object = None) -> str | None:
    """공고 하나를 여는 주소. 주택관리번호를 모르면 공고번호와 같은 값으로 본다 — 목록에서 두
    번호는 같은 값이다."""
    number = str(pblanc_no or "").strip()
    if not number:
        return None
    return DETAIL_URL.format(house_no=str(house_no or "").strip() or number, pblanc_no=number)


def _row_title(row: Tag, title_cell: Tag) -> str | None:
    """주택명. 행 속성(`data-honm`)을 먼저 쓴다 — 주택명 셀에는 NEW 아이콘 등이 섞여 있다."""
    attr = row.get("data-honm")
    if isinstance(attr, str) and attr.strip():
        return attr.strip()
    return title_cell.get_text(" ", strip=True) or None


def _contact(contact_cell: Tag) -> str | None:
    """문의처 전화번호. 링크의 `tel:` 주소를 쓰고, 없으면 셀 텍스트에서 표시 기호를 떼어낸다."""
    link = contact_cell.find("a")
    href = link.get("href") if isinstance(link, Tag) else None
    if isinstance(href, str) and href.startswith("tel:"):
        return href.removeprefix("tel:").strip() or None
    return contact_cell.get_text(" ", strip=True).lstrip("☎").strip() or None
