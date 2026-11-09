"""
링커리어 상세페이지에서 Activity 하나를 꺼내는 공통 함수.

역할/범위: 공모전(`src/collectors/contest/linkareer/linkareer.py`)과 대외활동
(`src/collectors/activity/linkareer/linkareer_activity.py`)은 같은 상세 페이지를 쓴다. 페이지 구조가
바뀌면 두 수집기가 함께 깨지므로 구조를 아는 자리를 하나로 둔다.

페이지 구조: `__NEXT_DATA__` → `props.pageProps.__APOLLO_STATE__["Activity:<id>"]`. 분류 값은 Apollo
캐시가 정규화해 `[{"__ref": "Category:40"}]`처럼 참조로 들어 있으므로 같은 캐시에서 풀어야 이름을
얻는다. `recruitStartAt`·`recruitCloseAt`은 epoch 밀리초이고 `judge_period()`가 그대로 받는다.
"""

import json
import re

from src.shared.errors.collection import FailureKind, ItemDetailError

_NEXT_DATA_RE = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.DOTALL)


def _names(state: dict, refs: list | None) -> list[str]:
    """참조 목록을 이름 목록으로 푼다. 값이 없는 항목은 건너뛴다."""
    names = []
    for ref in refs or []:
        # 분류는 참조로 오지만 지역은 객체를 그대로 담아 온다. 둘 다 받는다.
        name = state.get(ref.get("__ref", ""), ref).get("name")
        if name:
            names.append(name)
    return names


def parse_activity(html: str, activity_id: str) -> dict:
    """상세 HTML에서 Activity를 꺼낸다. 분류 필드(`categories`·`targets`·`benefits`·`regions`)는 이름
    목록으로 풀어 돌려준다. 구조가 기대와 다르면 `ItemDetailError`를 던진다."""
    match = _NEXT_DATA_RE.search(html)
    if match is None:
        raise ItemDetailError(FailureKind.PERMANENT, "__NEXT_DATA__가 없다")
    try:
        state = json.loads(match.group(1))["props"]["pageProps"]["__APOLLO_STATE__"]
        activity = state[f"Activity:{activity_id}"]
    except (KeyError, ValueError) as e:
        raise ItemDetailError(
            FailureKind.PERMANENT, f"상세 구조가 바뀌었다: {type(e).__name__}: {e}"
        ) from e
    body = activity.get("detailText") or {}
    if isinstance(body, dict):
        body = state.get(body.get("__ref", ""), body).get("text") or ""
    return {
        **activity,
        "detailText": body,
        **{
            key: _names(state, activity.get(key))
            for key in ("categories", "targets", "benefits", "regions")
        },
    }
