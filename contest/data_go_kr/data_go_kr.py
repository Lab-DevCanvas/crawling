"""
공공데이터포털 공모전(예선전) 목록 수집

방식: https://www.data.go.kr/suc/preliminaryRound.do 정적 SSR HTML 파싱(.item 카드)
추출 필드: 공모전 제목, 모집기간, 주최기관, 상세 URL

실행법:
    cd Project/crawling
    pip install -r requirements.txt
    python contest/data_go_kr/data_go_kr.py

필요 환경변수: 없음(공개 페이지)

출력: contest/data_go_kr/res/results_YYYY-MM-DD.json

비고: 목록 페이지 첫 화면의 .item 카드만 조회한다(페이지네이션 파라미터는 미조사).
fetch_all()은 현재 fetch_today()와 동일 — 전체 페이지 수집은 후속 조사 필요(TODO).
"""

import os
import sys

import httpx
from bs4 import BeautifulSoup

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from common.base_collector import BaseCollector

LIST_URL = "https://www.data.go.kr/suc/preliminaryRound.do"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}


class DataGoKrCollector(BaseCollector):
    source = "data_go_kr"

    def _fetch(self) -> list[dict]:
        resp = httpx.get(LIST_URL, headers=HEADERS, timeout=15)
        resp.raise_for_status()

        soup = BeautifulSoup(resp.text, "html.parser")
        cards = soup.find_all("div", class_="item")
        if not cards:
            raise RuntimeError("공공데이터포털 공모전 카드(.item)를 찾지 못함 — 페이지 구조가 바뀌었을 수 있음")

        items = []
        for card in cards:
            title_el = card.find("a", class_="card-txt")
            date_el = card.find("p", class_="card-date")
            host_el = card.find("div", class_="card-btm")

            title = title_el.find("span").get_text(strip=True) if title_el and title_el.find("span") else None
            if not title:
                continue  # 공모전 카드가 아닌 다른 .item(필터 등) — 제목 없으면 건너뜀

            host = host_el.find("strong").get_text(strip=True) if host_el and host_el.find("strong") else None

            items.append(
                {
                    "source": "data_go_kr",
                    "title": title,
                    "recruit_period": date_el.get_text(strip=True).replace("모집기간", "").strip() if date_el else None,
                    "host": host,
                    "detail_url": title_el.get("href") if title_el else None,
                }
            )
        return items

    def fetch_today(self) -> list[dict]:
        """목록 페이지 첫 화면의 .item 카드를 조회한다."""
        return self._fetch()

    def fetch_all(self) -> list[dict]:
        """TODO: 페이지네이션 미구현 — 현재는 fetch_today()와 동일하게 첫 화면 카드 전체를 반환."""
        return self._fetch()


if __name__ == "__main__":
    try:
        DataGoKrCollector().run(mode="today")
    except Exception as e:
        print(f"[DataGoKr] 실패: {e}")
