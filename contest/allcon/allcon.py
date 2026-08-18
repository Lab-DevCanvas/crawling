"""
올콘 공모전 목록 수집

방식: https://www.all-con.co.kr/page/ajax.contest_list.php POST 호출(목록 테이블이 JS로 채워지므로
      화면이 실제로 쓰는 ajax 엔드포인트를 직접 호출)
추출 필드: 공모전 제목, 분야, 진행상태(마감 D-day 포함), 조회수, 상세 URL

실행법:
    cd Project/crawling
    pip install -r requirements.txt
    python contest/allcon/allcon.py

필요 환경변수: 없음(공개 엔드포인트)

출력: contest/allcon/res/results_YYYY-MM-DD.json

비고: 응답에 totalPage/totalCount가 있으나, 이 엔드포인트가 광고 슬롯(ad_code='BOT') 조인 쿼리를 쓰는
것으로 보여 페이지를 늘려도 실제 항목이 선형으로 늘어나는지 검증되지 않았다(추가 조사 필요).
fetch_all()은 현재 fetch_today()와 동일 — 안전하게 검증된 1페이지만 반환(TODO: 페이지네이션 검증 후 확장).
"""

import os
import re
import sys

import httpx

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from common.base_collector import BaseCollector

AJAX_URL = "https://www.all-con.co.kr/page/ajax.contest_list.php"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "X-Requested-With": "XMLHttpRequest",
}


def _strip_tags(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html or "").strip()


class AllconCollector(BaseCollector):
    source = "allcon"

    def _fetch(self, data_rows: int = 15) -> list[dict]:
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
        resp = httpx.post(AJAX_URL, data=payload, headers=HEADERS, timeout=15, verify=False)
        resp.raise_for_status()
        data = resp.json()

        items = []
        for row in data.get("rows", []):
            title_html = row.get("cl_title", "")
            link_match = re.search(r"href='([^']+)'", title_html)
            detail_url = f"https://www.all-con.co.kr{link_match.group(1)}" if link_match else None

            items.append(
                {
                    "source": "allcon",
                    "contest_id": row.get("cl_srl"),
                    "title": _strip_tags(title_html),
                    "category": _strip_tags(row.get("cl_cate", "")),
                    "status": _strip_tags(row.get("cl_status", "")),
                    "view_count": row.get("cl_view"),
                    "detail_url": detail_url,
                }
            )
        return items

    def fetch_today(self) -> list[dict]:
        """목록 1페이지(검증된 기본값 15건)만 조회한다."""
        return self._fetch(data_rows=15)

    def fetch_all(self) -> list[dict]:
        """TODO: 페이지네이션 동작 미검증 — 현재는 fetch_today()와 동일하게 1페이지만 반환."""
        return self._fetch(data_rows=15)


if __name__ == "__main__":
    try:
        AllconCollector().run(mode="today")
    except Exception as e:
        print(f"[Allcon] 실패: {e}")
