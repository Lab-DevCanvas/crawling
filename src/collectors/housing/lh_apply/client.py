"""
LH 청약플러스 **네트워크 호출** 전담 — 원본 HTML 문자열만 돌려주고 파싱은 하지 않는다.

역할/범위: 목록·상세 엔드포인트 URL, 메뉴 번호, 상세 URL 조립 규칙이 이 파일의 단일 출처다.
타임아웃은 `src/collectors/http.py`의 요청 정책(설정값)이 채우므로 여기에 시간 상수는 없다.
파싱은 `parser.py`, 호출 순서는 `collector.py`가 맡는다.

메뉴 번호(`mi`)로 목록이 나뉜다 — 같은 게시판 코드가 임대 공고와 분양 공고를 다른 번호로
노출하므로, 둘 다 받아야 공공임대와 공공분양이 모두 들어온다. 상세는 목록 제목 링크가 들고 있는
네 값(공고 ID + 연계시스템/상위유형/유형 코드)을 쿼리 파라미터로 넘기면 GET으로 열린다.
"""

from __future__ import annotations

from src.collectors import http as collector_http
from src.collectors.http import DEFAULT_HEADERS

SOURCE = "lh_apply"

BASE_URL = "https://apply.lh.or.kr"
LIST_URL = f"{BASE_URL}/lhapply/apply/wt/wrtanc/selectWrtancList.do"
DETAIL_URL = f"{BASE_URL}/lhapply/apply/wt/wrtanc/selectWrtancInfo.do"
FILE_URL = f"{BASE_URL}/lhapply/lhFile.do"

# 목록 메뉴 번호 → 그 메뉴가 담는 공고 묶음의 화면상 이름(원문 보존용).
MENUS: dict[str, str] = {
    "1026": "임대주택 공고",
    "1027": "분양주택 공고",
}


def fetch_list_raw(menu_id: str, curr_page: int) -> str:
    """목록 한 쪽의 원본 HTML을 반환한다. 검색 조건은 넘기지 않는다 — 화면 기본값(공고중 + 최근
    2개월)이 그대로 "지금 열려 있는 공고"라서 좁히거나 넓힐 이유가 없다."""
    resp = collector_http.get(
        LIST_URL,
        source=SOURCE,
        params={"mi": menu_id, "currPage": curr_page},
        headers=DEFAULT_HEADERS,
    )
    resp.raise_for_status()
    return resp.text


def detail_url(menu_id: str, detail_params: dict[str, str]) -> str:
    """공고 상세 주소를 조립한다. `detail_params`는 목록 제목 링크에서 뽑은 네 값이다."""
    query = "&".join(f"{key}={value}" for key, value in detail_params.items())
    return f"{DETAIL_URL}?mi={menu_id}&{query}"


def fetch_detail_raw(menu_id: str, detail_params: dict[str, str]) -> str:
    """공고 상세 페이지의 원본 HTML을 반환한다."""
    resp = collector_http.get(
        DETAIL_URL,
        source=SOURCE,
        params={"mi": menu_id, **detail_params},
        headers=DEFAULT_HEADERS,
    )
    resp.raise_for_status()
    return resp.text


def file_url(file_id: str) -> str:
    """첨부파일 다운로드 주소. 파일을 받지는 않고 이 주소만 raw에 보존한다."""
    return f"{FILE_URL}?fileid={file_id}"
