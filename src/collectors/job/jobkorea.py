"""
잡코리아 신입공채 달력 크롤러

방식: httpx + BeautifulSoup (정적 HTML, JS 렌더링 불필요)

HTML 구조 분석 결과:
    <table class="calForm">
      <tbody>
        <tr>
          <td>
            <dl>
              <div class="today">   ← 오늘 날짜에만 .today 클래스 (서버 렌더링)
                <dt class="thursday">
                  <span class="cal-day">13</span>
                </dt>
                <dd>
                  <span class="start-day">시작</span>
                  <a href="https://www.jobkorea.co.kr/Recruit/GI_Read/{id}?...">회사명</a>
                </dd>
                <dd>
                  <span class="deadline-day opacity">마감</span>
                  <a class="opacity" href="...">회사명</a>
                </dd>
              </div>
            </dl>
          </td>
        </tr>
      </tbody>
    </table>

구분 방식:
    - 시작 공고: <span class="start-day"> (opacity 없음)
    - 마감 공고: <span class="deadline-day opacity">

달력에서 얻을 수 없는 데이터 (상세페이지 요청 필요):
    - 공고 제목(title)
    - 마감일(deadline)
    - 시작일(start_date) — 날짜 셀에서 추론 가능하지만 상세페이지에서 정확히 확인
    - 지역(location), 경력(experience), 고용형태(employment_type)

잡코리아 상세페이지 구조:
    - <h2>회사명</h2>
    - <h1>공고제목</h1>  (두 번째 h1이 실제 제목)
    - <span>시작일</span> → 다음 형제 div > span → "2026.08.13(목)"
    - <span>마감일</span> → 다음 형제 div > span → "2026.08.19(수)"
    - data-sentry-component="QualificationItem" → label + value 쌍
        경력 → experience
    - data-sentry-component="RecruitmentItem" → label + value 쌍
        근무지주소 → location (지역부만 추출)
        고용형태  → employment_type

실행법(2026-08-24 JobkoreaCollector 추가 — BaseCollector 패턴 통일):
    cd Project/crawling
    pip install -r requirements.txt
    python src/collectors/job/jobkorea.py

필요 환경변수: 없음(공개 페이지)

출력: src/collectors/job/res/results_YYYY-MM-DD.json

비고: crawl_jobkorea(target_date) 자체는 그대로 유지한다(로직 변경 없음). JobkoreaCollector는
BaseCollector 인터페이스로 감싸는 얇은 래퍼일 뿐이다. fetch_all은 달력이 월 단위 조회라 fetch_today와
동일하게 둔다(TODO: 여러 날짜/월 순회로 확장 가능).

네트워크 호출(_fetch_calendar_raw/_fetch_detail_raw/_fetch_classification_table_raw)과 순수 파싱
(_parse_calendar/_parse_detail/_parse_classification_table)을 분리했다 — 파싱 함수는
fixture(tests/fixtures/jobkorea_*)로 회귀 테스트된다(tests/unit/test_jobkorea_parsing.py).
"""

import json
import os
import re
import sys
from datetime import date
from typing import Optional

import httpx
from bs4 import BeautifulSoup, Tag

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))

from src.collectors.base import BaseCollector  # noqa: E402
from src.collectors.period import today_kst  # noqa: E402

CALENDAR_URL = "https://www.jobkorea.co.kr/Starter/calendar/sub/month"

# 직무 코드→이름 룩업 테이블 (CDN에서 한 번만 로드)
_CLASSIFICATION_URL = (
    "https://cdn-assets.jobkorea.co.kr/code/client/"
    "job_classification_subcategory-jobkorea-active-visible-code-name-mappingCode-mappingParentCode.json"
)
_JOB_CLASSIFICATION: dict = {}  # {code_str: name_str}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

_DATE_RE = re.compile(r"(\d{4})\.(\d{2})\.(\d{2})")
_JOB_ID_RE = re.compile(r"GI_Read/(\d+)")
# 주소에서 지역명 종료 지점 판별 (숫자·도로명 등)
_ADDR_STOP_RE = re.compile(r"\d|로$|길$|대로$|번지$|호$|가$")


def _parse_date(date_str: str) -> Optional[str]:
    """'2026.08.13(목)' → '2026-08-13'"""
    if not date_str:
        return None
    m = _DATE_RE.search(date_str.strip())
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return None


def _extract_job_id(href: str) -> Optional[str]:
    m = _JOB_ID_RE.search(href)
    return m.group(1) if m else None


def _extract_region(address: str) -> Optional[str]:
    """
    주소에서 시/도 + 시/군/구 (최대 3단어) 추출.

    예: "경기 과천시 과천대로7다길 52 (갈현동) 광동과천타워" → "경기 과천시"
        "서울 강남구 테헤란로 ..."                         → "서울 강남구"
    """
    if not address:
        return None
    parts = address.split()
    region = []
    for part in parts:
        if _ADDR_STOP_RE.search(part) or "(" in part:
            break
        region.append(part)
        if len(region) >= 3:
            break
    return " ".join(region) or None


def _extract_qualification_items(soup: BeautifulSoup) -> dict:
    """
    data-sentry-component="QualificationItem" 요소에서 label→value 딕셔너리 추출.

    HTML 구조:
        <div data-sentry-component="QualificationItem">
            <span class="min-w-[80px]">경력</span>
            <div class="flex items-center gap-[4px]">
                <span class="font-bold ...">신입·경력</span>
                <span>(3년 미만)</span>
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


def _extract_recruitment_items(soup: BeautifulSoup) -> dict:
    """
    data-sentry-component="RecruitmentItem" 요소에서 label→value 딕셔너리 추출.

    HTML 구조:
        <div data-sentry-component="RecruitmentItem">
            <span class="min-w-[80px]">고용형태</span>
            <div class="flex flex-wrap ...">...</div>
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


def _fetch_classification_table_raw() -> str:
    """CDN에서 직무 코드→이름 룩업 테이블 원본 JSON을 가져온다. 네트워크 호출만 하며 파싱은 하지 않는다."""
    resp = httpx.get(_CLASSIFICATION_URL, headers=HEADERS, timeout=15, follow_redirects=True)
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code}")
    return resp.text


def _parse_classification_table(raw_json: str) -> dict:
    """CDN 원본 JSON을 {code: name} 룩업 딕셔너리로 변환. 순수 함수 — 네트워크 호출 없음.

    코드 예: "4010000128" → "경영지원"
    """
    raw = json.loads(raw_json)
    return {code: entry["name"] for code, entry in raw.items() if "name" in entry}


def _load_classification_table() -> None:
    """잡코리아 CDN에서 직무 코드→이름 룩업 테이블을 로드 (최초 1회, 전역 캐시)."""
    global _JOB_CLASSIFICATION
    if _JOB_CLASSIFICATION:
        return
    try:
        raw_json = _fetch_classification_table_raw()
        _JOB_CLASSIFICATION = _parse_classification_table(raw_json)
        print(f"[JobKorea] 직무 코드 테이블 로드: {len(_JOB_CLASSIFICATION)}개")
    except Exception as e:
        print(f"[JobKorea] WARN: 직무 코드 테이블 로드 실패: {e}")


def _extract_job_category(html_text: str, classification: dict) -> list:
    """
    상세페이지 RSC 페이로드에서 jobClassificationCodes 배열을 추출하고,
    직무 코드 룩업 테이블(classification)로 코드 → 직무명으로 변환해 반환. 순수 함수.

    React Query 캐시 구조:
        "category": {"jobClassificationCodes": ["4010000128", ...], ...}
    """
    codes: list = []
    for m in re.finditer(
        r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)',
        html_text,
        re.DOTALL,
    ):
        try:
            inner = json.loads('"' + m.group(1) + '"')
        except Exception:
            continue

        idx = inner.find('"jobClassificationCodes"')
        if idx == -1:
            continue
        arr_start = inner.find('[', idx)
        if arr_start == -1:
            continue
        try:
            codes, _ = json.JSONDecoder().raw_decode(inner, arr_start)
            break  # 첫 번째 매칭만 사용
        except Exception:
            continue

    return [classification[c] for c in codes if c in classification]


def _empty_detail() -> dict:
    """상세페이지 파싱 결과의 기본값(모든 필드 비어있음)."""
    return {
        "company": None,
        "title": None,
        "start_date": None,
        "deadline": None,
        "location": None,
        "experience": None,
        "employment_type": None,
        "job_category": [],
    }


def _parse_detail(html_text: str, classification: dict) -> dict:
    """
    잡코리아 상세페이지 HTML에서 모든 필드 추출. 순수 함수 — 네트워크 호출 없음.

    반환 키: company, title, start_date, deadline, location, experience, employment_type, job_category
    """
    result = _empty_detail()
    soup = BeautifulSoup(html_text, "lxml")

    # ── 직무 (job_category): __NEXT_F.push RSC 페이로드에서 추출 ──
    result["job_category"] = _extract_job_category(html_text, classification)

    # ── 회사명: 첫 번째 h2 ────────────────────────────────────
    h2 = soup.find("h2")
    if h2:
        result["company"] = h2.get_text(strip=True) or None

    # ── 공고 제목: 내용이 있는 h1 ─────────────────────────────
    for h1 in soup.find_all("h1"):
        txt = h1.get_text(strip=True)
        if txt:
            result["title"] = txt
            break

    # ── 날짜: span("시작일"/"마감일") → 다음 형제 div > span ──
    for label, key in (("시작일", "start_date"), ("마감일", "deadline")):
        for span in soup.find_all("span"):
            if span.get_text(strip=True) != label:
                continue
            label_container = span.parent          # <div class="flex-none">
            if label_container is None:
                break
            date_container = label_container.find_next_sibling("div")
            if date_container is None:
                break
            date_span = date_container.find("span")
            if date_span:
                result[key] = _parse_date(date_span.get_text(strip=True))
            break

    # ── 자격 조건 (QualificationItem) ────────────────────────
    qual = _extract_qualification_items(soup)
    if qual.get("경력"):
        result["experience"] = qual["경력"]

    # ── 모집 요강 (RecruitmentItem) ───────────────────────────
    recruit = _extract_recruitment_items(soup)
    if recruit.get("근무지주소"):
        result["location"] = _extract_region(recruit["근무지주소"])
    if recruit.get("고용형태"):
        result["employment_type"] = recruit["고용형태"]

    return result


def _fetch_detail_raw(url: str) -> str:
    """상세페이지 HTML 원본을 가져온다. 네트워크 호출만 하며 파싱은 하지 않는다."""
    resp = httpx.get(url, headers=HEADERS, timeout=20, follow_redirects=True)
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code}")
    return resp.text


def _fetch_detail(url: str) -> dict:
    """잡코리아 상세페이지를 조회해 모든 필드를 추출한다. 실패 시 예외를 삼키고 빈 값을 반환한다."""
    _load_classification_table()
    try:
        html_text = _fetch_detail_raw(url)
    except httpx.TimeoutException:
        print(f"  [JobKorea] WARN: 상세페이지 타임아웃: {url}")
        return _empty_detail()
    except httpx.RequestError as e:
        print(f"  [JobKorea] WARN: 상세페이지 요청 실패: {e}")
        return _empty_detail()
    except RuntimeError as e:
        print(f"  [JobKorea] WARN: 상세페이지 {e}: {url}")
        return _empty_detail()

    return _parse_detail(html_text, _JOB_CLASSIFICATION)


def _find_today_div(soup: BeautifulSoup, target_day: str) -> Optional[Tag]:
    """
    target_day 날짜 셀 div를 찾는다.

    전략 1: .today 클래스가 target_day와 일치할 때만 사용
             (.today는 서버가 실제 오늘 날짜에 렌더링 — 과거/미래 날짜 조회 시 불일치)
    전략 2: .cal-day 텍스트가 target_day인 요소의 부모 div
    """
    today_div = soup.select_one(".today")
    if today_div is not None:
        cal_day = today_div.select_one(".cal-day")
        if cal_day and cal_day.get_text(strip=True) == target_day:
            return today_div

    # 날짜 번호로 직접 찾기 (target_date가 오늘이 아닌 경우 포함)
    for cal_day_span in soup.select(".cal-day"):
        if cal_day_span.get_text(strip=True) == target_day:
            dt = cal_day_span.parent
            if dt is None:
                continue
            container = dt.parent
            if container is not None and container.name == "div":
                return container

    return None


def _fetch_calendar_raw(url: str) -> str:
    """달력 페이지(월 단위) HTML 원본을 가져온다. 네트워크 호출만 하며 파싱은 하지 않는다."""
    print(f"[JobKorea] 달력 요청: {url}")

    try:
        resp = httpx.get(url, headers=HEADERS, timeout=20)
    except httpx.TimeoutException:
        raise RuntimeError("요청 타임아웃")
    except httpx.RequestError as e:
        raise RuntimeError(f"HTTP 요청 실패: {e}")

    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code} 응답")

    return resp.text


def _parse_calendar(html_text: str, target_day: str) -> list[dict]:
    """
    달력 페이지 원본 HTML에서 target_day(일)에 시작하는 공고 목록(company/job_id/detail_url)을 추출.
    순수 함수 — 네트워크 호출 없음, 입력(html_text)만으로 결과가 결정된다.
    """
    try:
        soup = BeautifulSoup(html_text, "lxml")
    except Exception as e:
        raise RuntimeError(f"HTML 파싱 실패: {e}")

    if not soup.select_one(".calForm"):
        raise RuntimeError(".calForm 테이블 없음 (HTML 구조 변경 의심)")

    today_div = _find_today_div(soup, target_day)
    if today_div is None:
        raise RuntimeError(f"{target_day}일 날짜 영역을 찾지 못했습니다")

    # ── 달력에서 시작 공고 추출 ───────────────────────────────
    start_entries: list[dict] = []
    for dd in today_div.select("dd"):
        span = dd.select_one("span")
        a_tag = dd.select_one("a")
        if span is None or a_tag is None:
            continue

        classes = span.get_attribute_list("class")
        if "start-day" not in classes:
            continue
        if "opacity" in classes:
            continue

        href_attr = a_tag.get("href", "")
        href = href_attr if isinstance(href_attr, str) else ""
        company = a_tag.get_text(strip=True)
        job_id = _extract_job_id(href)

        start_entries.append({
            "company": company or None,
            "job_id": job_id,
            "detail_url": href or None,
        })

    return start_entries


def crawl_jobkorea(target_date: date) -> list[dict]:
    """
    잡코리아 신입공채 달력에서 target_date 에 시작하는 공고를 반환.

    달력에서 구할 수 없는 필드는 상세페이지에서 가져온다:
        title, deadline, location, experience, employment_type
    """
    sel_date = target_date.strftime("%Y%m01")
    target_day = str(target_date.day)
    url = f"{CALENDAR_URL}?Sel_Date={sel_date}"

    raw_html = _fetch_calendar_raw(url)
    start_entries = _parse_calendar(raw_html, target_day)

    if not start_entries:
        print(f"[JobKorea] INFO: {target_date}에 시작하는 공고 없음")
        return []

    print(f"[JobKorea] 달력에서 시작 공고 {len(start_entries)}개 발견, 상세페이지 조회 시작...")

    results: list[dict] = []
    seen: set[str] = set()

    for entry in start_entries:
        dedup_key = entry["job_id"] or entry["detail_url"]
        if dedup_key in seen:
            continue
        seen.add(dedup_key)

        detail: dict = {}
        if entry["detail_url"]:
            detail = _fetch_detail(entry["detail_url"])
            print(
                f"  [JobKorea] ID={entry['job_id']} "
                f"회사={detail.get('company') or entry['company']} "
                f"제목={detail.get('title', '(없음)')} "
                f"지역={detail.get('location')} "
                f"경력={detail.get('experience')}"
            )

        results.append({
            "source": "jobkorea",
            "source_job_id": entry["job_id"],
            "company": detail.get("company") or entry["company"],
            "title": detail.get("title"),
            "start_date": detail.get("start_date") or target_date.strftime("%Y-%m-%d"),
            "deadline": detail.get("deadline"),
            "detail_url": entry["detail_url"],
            "location": detail.get("location"),
            "experience": detail.get("experience"),
            "employment_type": detail.get("employment_type"),
            "job_category": detail.get("job_category", []),
        })

    return results


class JobkoreaCollector(BaseCollector):
    """crawl_jobkorea()를 BaseCollector 인터페이스로 감싸는 얇은 래퍼(다른 6개 collector와 구조 통일,
    2026-08-24). 크롤링 로직 자체는 crawl_jobkorea()에 그대로 있고 바뀌지 않았다."""

    source = "jobkorea"

    def fetch_today(self) -> list[dict]:
        return crawl_jobkorea(today_kst())

    def fetch_all(self) -> list[dict]:
        # 잡코리아 달력도 날짜 하나만 조회 가능 — fetch_today와 동일하게 둔다.
        return self.fetch_today()


if __name__ == "__main__":
    try:
        JobkoreaCollector().run(mode="today")
    except Exception as e:
        print(f"[JobKorea] 실패: {e}")
