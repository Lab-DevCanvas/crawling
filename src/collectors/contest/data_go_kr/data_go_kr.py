"""
공공데이터포털 공모전(예선전) 목록 수집

방식: https://www.data.go.kr/suc/preliminaryRound.do 정적 SSR HTML 파싱(.item 카드)
추출 필드: 공모전 제목, 모집기간, 주최기관, 상세 URL, 기간 판정 메타데이터(2026-08-19 추가)

실행법:
    cd Project/crawling
    pip install -r requirements.txt
    python src/collectors/contest/data_go_kr/data_go_kr.py

필요 환경변수: 없음(공개 페이지)

출력: src/collectors/contest/data_go_kr/res/results_YYYY-MM-DD.json

비고: 목록 페이지 첫 화면의 .item 카드만 조회한다(페이지네이션 파라미터는 미조사, 지금까지는 카드가
1페이지에 다 나와 별도 페이지네이션이 필요했던 적 없음). fetch_all()은 현재 fetch_today()와 동일.

기간 필터링(2026-08-19 추가, 조사 배경): 이 페이지는 진행중/마감 상태 필터가 전혀 없는 "전체 이력
게시판"이라, 이전에는 2024~2025년도의 이미 끝난 공모전까지 그대로 저장되고 있었다(코드 결함이 아니라
사이트에 필터 자체가 없어서 — 실제 사이트를 재확인해 확정). 이제 카드에 이미 있는 recruit_period 텍스트
("2026-04-23 ~ 2026-05-24")를 파싱해 오늘(Asia/Seoul) 기준으로 기간을 판정하고, 이미 종료(expired)된
항목만 저장에서 제외한다 — 추가 HTTP 요청 없이 이미 가진 데이터로 판정 가능하다.

상세페이지 확장은 이번 범위에서 보류(2026-08-19 결정): 각 카드의 detail_url이 공공데이터포털이 아니라
공모전을 주최한 기관 각자의 사이트(예: ccei.creativekorea.or.kr, mois.go.kr, mofa.go.kr 등)로 흩어져
있어, 사이트마다 HTML 구조가 전혀 다르다 — 사이트 하나를 위한 "상세페이지 파서"를 만드는 다른 5개
모듈과 달리, 이 모듈은 사실상 기관 수만큼 개별 파서가 필요해 일반적인 방식으로 구현할 수 없다. 이 사실을
발견 즉시 무리하게 구현하지 않고 여기 기록해둔다(다른 모호한 소스를 다룰 때와 동일한 원칙 — 확실하지
않은 걸 억지로 구현하지 않고 문서화).

출력 데이터 구조 예시(필드별 의미 포함, 2026-08-20 추가 — 실제 데이터를 보지 않아도 구조 파악 가능):
{
  "source": "data_go_kr",               // 고정값 — 데이터 출처 식별자
  "title": "...",                       // 공모전 제목
  "recruit_period": "2026-04-23 ~ 2026-05-24",  // 목록 카드에 표시된 모집기간 원문(시작~종료를 한 문자열로 표기)
  "host": "...",                        // 주최기관명
  "detail_url": "https://...",          // 상세페이지 링크 — 공공데이터포털이 아니라 주최기관마다 다른 외부 사이트로 연결됨(상세 확장 보류 이유, 위 docstring 참고)
  "period_status": "ongoing",           // 기간 판정 결과(ongoing/upcoming/always_open/unknown/expired) — src/collectors/period.py 참고. expired인 항목은 저장에서 아예 제외되므로 실제 저장 데이터에는 나타나지 않음
  "period_start": "2026-04-23",         // recruit_period 파싱 결과 시작일(ISO)
  "period_end": "2026-05-24",           // recruit_period 파싱 결과 종료일(ISO) — 오늘 이전이면 expired로 제외됨
  "period_basis": "end_date",           // 위 판정을 내린 근거
  "raw_period_text": "2026-04-23 ~ 2026-05-24"  // 판정 근거가 된 원본 텍스트(recruit_period와 동일)
}
"""

import os
import sys

from bs4 import BeautifulSoup

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
from src.collectors import http as collector_http
from src.collectors.base import BaseCollector
from src.collectors.http import DEFAULT_HEADERS
from src.collectors.period import is_expired, judge_period, parse_period_range_text, today_kst

LIST_URL = "https://www.data.go.kr/suc/preliminaryRound.do"


class DataGoKrCollector(BaseCollector):
    source = "data_go_kr"

    def _fetch_list_raw(self) -> str:
        resp = collector_http.get(LIST_URL, source=self.source, headers=DEFAULT_HEADERS)
        resp.raise_for_status()
        return resp.text

    @staticmethod
    def _parse_list(html: str) -> list[dict]:
        soup = BeautifulSoup(html, "html.parser")
        cards = soup.find_all("div", class_="item")
        if not cards:
            raise RuntimeError("공공데이터포털 공모전 카드(.item)를 찾지 못함 — 페이지 구조가 바뀌었을 수 있음")

        items = []
        for card in cards:
            title_el = card.find("a", class_="card-txt")
            date_el = card.find("p", class_="card-date")
            host_el = card.find("div", class_="card-btm")

            title_span = title_el.find("span") if title_el else None
            title = title_span.get_text(strip=True) if title_span else None
            if not title:
                continue  # 공모전 카드가 아닌 다른 .item(필터 등) — 제목 없으면 건너뜀

            host_strong = host_el.find("strong") if host_el else None
            host = host_strong.get_text(strip=True) if host_strong else None
            recruit_period = date_el.get_text(strip=True).replace("모집기간", "").strip() if date_el else None

            start, end = parse_period_range_text(recruit_period)
            period = judge_period(start=start, end=end, today=today_kst(), raw_period_text=recruit_period)

            href = title_el.get("href") if title_el else None

            item = {
                "source": "data_go_kr",
                "title": title,
                "recruit_period": recruit_period,
                "host": host,
                "detail_url": href if isinstance(href, str) else None,
            }
            item.update(period)
            items.append(item)
        # judge_period()가 항상 period_status(str)를 채우므로 None이 될 수 없다(item dict의 다른
        # 필드가 str | None이라 mypy가 값 타입을 통째로 str | None으로 넓게 추론하는 것뿐).
        return [item for item in items if not is_expired(str(item["period_status"]))]

    def _fetch(self) -> list[dict]:
        return self._parse_list(self._fetch_list_raw())

    def fetch_today(self) -> list[dict]:
        """목록 페이지 첫 화면의 .item 카드 중 이미 마감된(expired) 항목을 제외하고 조회한다."""
        return self._fetch()

    def fetch_all(self) -> list[dict]:
        """TODO: 페이지네이션 미구현 — 현재는 fetch_today()와 동일하게 첫 화면 카드 전체를 반환."""
        return self._fetch()


if __name__ == "__main__":
    try:
        DataGoKrCollector().run(mode="today")
    except Exception as e:
        print(f"[DataGoKr] 실패: {e}")
