"""
LH 청약플러스 목록·상세 HTML의 **순수 파싱** — 네트워크 호출 없음.

역할/범위: 원본 HTML 문자열만 받아 dict/list를 돌려주므로 fixture
(`tests/fixtures/lh_apply_list.html`, `tests/fixtures/lh_apply_detail.html`)로 회귀 테스트할 수
있다. 네트워크 호출은 `client.py`, 호출 순서와 기간 판정은 `collector.py`가 맡는다.

**URL을 조립하지 않는다.** 상세 주소와 첨부파일 주소의 단일 출처는 `client.py`이므로, 여기서는
주소를 만드는 데 필요한 값(공고 ID와 유형 코드 네 개, 첨부파일 ID)만 뽑아 돌려준다.

목록 HTML 구조:
    `a.wrtancInfoBtn`이 공고 하나의 제목 링크이고, 상세를 열 때 쓰는 값을 data 속성에 들고 있다
    (`data-id1`=공고 ID, `data-id2`=연계시스템 코드, `data-id3`=상위유형 코드, `data-id4`=유형
    코드). 나머지 열(번호·유형·지역·게시일·마감일·상태·조회수)은 셀 순서가 고정이다.

상세 HTML 구조:
    공고 유형에 따라 서로 다른 표 묶음이 한 페이지에 모두 렌더링되고 화면에는 그중 하나만
    보인다(비어 있는 표는 "조회된 데이터가 없습니다" 한 줄로 남는다). 그래서 표를 순서로 집으면
    유형이 바뀔 때마다 엉뚱한 표를 읽는다 — 주택형별 표는 **헤더 이름**(주택형·전용면적)으로
    찾고, 열도 헤더 이름으로 집는다. 주택형별 표가 없는 유형(매입임대 등)은 빈 목록이 된다.
"""

from __future__ import annotations

import re

from bs4 import BeautifulSoup, Tag

# 목록 표에서 셀 순서로 읽는 필드 — 헤더(번호|유형|공고명|지역|첨부|게시일|마감일|상태|조회수)가 고정이다.
_LIST_CELL_FIELDS = (
    (1, "notice_type"),
    (3, "region"),
    (5, "posted_date"),
    (6, "deadline"),
    (7, "status"),
    (8, "view_count"),
)
_LIST_MIN_CELLS = 9

# 제목 링크의 data 속성 → 상세 요청 파라미터 이름.
_DETAIL_PARAM_ATTRS = (
    ("data-id1", "panId"),
    ("data-id2", "ccrCnntSysDsCd"),
    ("data-id3", "uppAisTpCd"),
    ("data-id4", "aisTpCd"),
)

# 주택형별 표를 알아보는 헤더 — 둘이 함께 있는 표만 그 표다.
_HOUSE_TABLE_MARKERS = ("주택형", "전용면적")

# 주택형별 표의 헤더 이름 → raw 필드명. 헤더에 단위·괄호가 붙어 있어 앞부분만 보고 맞춘다.
_HOUSE_COLUMNS = (
    ("주택형", "house_type"),
    ("전용면적", "exclusive_area"),
    ("세대수", "household_count"),
    ("금회공급", "supply_count"),
    ("임대보증금", "deposit"),
    ("월임대료", "monthly_rent"),
    ("인터넷청약", "internet_apply"),
)

_EMPTY_ROW_TEXT = "조회된 데이터가 없습니다"
_FILE_ID_PATTERN = re.compile(r"fileDownLoad\(\s*'(\d+)'\s*\)")


def parse_list(html: str, *, menu_id: str, menu_label: str) -> list[dict]:
    """목록 HTML 한 쪽을 공고 목록으로 파싱한다. 공고가 한 건도 없으면 빈 목록을 돌려준다 —
    쪽 넘김의 끝이 그 모습이라 구조 오류와 구분해야 한다."""
    soup = BeautifulSoup(html, "html.parser")
    links = soup.select("a.wrtancInfoBtn")
    if not links and soup.find("table") is None:
        raise RuntimeError("LH 공고 목록 표를 찾지 못함 — 페이지 구조가 바뀌었을 수 있음")

    items = []
    for link in links:
        row = link.find_parent("tr")
        if row is None:
            continue
        cells = row.find_all("td")
        if len(cells) < _LIST_MIN_CELLS:
            continue

        detail_params = {}
        for attribute, name in _DETAIL_PARAM_ATTRS:
            value = link.get(attribute)
            detail_params[name] = value.strip() if isinstance(value, str) else ""
        if not detail_params["panId"]:
            continue  # 공고 ID가 없으면 상세를 열 수도, dedup 키로 쓸 수도 없다

        item: dict = {
            "pan_id": detail_params["panId"],
            "detail_params": detail_params,
            "menu_id": menu_id,
            "notice_board": menu_label,
            "title": _notice_title(link),
        }
        for index, field in _LIST_CELL_FIELDS:
            item[field] = cells[index].get_text(" ", strip=True) or None
        items.append(item)
    return items


def parse_detail(html: str) -> dict:
    """상세 HTML에서 주택형별 공급 조건과 첨부파일 정보를 뽑는다."""
    soup = BeautifulSoup(html, "html.parser")
    return {
        "house_types": parse_house_types(soup),
        "attachments": parse_attachments(soup),
    }


def parse_house_types(source: str | BeautifulSoup) -> list[dict]:
    """주택형별 표 전부를 한 목록으로 평탄화해 반환한다. 공고 하나에 단지가 여러 개면 표도 여러
    개라서 표끼리 나누지 않는다 — 어느 표였는지보다 주택형 행 자체가 필요한 정보다."""
    soup = _soup(source)
    rows: list[dict] = []
    for table in soup.find_all("table"):
        headers = _header_texts(table)
        if not all(any(marker in header for header in headers) for marker in _HOUSE_TABLE_MARKERS):
            continue
        rows.extend(_house_rows(table, headers))
    return rows


def parse_attachments(source: str | BeautifulSoup) -> list[dict]:
    """첨부파일 목록 — 파일명과 다운로드에 필요한 파일 ID만 뽑는다(주소 조립은 `client.py`)."""
    soup = _soup(source)
    container = soup.find("div", class_="bbsV_atchmnfl")
    if not isinstance(container, Tag):
        return []

    attachments = []
    for link in container.find_all("a"):
        href = link.get("href")
        if not isinstance(href, str):
            continue
        matched = _FILE_ID_PATTERN.search(href)
        if matched is None:
            continue  # 바로보기·점자뷰어처럼 파일을 내려주지 않는 링크
        attachments.append(
            {"file_id": matched.group(1), "file_name": link.get_text(" ", strip=True) or None}
        )
    return attachments


def _soup(source: str | BeautifulSoup) -> BeautifulSoup:
    return source if isinstance(source, BeautifulSoup) else BeautifulSoup(source, "html.parser")


def _notice_title(link: Tag) -> str | None:
    """공고명. 제목에 "1일전" 같은 신규 표시가 덧붙어 있어 그 요소를 떼고 읽는다."""
    text_holder = link.find("span") or link
    for marker in text_holder.find_all("em"):
        marker.extract()
    return text_holder.get_text(" ", strip=True) or None


def _header_texts(table: Tag) -> list[str]:
    """표의 열 이름. `thead`만 본다 — 본문 행의 첫 칸도 `th`라서 함께 읽으면 열 수가 어긋난다."""
    head = table.find("thead")
    if not isinstance(head, Tag):
        return []
    return [cell.get_text(" ", strip=True) for cell in head.find_all("th")]


def _house_rows(table: Tag, headers: list[str]) -> list[dict]:
    """주택형별 표 본문을 헤더 이름으로 집어 행 목록으로 바꾼다."""
    body = table.find("tbody")
    if not isinstance(body, Tag):
        return []

    # 열 이름이 겹치는 경우가 있어(주택형 / 주택형안내) 먼저 나온 열을 쓰고 덮어쓰지 않는다.
    positions: dict[str, int] = {}
    for index, header in enumerate(headers):
        for prefix, field in _HOUSE_COLUMNS:
            if header.startswith(prefix) and field not in positions:
                positions[field] = index
                break

    rows = []
    for row in body.find_all("tr"):
        cells = row.find_all(["th", "td"])
        texts = [cell.get_text(" ", strip=True) for cell in cells]
        if not texts or _EMPTY_ROW_TEXT in " ".join(texts):
            continue
        parsed = {
            field: (texts[index] or None)
            for field, index in positions.items()
            if index < len(texts)
        }
        if parsed.get("house_type"):
            rows.append(parsed)
    return rows
