"""
캠퍼스픽 공모전 목록 수집

방식: https://www.campuspick.com/contest 정적 SSR fallback(#seo-fallback) HTML 파싱
      (본문 화면은 SPA지만, 검색엔진용 정적 목록이 같은 페이지에 숨겨져 있어 이를 사용)
추출 필드: 공모전 제목, 주최기관, 상세 URL

실행법:
    cd Project/crawling
    pip install -r requirements.txt
    python contest/campuspick/campuspick.py

필요 환경변수: 없음(공개 페이지)

출력: contest/campuspick/res/results_YYYY-MM-DD.json

비고: #seo-fallback 리스트에 담긴 항목만 조회한다(페이지네이션 파라미터는 미조사).
fetch_all()은 현재 fetch_today()와 동일 — 전체 페이지 수집은 후속 조사 필요(TODO).
"""

import os
import sys

import httpx
from bs4 import BeautifulSoup

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from common.base_collector import BaseCollector

LIST_URL = "https://www.campuspick.com/contest"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}


class CampuspickCollector(BaseCollector):
    source = "campuspick"

    def _fetch(self) -> list[dict]:
        resp = httpx.get(LIST_URL, headers=HEADERS, timeout=15)
        resp.raise_for_status()

        soup = BeautifulSoup(resp.text, "html.parser")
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
            href = a.get("href", "")
            items.append(
                {
                    "source": "campuspick",
                    "title": title.get_text(strip=True) if title else None,
                    "organization": org.get_text(strip=True) if org else None,
                    "detail_url": f"https://www.campuspick.com{href}" if href else None,
                }
            )
        return items

    def fetch_today(self) -> list[dict]:
        """#seo-fallback 정적 리스트를 조회한다."""
        return self._fetch()

    def fetch_all(self) -> list[dict]:
        """TODO: 페이지네이션 미구현 — 현재는 fetch_today()와 동일하게 fallback 리스트 전체를 반환."""
        return self._fetch()


if __name__ == "__main__":
    try:
        CampuspickCollector().run(mode="today")
    except Exception as e:
        print(f"[Campuspick] 실패: {e}")
