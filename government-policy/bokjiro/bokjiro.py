"""
복지로 정책 정보 수집

방식: data.go.kr OpenAPI(B554287, 실키 인증) 호출 — 중앙부처 복지서비스 목록
추출 필드: 서비스명, 소관부처, 지원대상 요약(서비스 요약), 상세 URL, 최초등록일

실행법:
    cd Project/crawling
    pip install -r requirements.txt
    python government-policy/bokjiro/bokjiro.py

필요 환경변수(Project/crawling/.env — .env.example 참고):
    DATA_GO_KR_SERVICE_KEY_DECODING

출력: government-policy/bokjiro/res/results_YYYY-MM-DD.json

비고: 이 API는 "당일 신규분"을 별도로 구분해주지 않는다(전체 목록을 페이지 단위로 내려줌).
fetch_today()는 1페이지(최근 100건)만, fetch_all()은 totalCount까지 페이지네이션해 전량을 가져온다.
"""

import os
import sys
from xml.etree import ElementTree

import httpx
from dotenv import load_dotenv

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from common.base_collector import BaseCollector

API_URL = (
    "https://apis.data.go.kr/B554287/NationalWelfareInformationsV001/"
    "NationalWelfarelistV001"
)

PAGE_SIZE = 100
MAX_PAGES = 50  # 안전장치 — 무한 루프 방지


class BokjiroCollector(BaseCollector):
    source = "bokjiro"

    def __init__(self, service_key: str):
        self.service_key = service_key

    def _fetch_page(self, page_no: int, num_of_rows: int) -> tuple[list[dict], int]:
        """1페이지를 조회해 (항목 리스트, totalCount)를 반환한다."""
        params = {
            "serviceKey": self.service_key,
            "callTp": "L",
            "pageNo": page_no,
            "numOfRows": num_of_rows,
            "srchKeyCode": "003",
        }
        resp = httpx.get(API_URL, params=params, timeout=15)
        resp.raise_for_status()

        root = ElementTree.fromstring(resp.text)
        result_code = root.findtext("resultCode")
        if result_code != "0":
            raise RuntimeError(f"복지로 API 오류: {root.findtext('resultMessage')}")

        items = [
            {
                "source": "bokjiro",
                "service_id": serv.findtext("servId"),
                "title": serv.findtext("servNm"),
                "department": serv.findtext("jurMnofNm"),
                "summary": serv.findtext("servDgst"),
                "detail_url": serv.findtext("servDtlLink"),
                "first_registered": serv.findtext("svcfrstRegTs"),
            }
            for serv in root.findall("servList")
        ]
        total_count = int(root.findtext("totalCount") or 0)
        return items, total_count

    def fetch_today(self) -> list[dict]:
        """최근 목록 1페이지(최대 PAGE_SIZE건)만 조회한다."""
        items, _ = self._fetch_page(page_no=1, num_of_rows=PAGE_SIZE)
        return items

    def fetch_all(self) -> list[dict]:
        """totalCount에 도달할 때까지 페이지네이션해 전체 목록을 조회한다."""
        all_items: list[dict] = []
        page_no = 1
        while page_no <= MAX_PAGES:
            items, total_count = self._fetch_page(page_no=page_no, num_of_rows=PAGE_SIZE)
            all_items.extend(items)
            if not items or len(all_items) >= total_count:
                break
            page_no += 1
        return all_items


if __name__ == "__main__":
    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".env"))
    collector = BokjiroCollector(service_key=os.environ["DATA_GO_KR_SERVICE_KEY_DECODING"])
    try:
        collector.run(mode="today")
    except Exception as e:
        print(f"[Bokjiro] 실패: {e}")
