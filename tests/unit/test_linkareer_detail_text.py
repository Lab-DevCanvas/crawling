"""링커리어 **두** 수집기가 상세 응답의 본문을 버리지 않는지 본다.

## 왜 이 파일이 필요한가

2026-12-12 통합 문서의 `summary`가 설명이 아니라 기관명이었다 — 다섯 소스에서 9,046건
(64.8%)이 그랬다. 원인은 상세를 받지 않아서가 아니었다: **이미 받고 있었고, 꺼내지 않았다.**
공모전 쪽은 `detail_text`를 담고 있었지만 대외활동 쪽은 같은 상세 페이지를 파싱하면서 그
필드만 빼고 있었다(저장된 5,506건 중 본문을 가진 것이 0건이었다).

저장된 픽스처(`tests/fixtures/linkareer_detail.html`)로는 이것을 볼 수 없다 — 그 응답의
`detailText`가 비어 있어서, 꺼내든 안 꺼내든 결과가 같다. 그래서 본문이 **있는** 입력을
만들어 두 수집기에 같은 질문을 한다.
"""

from __future__ import annotations

import json

import pytest

from src.collectors.activity.linkareer.linkareer_activity import LinkareerActivityCollector
from src.collectors.contest.linkareer.linkareer import LinkareerCollector

ACTIVITY_ID = "123456"
BODY_HTML = "<p>첫 문단입니다.</p><p>둘째 문단입니다.</p>"


def _page() -> str:
    """본문이 들어 있는 상세 페이지. Apollo 캐시가 본문을 **참조로** 담는 꼴을 그대로 쓴다."""
    state = {
        f"Activity:{ACTIVITY_ID}": {
            "id": ACTIVITY_ID,
            "title": "제목",
            "detailText": {"__ref": "Text:1"},
            "categories": [],
            "targets": [],
            "benefits": [],
            "regions": [],
        },
        "Text:1": {"text": BODY_HTML},
    }
    payload = {"props": {"pageProps": {"__APOLLO_STATE__": state}}}
    return (
        '<html><body><script id="__NEXT_DATA__" type="application/json">'
        + json.dumps(payload, ensure_ascii=False)
        + "</script></body></html>"
    )


@pytest.mark.parametrize(
    "collector", (LinkareerCollector, LinkareerActivityCollector), ids=("공모전", "대외활동")
)
def test_both_collectors_keep_the_body_from_the_detail_response(collector) -> None:
    # 한쪽은 정적 메서드이고 다른 쪽은 인스턴스 메서드다 — 묶는 방식의 차이는 이 질문과
    # 무관하므로 둘 다 통하는 길로 부른다.
    parse = getattr(collector.__new__(collector), "_parse_detail")
    parsed = parse(_page(), ACTIVITY_ID)

    assert parsed["detail_text"], "상세 응답의 본문을 버린다 — 요약 자리에 넣을 것이 없어진다"
    assert "첫 문단입니다." in parsed["detail_text"]
    assert "둘째 문단입니다." in parsed["detail_text"]
    assert "<p>" not in parsed["detail_text"], "표시용 꼬리표가 섞여 들어간다"
