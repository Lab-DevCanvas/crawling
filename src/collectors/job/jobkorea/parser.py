"""
잡코리아 응답의 **순수 파싱** — 네트워크 호출 없음. 입력(HTML/JSON 문자열)만으로 결과가 결정된다.

역할/범위: 이 모듈의 함수는 전부 원본 문자열을 받아 dict/list를 돌려주므로, 저장해 둔 fixture만으로
회귀 테스트할 수 있다(`tests/unit/test_jobkorea_parsing.py`). 네트워크 호출은 `client.py`,
직무 코드 테이블 캐싱은 `classification.py`, 이 둘을 엮는 오케스트레이션은 `collector.py`가 맡는다.

잡코리아 HTML 구조(파싱 근거):

    일간 상세 팝업 — `ul.filterList > li.AgiCntnts`
      첫 텍스트가 "시작"인 항목만 시작 공고다. 월간 달력 응답은 한 날짜의 앞 6건만 노출하고
      나머지를 `+N건`으로 줄이므로, 전체를 얻으려면 이 일간 응답을 파싱해야 한다.

    상세페이지
      <h2>회사명</h2>, 내용이 있는 첫 <h1>공고제목</h1>
      <span>시작일</span>/<span>마감일</span> → 부모의 다음 형제 div > span → "2026.08.13(목)"
      data-sentry-component="QualificationItem" → 경력
      data-sentry-component="RecruitmentItem"  → 근무지주소(지역부만 추출), 고용형태
      RSC 페이로드(self.__next_f.push)의 "jobClassificationCodes" → 직무 코드 배열
      대상 JOBS/POSITION_JOB/POSITION_JOB_POSITIONS → 기간·공통 조건·포지션별 조건·지원 URL
      이미지 본문은 텍스트로 추측하지 않는다.

일간 일정에서는 회사명/공고 ID/상세 링크만 얻을 수 있고, 제목·마감일·지역·경력·고용형태는
상세페이지를 따로 받아야 한다 — `collector.py`가 그 순서를 관리한다.
"""

from __future__ import annotations

import json
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from src.collectors.job.jobkorea.rsc import RSC_CHUNK, job_queries
from src.collectors.job.jobkorea.structured_detail import structured_detail

_DATE_RE = re.compile(r"(\d{4})\.(\d{2})\.(\d{2})")
_JOB_ID_RE = re.compile(r"GI_Read/(\d+)", re.IGNORECASE)
# 주소에서 지역명이 끝나는 지점 판별(숫자·도로명 접미사 등)
_ADDR_STOP_RE = re.compile(r"\d|로$|길$|대로$|번지$|호$|가$")


def parse_date(date_str: str) -> str | None:
    """'2026.08.13(목)' → '2026-08-13'. 날짜를 못 찾으면 None."""
    if not date_str:
        return None
    m = _DATE_RE.search(date_str.strip())
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return None


def extract_job_id(href: str) -> str | None:
    """상세 링크에서 공고 ID를 뽑는다. '/Recruit/GI_Read/12345?...' → '12345'."""
    m = _JOB_ID_RE.search(href)
    return m.group(1) if m else None


def extract_region(address: str) -> str | None:
    """주소에서 시/도 + 시/군/구(최대 3단어)만 남긴다.

    예: "경기 과천시 과천대로7다길 52 (갈현동) 광동과천타워" → "경기 과천시"
        "서울 강남구 테헤란로 ..."                          → "서울 강남구"
    """
    if not address:
        return None
    parts = address.split()
    region: list[str] = []
    for part in parts:
        if _ADDR_STOP_RE.search(part) or "(" in part:
            break
        region.append(part)
        if len(region) >= 3:
            break
    return " ".join(region) or None


def extract_qualification_items(soup: BeautifulSoup) -> dict:
    """data-sentry-component="QualificationItem" 요소를 label→value 딕셔너리로 만든다.

    HTML 구조:
        <div data-sentry-component="QualificationItem">
            <span class="min-w-[80px]">경력</span>
            <div class="flex items-center gap-[4px]">
                <span class="font-bold ...">신입·경력</span><span>(3년 미만)</span>
            </div>
        </div>
    """
    items = {}
    for el in soup.find_all(None, {"data-sentry-component": "QualificationItem"}):
        spans = el.find_all("span", recursive=False)
        label_span = spans[0] if spans else el.find("span")
        if not label_span:
            continue
        label = label_span.get_text(strip=True)
        value_el = label_span.find_next_sibling()
        value = value_el.get_text(strip=True) if value_el else ""
        if label and value:
            items[label] = value
    return items


def extract_recruitment_items(soup: BeautifulSoup) -> dict:
    """data-sentry-component="RecruitmentItem" 요소를 label→value 딕셔너리로 만든다.

    HTML 구조:
        <div data-sentry-component="RecruitmentItem">
            <span class="min-w-[80px]">고용형태</span>
            <div class="flex flex-wrap ...">정규직</div>
        </div>
    """
    items = {}
    for el in soup.find_all(None, {"data-sentry-component": "RecruitmentItem"}):
        children = [c for c in el.children if getattr(c, "name", None)]
        if len(children) < 2:
            continue
        label = children[0].get_text(strip=True)
        value = children[1].get_text(strip=True)
        if label and value:
            items[label] = value
    return items


def parse_classification_table(raw_json: str) -> dict:
    """직무 코드 테이블 원본 JSON을 {코드: 직무명} 룩업 딕셔너리로 변환한다.

    코드 예: "4010000128" → "경영지원"
    """
    raw = json.loads(raw_json)
    return {code: entry["name"] for code, entry in raw.items() if "name" in entry}


def extract_job_category(html_text: str, classification: dict) -> list:
    """상세페이지 RSC 페이로드의 jobClassificationCodes를 직무명 목록으로 변환한다.

    React Query 캐시 구조: "category": {"jobClassificationCodes": ["4010000128", ...], ...}
    룩업 테이블에 없는 코드는 버린다(테이블이 비어 있으면 빈 목록).
    """
    codes: list = []
    for m in RSC_CHUNK.finditer(html_text):
        try:
            inner = json.loads('"' + m.group(1) + '"')
        except (ValueError, UnicodeDecodeError):
            continue

        idx = inner.find('"jobClassificationCodes"')
        if idx == -1:
            continue
        arr_start = inner.find("[", idx)
        if arr_start == -1:
            continue
        try:
            codes, _ = json.JSONDecoder().raw_decode(inner, arr_start)
            break  # 첫 번째 매칭만 사용
        except ValueError:
            continue

    return [classification[c] for c in codes if c in classification]


def extract_application_url(html_text: str, job_id: str | None = None) -> str | None:
    """대상 공고의 RSC 쿼리에서 홈페이지 지원 주소를 읽는다.

    추천 공고는 보지 않는다. 지원 방식이 확인된 비홈페이지 공고만 None을 반환하고,
    구조 누락·잘못된 URL·복수 목적지는 실패시켜 미확인과 주소 없음을 구분한다.
    분할된 RSC 청크는 합친 뒤 React Query 배열을 디코딩한다.
    """
    try:
        selected = job_queries(html_text, job_id)
        if "POSITION_JOB" in selected:
            reception = selected["POSITION_JOB"]["reception"]
            types = reception["applicationTypes"]
            if not isinstance(types, list) or not types:
                raise ValueError("지원 방식이 없다")
            urls = (
                [reception["applicationOption"]["homepageApplicationOption"]["url"]]
                if "HOMEPAGE" in types
                else []
            )
        else:
            options = selected["JOBS"]["base"]["reception"]["receptionOptions"]
            if not isinstance(options, list) or not options:
                raise ValueError("지원 방식이 없다")
            urls = []
            for option in options:
                if not isinstance(option["type"], str) or not option["type"]:
                    raise ValueError("지원 방식이 없다")
                if option["type"] == "HOMEPAGE":
                    contents = option["contents"]
                    if not isinstance(contents, list) or not contents:
                        raise ValueError("홈페이지 주소가 없다")
                    urls.extend(contents)
        valid = set()
        for url in urls:
            if not isinstance(url, str) or not url.strip():
                raise ValueError("홈페이지 주소가 없다")
            url = url.strip()
            parts = urlsplit(url)
            if (
                parts.scheme not in ("http", "https")
                or not parts.hostname
                or parts.username
                or parts.password
                or any(char.isspace() or ord(char) < 32 for char in url)
            ):
                raise ValueError("홈페이지 주소 형식 오류")
            valid.add(url)
        if len(valid) > 1:
            raise ValueError("홈페이지 주소가 여러 개다")
        return next(iter(valid), None)
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise RuntimeError("잡코리아 지원 정보 확인 실패") from exc


def empty_detail() -> dict:
    """상세페이지 파싱 결과의 기본값(모든 필드가 비어 있음)."""
    return {
        "company": None,
        "title": None,
        "start_date": None,
        "deadline": None,
        "location": None,
        "experience": None,
        "employment_type": None,
        "job_category": [],
        "application_url": None,
        "detail_text": None,
        "positions": [],
        "position_count": None,
    }


def description_frame(soup: BeautifulSoup) -> tuple[str, list[str]]:
    """상세 설명 프레임의 본문과 이미지만 읽는다. 부모 문서의 로고는 제외한다."""
    frame = soup.select_one('iframe[data-sentry-component="PositionDescriptionFrame"][srcdoc]')
    if not frame:
        return "", []
    doc = BeautifulSoup(str(frame["srcdoc"]), "lxml")
    for node in doc.select("script,style,noscript,template"):
        node.decompose()
    urls = list(
        dict.fromkeys(
            str(i["src"]).strip()
            for i in doc.select("img[src]")
            if str(i["src"]).startswith("https://")
        )
    )
    return doc.get_text("\n", strip=True), urls


def _labelled_date(soup: BeautifulSoup, label: str) -> str | None:
    """`시작일`·`마감일` 글자 옆 칸의 날짜. 구조가 다르면 없는 것으로 본다."""
    span = next((one for one in soup.find_all("span") if one.get_text(strip=True) == label), None)
    label_container = span.parent if span else None  # <div class="flex-none">
    date_container = label_container.find_next_sibling("div") if label_container else None
    date_span = date_container.find("span") if date_container else None
    return date_span.get_text(strip=True) if date_span else None


#: 화면에서 읽은 값이 있어도 구조화된 값으로 바꾸는 칸. 화면은 여러 직무를 섞어 보여 준다.
_STRUCTURED_FIRST = ("job_category", "positions", "position_count", "detail_text")


def _prefer_structured(result: dict, structured: dict) -> None:
    """페이지에 함께 실려 온 구조화 값으로 빈 칸을 채우고 지역 이름을 맞춘다."""
    for key, value in structured.items():
        if value in (None, [], ""):
            continue
        if not result.get(key) or key in _STRUCTURED_FIRST:
            result[key] = value
    if result.get("location"):
        result["location"] = " · ".join(
            extract_region(value) or value for value in result["location"].split(" · ")
        )


def parse_detail(html_text: str, classification: dict, job_id: str | None = None) -> dict:
    """상세페이지 HTML에서 공고 필드 전체를 추출한다.

    반환 키는 empty_detail()과 같다. 다중 포지션의 조건을 공고 전체 조건으로 합치지 않는다.
    찾지 못한 필드는 `empty_detail()`의 기본값 그대로 남는다.
    """
    result = empty_detail()
    soup = BeautifulSoup(html_text, "lxml")

    # ── 직무 (job_category): RSC 페이로드에서 추출 ──
    result["job_category"] = extract_job_category(html_text, classification)

    # ── 회사명: 첫 번째 h2 ────────────────────────────────────
    h2 = soup.find("h2")
    if h2:
        result["company"] = h2.get_text(strip=True) or None

    # ── 공고 제목: 내용이 있는 첫 h1 ──────────────────────────
    for h1 in soup.find_all("h1"):
        txt = h1.get_text(strip=True)
        if txt:
            result["title"] = txt
            break

    if result["title"]:
        result["application_url"] = extract_application_url(html_text, job_id)

    # ── 날짜: span("시작일"/"마감일") → 다음 형제 div > span ──
    for label, key in (("시작일", "start_date"), ("마감일", "deadline")):
        if written := _labelled_date(soup, label):
            result[key] = parse_date(written)

    # ── 자격 조건 (QualificationItem) ────────────────────────
    qual = extract_qualification_items(soup)
    if qual.get("경력"):
        result["experience"] = qual["경력"]

    # ── 모집 요강 (RecruitmentItem) ───────────────────────────
    recruit = extract_recruitment_items(soup)
    if recruit.get("근무지주소"):
        result["location"] = extract_region(recruit["근무지주소"])
    if recruit.get("고용형태"):
        result["employment_type"] = recruit["고용형태"]

    try:
        queries = job_queries(html_text, job_id)
        if queries:
            _prefer_structured(result, structured_detail(queries, classification))
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError("잡코리아 상세 구조 확인 실패") from exc
    text, urls = description_frame(soup)
    if urls:
        result["body_image_urls"] = urls
    if not result.get("detail_text") and len(text) >= 80:
        result["detail_text"] = text
    return result


def parse_day(html_text: str, base_url: str) -> list[dict]:
    """일간 상세 HTML에서 `시작` 일정만 전부 추출한다.

    `base_url`은 상대 링크(href)를 절대 URL로 만들 기준이다 — 네트워크 관심사인 엔드포인트 URL을
    이 순수 모듈에 복사해 두지 않기 위해 인자로 받는다(`client.CALENDAR_DAY_URL`).
    """
    try:
        soup = BeautifulSoup(html_text, "lxml")
    except Exception as e:
        raise RuntimeError(f"HTML 파싱 실패: {e}") from e

    schedule_list = soup.select_one("ul.filterList")
    if schedule_list is None:
        raise RuntimeError(".filterList 일간 일정 목록 없음 (HTML 구조 변경 의심)")

    start_entries: list[dict] = []
    for item in schedule_list.select("li.AgiCntnts"):
        texts = list(item.stripped_strings)
        if not texts or texts[0] != "시작":
            continue

        a_tag = item.select_one(".coTit a[href*='GI_Read']")
        if a_tag is None:
            a_tag = item.select_one("a[href*='GI_Read']")
        if a_tag is None:
            continue

        href_attr = a_tag.get("href", "")
        href = href_attr if isinstance(href_attr, str) else ""
        detail_url = urljoin(base_url, href) if href else None
        company = a_tag.get_text(strip=True)

        start_entries.append(
            {
                "company": company or None,
                "job_id": extract_job_id(href),
                "detail_url": detail_url,
            }
        )

    return start_entries
