"""
요즘것들(allforyoung.com) 대외활동 목록 수집 (공모전 제외 — 원 요청 항목 ①)

방식: https://www.allforyoung.com/posts/activity 목록 페이지의 React Server Component(RSC)
스트리밍 페이로드(`self.__next_f.push([1, "..."])`)에서 react-query dehydrated 상태를 파싱
+ 상세페이지(https://www.allforyoung.com/posts/{id})의 동일 패턴 페이로드 파싱. jobkorea.py의
`_extract_job_category()`와 같은 방식(정규식으로 청크를 찾고 JSONDecoder.raw_decode로 객체 하나만
안전하게 뜯어냄)을 재사용한다.

페이지 HTML(RSC 스트리밍 페이로드)에 데이터가 이미 포함돼 있어 별도 API 호출이 필요 없다.

추출 필드(목록): id, category, title, organization, dday, tags, is_expired(사이트가 직접 제공)
추출 필드(상세): title, organization, start_date/end_at(ISO 날짜), apply_url, description(사이트가
이미 요약해서 제공하는 평문 텍스트), tags

상세 HTML에 텍스트가 있어도 본문 이미지 주소를 body_image_urls에 보존한다.

실행법:
    cd <저장소 루트>
    pip install -r requirements.txt
    python -m src.collectors.activity.allforyoung

필요 환경변수: 없음(공개 페이지)

출력: 수집 결과는 호출자(`src/core/services/collection/crawl_runner.py`)가 MongoDB에 적재한다.
      `COLLECTOR_SAVE_LOCAL_JSON=1`일 때만 디버그용으로
      src/collectors/activity/allforyoung/res/results_YYYY-MM-DD.json에도 남긴다(커밋하지 않는다).

비고: 목록 페이지 첫 화면(1페이지)에 담긴 항목만 조회한다(페이지네이션 파라미터는 미조사).
fetch_all()은 fetch_today()와 동일 — TODO: 페이지네이션 확장 여지. type="ad"(광고) 항목은 실제
공고가 아니므로 목록 단계에서 제외한다.

기간 판정: 목록에는 `is_expired`(불리언)와 `dday`(상대 텍스트, 예: "D-7", "상시")만 있고 정확한
날짜가 없다. 상세페이지의 `start_date`/`end_at`(ISO 날짜)이 확보되면 그것으로 기간을 재판정하고,
상세를 받지 못한 항목은 이번 회차에 저장하지 않는다(`src/collectors/outcome.py`).

출력 데이터 구조 예시(필드별 의미 포함):
{
  "source": "allforyoung",              // 고정값 — 데이터 출처 식별자
  "post_id": "85702",                   // 요즘것들 내부 게시글 ID
  "title": "...",                       // 활동 제목
  "organization": "...",                // 주최기관명
  "detail_url": "https://...",          // 상세페이지 링크
  "apply_url": "https://...",           // (상세) 실제 지원/신청 링크(없으면 null)
  "description": "...",                 // (상세, 없으면 목록의 dday/tags만으로 대체 안 함 — null 허용) 본문 요약
  "tags": ["취업/창업/인턴"],             // 목록/상세 공통 — 사이트가 부여한 태그명 목록
  "raw_dday": "D-7",                    // 목록의 원본 D-day 텍스트(참고용 원본 보존)
  "period_status": "ongoing",           // 기간 판정 결과 — src/collectors/period.py 참고
  "period_start": "2026-07-30",         // 판정된 시작일(ISO, 상세의 start_date 기반, 없으면 null)
  "period_end": "2026-08-31",           // 판정된 종료일(ISO, 상세의 end_at 기반) — 오늘 이전이면 expired로 제외됨
  "period_basis": "end_date",           // 위 판정을 내린 근거
  "raw_period_text": "상시"              // 판정 근거가 된 원본 텍스트(raw_dday와 동일한 값이 들어감)
}
"""

import json
import re

from bs4 import BeautifulSoup

from src.collectors import http as collector_http
from src.collectors.base import BaseCollector
from src.collectors.contest.detail_text import body_fields
from src.collectors.http import DEFAULT_HEADERS
from src.collectors.period import has_always_open_hint, is_expired, judge_period, today_kst
from src.shared.errors.collection import FailureKind, ItemDetailError

LIST_URL = "https://www.allforyoung.com/posts/activity"
DETAIL_URL_TMPL = "https://www.allforyoung.com/posts/{id}"

_RSC_CHUNK_RE = re.compile(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)', re.DOTALL)


def _iter_rsc_chunks(html_text: str):
    """페이지의 모든 RSC 스트리밍 청크를 디코드해 순회한다(jobkorea.py의 동일 패턴 재사용)."""
    for raw in _RSC_CHUNK_RE.findall(html_text):
        try:
            yield json.loads('"' + raw + '"')
        except (ValueError, UnicodeDecodeError):
            continue


def _extract_json_after(chunk_text: str, marker: str):
    """chunk_text 안에서 marker가 시작하는 지점부터 JSON 객체 하나를 안전하게 디코드한다
    (jobkorea.py의 _extract_job_category()와 동일한 raw_decode 접근)."""
    idx = chunk_text.find(marker)
    if idx == -1:
        return None
    try:
        obj, _ = json.JSONDecoder().raw_decode(chunk_text, idx)
        return obj
    except ValueError:
        return None


def editor_fields(payload: dict) -> dict:
    """HTML이 참조값이면 편집기 노드에서 글과 이미지 주소를 순서대로 읽는다."""
    html = payload.get("content_html")
    if isinstance(html, str) and html.strip() and not re.fullmatch(r"\$[a-zA-Z0-9]+", html.strip()):
        return body_fields(BeautifulSoup(html, "html.parser"), "description")
    stack = [payload.get("content")]
    parts = []
    urls = []
    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        if node.get("type") == "text" and isinstance(node.get("text"), str):
            parts.append(node["text"])
        if node.get("type") == "image":
            url = (node.get("attrs") or {}).get("src")
            if isinstance(url, str) and url.startswith("https://"):
                urls.append(url)
        children = node.get("content")
        if isinstance(children, list):
            stack.extend(reversed(children))
    text = "\n".join(parts).strip()
    if not urls:
        return {"description": text or None}
    return {"description": text or None, "body_image_urls": list(dict.fromkeys(urls))}


class AllforyoungCollector(BaseCollector):
    source = "allforyoung"
    fetches_detail = True

    def _fetch_list_raw(self) -> str:
        resp = collector_http.get(LIST_URL, source=self.source, headers=DEFAULT_HEADERS)
        resp.raise_for_status()
        return resp.text

    def _parse_list(self, html: str) -> list[dict]:
        """목록 RSC 페이로드 파싱만 하는 순수 함수 — 네트워크 호출 없음."""
        for chunk in _iter_rsc_chunks(html):
            obj = _extract_json_after(chunk, '{"success":true,"data":[')
            if obj is None or "data" not in obj:
                continue

            items = []
            for entry in obj["data"]:
                if entry.get("type") == "ad":
                    continue  # 광고 슬롯 — 실제 공고 아님
                data = entry.get("data") or {}
                post_id = data.get("id")
                tags = [t.get("name") for t in (data.get("tags") or []) if t.get("name")]
                raw_dday = data.get("dday")
                period = judge_period(
                    always_open_hint=has_always_open_hint(raw_dday),
                    today=today_kst(),
                    raw_period_text=raw_dday,
                )
                if data.get("is_expired"):
                    period["period_status"] = "expired"
                item = {
                    "source": self.source,
                    "post_id": str(post_id) if post_id is not None else None,
                    "title": data.get("title"),
                    "organization": data.get("organization"),
                    "detail_url": DETAIL_URL_TMPL.format(id=post_id) if post_id else None,
                    "apply_url": None,
                    "description": None,
                    "tags": tags or None,
                    "raw_dday": raw_dday,
                }
                item.update(period)
                items.append(item)
            return items

        raise RuntimeError(
            "요즘것들 목록 RSC 페이로드를 찾지 못함 — 페이지 구조가 바뀌었을 수 있음"
        )

    def _fetch_list(self) -> list[dict]:
        return self._parse_list(self._fetch_list_raw())

    def _fetch_detail_raw(self, post_id: str) -> str:
        url = DETAIL_URL_TMPL.format(id=post_id)
        return collector_http.get_detail(url, source=self.source, headers=DEFAULT_HEADERS).text

    def _parse_detail(self, html: str, post_id: str) -> dict:
        """상세페이지 RSC 페이로드 파싱만 하는 순수 함수 — 네트워크 호출 없음. 구조가 다르면 예외를 던진다."""
        for chunk in _iter_rsc_chunks(html):
            data = _extract_json_after(chunk, f'{{"success":true,"data":{{"id":{post_id}')
            if data is None:
                continue
            payload = data.get("data") or {}
            tags = [t.get("name") for t in (payload.get("tags") or []) if t.get("name")]
            period = judge_period(
                start=payload.get("start_date"), end=payload.get("end_at"), today=today_kst()
            )
            result = {
                "apply_url": payload.get("apply_url") or None,
                "description": payload.get("description") or None,
                "tags": tags or None,
            }
            editor = editor_fields(payload)
            if not str(payload.get("description") or "").strip():
                result.update(editor)
            elif editor.get("body_image_urls"):
                result["body_image_urls"] = editor["body_image_urls"]
            result.update(period)
            return result

        raise ItemDetailError(FailureKind.PERMANENT, "RSC 페이로드에서 상세를 찾지 못했다")

    def _fetch_detail(self, item: dict) -> dict:
        post_id = item["post_id"]
        return self._parse_detail(self._fetch_detail_raw(post_id), post_id)

    def _fetch(self) -> list[dict]:
        items = self._fetch_list()
        # 목록 단계(is_expired/dday)에서 이미 마감으로 판정된 항목은 상세 요청을 생략한다.
        alive = [item for item in items if not is_expired(item["period_status"])]
        complete = self.details.enrich(alive, lambda i: str(i["post_id"]), self._fetch_detail)
        return [item for item in complete if not is_expired(item["period_status"])]

    def fetch_today(self) -> list[dict]:
        """/posts/activity 첫 화면(1페이지)에 담긴 항목 중 마감되지 않은 것만 상세 보강해 조회한다."""
        return self._fetch()

    def fetch_all(self) -> list[dict]:
        """TODO: 페이지네이션 미구현 — 현재는 fetch_today()와 동일하게 첫 화면만 반환."""
        return self._fetch()
