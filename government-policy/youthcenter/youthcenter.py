"""
온통청년 청년정책 정보 수집

방식: youthcenter.go.kr 오픈API(apiKeyNm 인증) 호출 — 청년정책 목록
추출 필드: 정책명, 정책 설명, 지원 내용, 신청 방법, 소관기관, 접수기간

실행법:
    cd Project/crawling
    pip install -r requirements.txt
    python government-policy/youthcenter/youthcenter.py

필요 환경변수(Project/crawling/.env — .env.example 참고):
    YOUTHCENTER_API_KEY

출력: government-policy/youthcenter/res/results_YYYY-MM-DD.json

비고: 이 API도 "당일 신규분" 구분이 없다(전체 정책 목록을 페이지 단위로 내려줌).
fetch_today()는 1페이지(최근 100건)만, fetch_all()은 totalCnt까지 페이지네이션해 전량을 가져온다.
fetch_all()은 페이지 사이에 0.5초 간격을 둔다 — 간격 없이 연속 호출하면 간헐적으로 400 Bad Request가
발생하는 것을 테스트 중 확인했다(레이트리밋으로 추정).
"""

import os
import sys
import time

import httpx
from dotenv import load_dotenv

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from common.base_collector import BaseCollector

API_URL = "https://www.youthcenter.go.kr/go/ythip/getPlcy"

PAGE_SIZE = 100
MAX_PAGES = 50  # 안전장치 — 무한 루프 방지
REQUEST_INTERVAL = 0.5  # 초 — 연속 요청 간 레이트리밋 회피용 (fetch_all에서만 사용)
PAGE_RETRY = 2  # fetch_all 중 한 페이지가 실패했을 때 그 페이지만 재시도할 횟수
PAGE_RETRY_DELAY = 3  # 초


class YouthcenterCollector(BaseCollector):
    source = "youthcenter"

    def __init__(self, api_key: str):
        self.api_key = api_key

    def _fetch_page(self, page_num: int, page_size: int) -> tuple[list[dict], int]:
        """1페이지를 조회해 (항목 리스트, totalCnt)를 반환한다."""
        params = {
            "apiKeyNm": self.api_key,
            "pageNum": page_num,
            "pageSize": page_size,
            "rtnType": "json",
        }
        resp = httpx.get(API_URL, params=params, timeout=30)
        resp.raise_for_status()
        data = resp.json()

        if data.get("resultCode") != 200:
            raise RuntimeError(f"온통청년 API 오류: {data.get('resultMessage')}")

        result = data["result"]
        items = [
            {
                "source": "youthcenter",
                "policy_id": policy.get("plcyNo"),
                "title": policy.get("plcyNm"),
                "keyword": policy.get("plcyKywdNm"),
                "description": policy.get("plcyExplnCn"),
                "support_content": policy.get("plcySprtCn"),
                "apply_method": policy.get("plcyAplyMthdCn"),
                "supervising_org": policy.get("sprvsnInstCdNm"),
                "biz_period_start": policy.get("bizPrdBgngYmd"),
                "biz_period_end": policy.get("bizPrdEndYmd"),
            }
            for policy in result["youthPolicyList"]
        ]
        total_count = int(result.get("pagging", {}).get("totCount") or len(items))
        return items, total_count

    def fetch_today(self) -> list[dict]:
        """최근 목록 1페이지(최대 PAGE_SIZE건)만 조회한다."""
        items, _ = self._fetch_page(page_num=1, page_size=PAGE_SIZE)
        return items

    def fetch_all(self) -> list[dict]:
        """totalCnt에 도달할 때까지 페이지네이션해 전체 목록을 조회한다.

        페이지 사이에 짧은 간격(REQUEST_INTERVAL)을 둔다. 그래도 30페이지 안팎을 연속 호출하면
        간헐적으로 400 Bad Request / ReadTimeout이 발생하는 것을 테스트 중 확인했다(서버 레이트리밋
        또는 부하로 추정 — 매번 재현되지는 않음). 그래서 페이지 단위로 PAGE_RETRY회까지 재시도한다
        (BaseCollector.run()의 전체-재시도와는 별개로, 여기서 실패한 그 페이지만 다시 시도).
        """
        all_items: list[dict] = []
        page_num = 1
        while page_num <= MAX_PAGES:
            if page_num > 1:
                time.sleep(REQUEST_INTERVAL)

            page_error: Exception | None = None
            for page_attempt in range(PAGE_RETRY + 1):
                try:
                    items, total_count = self._fetch_page(page_num=page_num, page_size=PAGE_SIZE)
                    page_error = None
                    break
                except (httpx.HTTPStatusError, httpx.TransportError) as e:
                    page_error = e
                    if page_attempt < PAGE_RETRY:
                        time.sleep(PAGE_RETRY_DELAY)
            if page_error is not None:
                raise page_error

            all_items.extend(items)
            if not items or len(all_items) >= total_count:
                break
            page_num += 1
        return all_items


if __name__ == "__main__":
    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".env"))
    collector = YouthcenterCollector(api_key=os.environ["YOUTHCENTER_API_KEY"])
    try:
        collector.run(mode="today")
    except Exception as e:
        print(f"[Youthcenter] 실패: {e}")
