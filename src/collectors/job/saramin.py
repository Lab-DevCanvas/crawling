"""
사람인 채용달력 크롤러

방식: httpx + 직접 API 호출
- 사람인 달력은 Next.js CSR 앱
- 페이지 로드 후 https://api-enricher.saramin.co.kr/calendar/recruits/schedule 를 호출
- __NEXT_DATA__ 의 pageProps 가 비어있어 SSR 데이터 없음
- API가 인증 없이 공개 접근 가능 (CORS Origin 헤더 필요)

API 파라미터 출처 (JS 번들 역공학):
- 모듈 6883: API 클라이언트 (baseURL = API_BASE_URL + "/calendar/")
- 모듈 26890: getScheduleRecruitList, 파라미터 빌더 N(e)
- 모듈 53932: 기본값 PQ (jobcategory, areas, industry, etc.)

실행법(2026-08-24 SaraminCollector 추가 — BaseCollector 패턴 통일):
    cd Project/crawling
    pip install -r requirements.txt
    python src/collectors/job/saramin.py

필요 환경변수: 없음(공개 API)

출력: src/collectors/job/res/saramin/results_YYYY-MM-DD.json

비고: crawl_saramin(target_date)는 월간 응답에서 지정 날짜의 시작 일정만 남기고, 동일 공고의 당일
마감 일정도 함께 있으면 사람인 화면처럼 마감 우선으로 제외한다. SaraminCollector는 이를
BaseCollector 인터페이스(fetch_today/fetch_all/run)로 감싼다. fetch_all은 현재 fetch_today와 동일하다.

crawl_saramin은 내부적으로 네트워크 호출(_fetch_calendar_raw)과 순수 파싱(_parse_calendar)으로
분리돼 있다 — _parse_calendar는 fixture(tests/fixtures/saramin_calendar.json)로 회귀 테스트된다
(tests/unit/test_saramin_parsing.py).
"""

import json
import re
from datetime import date

import httpx
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))

from src.collectors.base import BaseCollector  # noqa: E402
from src.collectors.period import today_kst  # noqa: E402
from typing import Optional

# API 엔드포인트 (JS 번들 역공학으로 발견)
API_URL = "https://api-enricher.saramin.co.kr/calendar/recruits/schedule"

# 기본 필터값 (모듈 53932 PQ + Cj 참고)
_DEFAULT_AREAS = [
    "101000", "102000", "104000", "105000", "106000", "107000",
    "108000", "109000", "110000", "111000", "112000", "113000",
    "114000", "115000", "116000", "117000", "118000",
]
_DEFAULT_INDUSTRIES = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "10"]
# 사이트 기본값(PQ.company) 그대로 사용 — 확장하면 결과가 사이트와 달라짐
_DEFAULT_COMPANY_TYPE = "scale001"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/126.0.0.0 Safari/537.36"
    ),
    "Origin": "https://calendar.saramin.co.kr",
    "Referer": "https://calendar.saramin.co.kr",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "ko-KR,ko;q=0.9",
}


def _fmt_date(d: str) -> Optional[str]:
    """YYYYMMDD → YYYY-MM-DD"""
    if d and len(d) == 8 and d.isdigit():
        return f"{d[:4]}-{d[4:6]}-{d[6:8]}"
    return d or None


def _parse_meta_tag(meta_tag: str) -> tuple:
    """
    meta_tag 예시:
        "서울 종로구 · 신입"
        "경기 성남시 분당구 · 신입 · 고졸↑"
        "서울 강북구 · 자녀학자금 · 신입·경력"
    → (location, experience)
    """
    if not meta_tag:
        return None, None
    parts = [p.strip() for p in re.split(r"\s*·\s*", meta_tag)]
    location = parts[0] if parts else None
    experience = None
    for part in parts[1:]:
        if re.search(r"신입|경력", part):
            experience = part
            break
    return location, experience


def _build_detail_url(rec_idx) -> Optional[str]:
    if not rec_idx:
        return None
    return (
        f"https://www.saramin.co.kr/zf_user/jobs/relay/view"
        f"?rec_idx={rec_idx}&t_category=public_calendar"
    )


def _fetch_calendar_raw(month_str: str) -> str:
    """달력 API(월 단위)를 호출해 원본 JSON 텍스트를 반환한다. 네트워크 호출만 하며 파싱은 하지 않는다."""
    params = {
        "dateType": "OPEN,CLOSE,ACCEPTANCE,APTITUDE",
        "expCd": "1,3",                          # career=1,3 (원본 URL 기준)
        "jobType": "1,4",                        # PQ.jobcategory 기본값
        "companyType": _DEFAULT_COMPANY_TYPE,
        "indBcd": ",".join(_DEFAULT_INDUSTRIES),
        "locBcd": ",".join(_DEFAULT_AREAS),
        "month": month_str,
    }

    print(f"[Saramin] API 요청: {API_URL}?month={month_str}&expCd=1,3&...")

    try:
        resp = httpx.get(API_URL, params=params, headers=HEADERS, timeout=20)
    except httpx.TimeoutException:
        raise RuntimeError("요청 타임아웃")
    except httpx.RequestError as e:
        raise RuntimeError(f"HTTP 요청 실패: {e}")

    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code} 응답")

    return resp.text


def _parse_calendar(raw_json: str, date_key: str) -> list[dict]:
    """
    달력 API 원본 JSON에서 date_key(YYYYMMDD)에 시작(OPEN)하는 공고 목록을 추출.
    순수 함수 — 네트워크 호출 없음, 입력(raw_json)만으로 결과가 결정된다.

    API 응답 구조:
        {
          "success": true,
          "data": {
            "list": {
              "YYYYMMDD": [
                {
                  "rec_idx": 54737710,
                  "company_nm": "회사명",
                  "title": "공고제목",
                  "opening_date": "20260813",
                  "closing_date": "20260912",
                  "schedule_type": "OPEN",   ← "OPEN" = 시작공고
                  "meta_tag": "서울 종로구 · 신입",
                  "how_to_apply": "homepage",
                  ...
                }
              ]
            }
          }
        }

    사람인 달력 특이사항:
        - 한 날짜 키에 OPEN(시작), CLOSE(마감), ACCEPTANCE, APTITUDE 모두 포함
        - schedule_type == "OPEN" 인 것만 "오늘 시작" 공고
        - API가 이미 공고별 개별 항목으로 반환 → 회사의 다중 공고(모달) 케이스 자동 처리됨
          (예: ABC회사가 3개 공고 → API에서 3개 별도 항목)
    """
    try:
        data = json.loads(raw_json)
    except Exception as e:
        raise RuntimeError(f"JSON 파싱 실패: {e}")

    if not data.get("success"):
        err_msg = (data.get("error") or {}).get("message", "알 수 없는 오류")
        raise RuntimeError(f"API 오류: {err_msg}")

    job_list_by_date: dict = (data.get("data") or {}).get("list") or {}
    if not job_list_by_date:
        raise RuntimeError("응답에 'data.list' 없음 또는 빈 값 (HTML 구조 변경 의심)")

    print(f"[Saramin] 달력 로드 완료: {len(job_list_by_date)}개 날짜 키")

    today_jobs: list = job_list_by_date.get(date_key, [])
    if today_jobs is None:
        print(f"[Saramin] INFO: {date_key} 날짜 데이터 없음")
        return []

    results: list[dict] = []
    seen: set[str] = set()
    # 사람인 화면은 동일 공고가 당일 OPEN/CLOSE 일정으로 함께 오면 마감 일정 하나로 표시한다.
    # "오늘 시작" 결과도 화면과 동일하게 만들기 위해 이런 공고의 OPEN 이벤트는 제외한다.
    closing_job_ids = {
        str(job.get("rec_idx"))
        for job in today_jobs
        if (job.get("schedule_type") or "").upper() == "CLOSE" and job.get("rec_idx")
    }

    for job in today_jobs:
        schedule_type = (job.get("schedule_type") or "").upper()
        if schedule_type != "OPEN":
            continue  # 마감/합격발표/인적성 제외

        rec_idx = job.get("rec_idx")
        key = str(rec_idx) if rec_idx else None

        if key and key in closing_job_ids:
            continue

        # 중복 제거 (source_job_id 기준)
        if key:
            if key in seen:
                continue
            seen.add(key)
        else:
            # ID 없으면 detail_url 기반 중복 제거
            fallback_key = _build_detail_url(rec_idx)
            if fallback_key and fallback_key in seen:
                continue
            if fallback_key:
                seen.add(fallback_key)

        opening_raw = job.get("opening_date", "")
        closing_raw = job.get("closing_date", "")
        meta_tag = job.get("meta_tag") or ""
        location, experience = _parse_meta_tag(meta_tag)

        results.append({
            "source": "saramin",
            "source_job_id": str(rec_idx) if rec_idx else None,
            "company": job.get("company_nm") or None,
            "title": job.get("title") or None,
            "start_date": _fmt_date(opening_raw),
            "deadline": _fmt_date(closing_raw),
            "detail_url": _build_detail_url(rec_idx),
            "location": location,
            "experience": experience,
            "employment_type": None,  # API 응답에 직접 제공 안 됨
            "job_category": [],       # 달력 API에 직무 필드 없음
        })

    return results


def crawl_saramin(target_date: date) -> list[dict]:
    """사람인 채용달력에서 target_date 에 시작하는 공고를 반환. 네트워크 호출(_fetch_calendar_raw)과
    순수 파싱(_parse_calendar)을 합쳐 호출하는 얇은 오케스트레이션 함수."""
    month_str = target_date.strftime("%Y%m")
    date_key = target_date.strftime("%Y%m%d")
    raw_json = _fetch_calendar_raw(month_str)
    return _parse_calendar(raw_json, date_key)


class SaraminCollector(BaseCollector):
    """crawl_saramin()을 BaseCollector 인터페이스로 감싸는 얇은 래퍼."""

    source = "saramin"
    result_namespace = source

    def fetch_today(self) -> list[dict]:
        return crawl_saramin(today_kst())

    def fetch_all(self) -> list[dict]:
        # 현재 구현 범위는 월간 응답 중 오늘 일정 하나 — fetch_today와 동일하게 둔다.
        # TODO: 월 전체를 백필하려면 월간 원본을 날짜별로 파싱하도록 확장.
        return self.fetch_today()


if __name__ == "__main__":
    try:
        SaraminCollector().run(mode="today")
    except Exception as e:
        print(f"[Saramin] 실패: {e}")
