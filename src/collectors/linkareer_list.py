"""
링커리어 목록 페이지에서 활동 목록을 꺼내는 공통 함수.

역할/범위: 공모전과 대외활동 수집기는 유형만 다른 같은 모양의 목록 페이지(`/list/<유형>`)를 읽는다.
페이지 구조가 바뀌면 두 수집기가 함께 깨지므로 구조를 아는 자리를 하나로 둔다. 상세 페이지의 구조는
`src/collectors/linkareer_detail.py`가 안다.

**조회 조건의 모양에 기대지 않는다.** Apollo 캐시의 목록 키에는 사이트가 쓴 조회 조건이 글자로 들어
있다(`activities({"filterBy":{"activityTypeID":"1",...`). 그 글자로 찾으면 사이트가 조건을 바꾼 날
목록을 통째로 잃는다. 활동마다 자기 유형(`activityTypeID`)을 들고 있으므로 유형은 거기서 가린다.
한 목록에 다른 유형이 섞여 와도(대외활동 목록 사이에 끼워 넣는 교육) 같은 방식으로 걸러진다.
"""

import json
import re

_NEXT_DATA_RE = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
_ACTIVITIES_KEY_PREFIX = "activities("

#: 목록 주소의 이름 → 그 목록이 싣는 활동 유형.
TYPE_IDS = {"activity": "1", "club": "2", "contest": "3", "education": "6"}


def list_url(slug: str, page: int = 1) -> str:
    """목록 한 쪽의 주소. 한 쪽에 20건이 최신순으로 담긴다."""
    base = f"https://linkareer.com/list/{slug}"
    return base if page == 1 else f"{base}?page={page}"


def listed_activities(html: str, slug: str, page: int = 1) -> list[dict]:
    """목록 HTML에서 그 목록의 유형에 맞는 활동만 꺼낸다(순수 함수).

    목록을 찾지 못하면 `RuntimeError`, 구조가 기대와 다르면 `KeyError`·`ValueError`를 던진다.
    """
    match = _NEXT_DATA_RE.search(html)
    if match is None:
        raise RuntimeError(
            f"링커리어({slug}) __NEXT_DATA__ 파싱 실패 — 페이지 구조가 바뀌었을 수 있음"
        )
    state = json.loads(match.group(1))["props"]["pageProps"]["__APOLLO_STATE__"]
    queries = [key for key in state["ROOT_QUERY"] if key.startswith(_ACTIVITIES_KEY_PREFIX)]
    if not queries:
        raise RuntimeError(
            f"링커리어({slug}) 목록 쿼리 키를 찾지 못함 — 페이지 구조가 바뀌었을 수 있음"
        )
    listed = [
        state.get(node.get("__ref", ""), {}) for node in state["ROOT_QUERY"][queries[0]]["nodes"]
    ]
    wanted = [one for one in listed if str(one.get("activityTypeID")) == TYPE_IDS[slug]]
    # 뒤쪽 쪽에는 다른 유형의 광고만 남는 것이 정상이다. 목록이 끝났다는 뜻이다.
    if listed and not wanted and page == 1:
        raise RuntimeError(
            f"링커리어({slug}) 목록 {len(listed)}건에 이 유형의 활동이 없음 — 유형 표기가 바뀌었을 수 있음"
        )
    return wanted
