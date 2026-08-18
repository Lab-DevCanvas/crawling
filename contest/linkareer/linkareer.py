"""
링커리어 공모전 목록 수집

방식: https://linkareer.com/list/contest 정적 SSR 데이터(__NEXT_DATA__ 내 Apollo 캐시) 파싱
추출 필드: 공모전 제목, 주최기관, 접수마감일, 상세 URL, 조회수

실행법:
    cd Project/crawling
    pip install -r requirements.txt
    python contest/linkareer/linkareer.py

필요 환경변수: 없음(공개 페이지)

출력: contest/linkareer/res/results_YYYY-MM-DD.json

비고: 목록 페이지가 첫 화면에 내려주는 SSR 데이터만 파싱한다(페이지네이션 파라미터는 미조사).
fetch_all()은 현재 fetch_today()와 동일 — 전체 페이지 수집은 후속 조사 필요(TODO).
"""

import json
import os
import re
import sys

import httpx

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from common.base_collector import BaseCollector

LIST_URL = "https://linkareer.com/list/contest"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

_ACTIVITIES_KEY_PREFIX = 'activities({"filterBy":{"activityTypeID":"3"'


class LinkareerCollector(BaseCollector):
    source = "linkareer"

    def _fetch(self) -> list[dict]:
        resp = httpx.get(LIST_URL, headers=HEADERS, timeout=15)
        resp.raise_for_status()

        m = re.search(
            r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
            resp.text,
            re.S,
        )
        if not m:
            raise RuntimeError("링커리어 __NEXT_DATA__ 파싱 실패 — 페이지 구조가 바뀌었을 수 있음")

        next_data = json.loads(m.group(1))
        apollo = next_data["props"]["pageProps"]["__APOLLO_STATE__"]

        activities_key = next(
            (k for k in apollo["ROOT_QUERY"] if k.startswith(_ACTIVITIES_KEY_PREFIX)),
            None,
        )
        if activities_key is None:
            raise RuntimeError("링커리어 공모전 목록 쿼리 키를 찾지 못함 — 페이지 구조가 바뀌었을 수 있음")

        nodes = apollo["ROOT_QUERY"][activities_key]["nodes"]

        items = []
        for node in nodes:
            activity = apollo.get(node.get("__ref", ""), {})
            activity_id = activity.get("id")
            items.append(
                {
                    "source": "linkareer",
                    "activity_id": activity_id,
                    "title": activity.get("title"),
                    "organization": activity.get("organizationName"),
                    "recruit_close_at": activity.get("recruitCloseAt"),
                    "detail_url": f"https://linkareer.com/activity/{activity_id}" if activity_id else None,
                    "view_count": activity.get("viewCount"),
                }
            )
        return items

    def fetch_today(self) -> list[dict]:
        """목록 페이지 첫 화면(SSR)에 담긴 항목만 조회한다."""
        return self._fetch()

    def fetch_all(self) -> list[dict]:
        """TODO: 페이지네이션 미구현 — 현재는 fetch_today()와 동일하게 첫 화면만 반환."""
        return self._fetch()


if __name__ == "__main__":
    try:
        LinkareerCollector().run(mode="today")
    except Exception as e:
        print(f"[Linkareer] 실패: {e}")
