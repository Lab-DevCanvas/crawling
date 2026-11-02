"""
LH 청약플러스 수집 오케스트레이션 + `BaseCollector` 래퍼.

역할/범위: `client.py`(네트워크)와 `parser.py`(순수 파싱)를 엮는 얇은 층이다. 메뉴(임대·분양)마다
쪽을 넘겨 목록을 모으고, 공고마다 상세를 한 번 더 받아 주택형별 공급 조건을 합친 뒤 기간을
판정한다. 상세 주소와 첨부파일 주소를 조립하는 것도 여기다 — `parser.py`는 URL을 모른다.

상세까지 가는 이유: 보증금·월임대료·주택형·전용면적이 목록에는 전혀 없고 상세의 주택형별 표에만
있다. 목록 수준만 담으면 "무엇이 얼마에 몇 세대 나오는가"가 사라진다.

상세 요청 하나가 실패해도 그 공고를 버리지 않는다 — 목록 수준 정보(공고명·유형·지역·마감일)는
이미 확보했고, 공고 하나의 상세 오류로 그날 수집 전체를 잃는 것이 더 큰 손실이다.
"""

from __future__ import annotations

from src.collectors.base import BaseCollector
from src.collectors.housing.lh_apply import client, parser
from src.collectors.outcome import DetailTracker
from src.collectors.period import is_expired, judge_period, today_kst

# 쪽 넘김 상한 — 목록이 "공고중 + 최근 2개월"로 좁혀져 있어 정상적으로는 두세 쪽에서 끝난다.
_MAX_PAGES = 20


def crawl_lh_apply(tracker: DetailTracker) -> list[dict]:
    """임대·분양 두 메뉴의 공고 전체를 상세까지 합쳐 반환한다(마감·상세 실패 공고는 제외)."""
    today = today_kst()
    items = []
    for menu_id, menu_label in client.MENUS.items():
        for listed in _collect_menu(menu_id, menu_label):
            item = _build_item(listed, today, tracker)
            if item is not None and not is_expired(str(item["period_status"])):
                items.append(item)
    return items


def _collect_menu(menu_id: str, menu_label: str) -> list[dict]:
    """한 메뉴의 목록을 쪽이 빌 때까지 모은다. 같은 공고가 두 쪽에 걸쳐 나오면 뒤쪽을 버린다 —
    수집 중 새 공고가 올라와 쪽 경계가 밀리면 같은 공고가 두 번 나올 수 있다."""
    collected: list[dict] = []
    seen: set[str] = set()
    for curr_page in range(1, _MAX_PAGES + 1):
        listed = parser.parse_list(
            client.fetch_list_raw(menu_id, curr_page), menu_id=menu_id, menu_label=menu_label
        )
        if not listed:
            break
        fresh = [item for item in listed if item["pan_id"] not in seen]
        seen.update(item["pan_id"] for item in fresh)
        collected.extend(fresh)
        if not fresh:
            break
    return collected


def _build_item(listed: dict, today, tracker: DetailTracker) -> dict | None:
    """목록 항목 하나에 상세 정보와 기간 판정을 합쳐 raw 문서를 만든다. 상세를 못 받으면 `None`."""
    detail_params = listed.pop("detail_params")
    item = {"source": "lh_apply", **listed}
    item["detail_url"] = client.detail_url(item["menu_id"], detail_params)
    detail = tracker.fetch(
        str(item["pan_id"]), lambda: _fetch_detail(item["menu_id"], detail_params)
    )
    if detail is None:
        return None
    item.update(detail)

    raw_period = " ~ ".join(
        part for part in (item.get("posted_date"), item.get("deadline")) if part
    )
    item.update(
        judge_period(
            start=item.get("posted_date"),
            end=item.get("deadline"),
            today=today,
            raw_period_text=raw_period or None,
        )
    )
    return item


def _fetch_detail(menu_id: str, detail_params: dict[str, str]) -> dict:
    """상세의 주택형별 표와 첨부파일 링크."""
    detail = parser.parse_detail(client.fetch_detail_raw(menu_id, detail_params))

    return {
        "house_types": detail["house_types"],
        "attachments": [
            {
                "file_name": attachment["file_name"],
                "url": client.file_url(attachment["file_id"]),
            }
            for attachment in detail["attachments"]
        ],
    }


class LhApplyCollector(BaseCollector):
    """`crawl_lh_apply()`를 BaseCollector 인터페이스로 감싸는 얇은 래퍼."""

    source = "lh_apply"
    fetches_detail = True

    def fetch_today(self) -> list[dict]:
        return crawl_lh_apply(self.details)

    def fetch_all(self) -> list[dict]:
        # 목록 기본 조건이 이미 "지금 열려 있는 공고 전체"라 전체 조회와 오늘 조회가 같다
        # (패키지 __init__.py의 비고 참고).
        return self.fetch_today()
