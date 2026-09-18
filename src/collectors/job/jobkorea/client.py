"""
잡코리아 **네트워크 호출** 전담 — 원본 응답 문자열만 돌려주고 파싱은 하지 않는다.

역할/범위: 엔드포인트 URL과 요청 헤더는 이 파일이 단일 출처다. 헤더는
`src/collectors/http.py`의 공통 브라우저 헤더를 그대로 쓰고, 타임아웃은 같은 모듈의 요청 정책
(설정값 `COLLECTOR_HTTP_TIMEOUT_SECONDS` + 소스별 override)이 채운다 — 이 파일에는 시간 상수가
없다. 응답 파싱은 `parser.py`, 호출 순서는 `collector.py`가 맡는다.

실패 처리: HTTP 오류는 RuntimeError로 바꿔 던지고, 삼키지 않는다. "상세 조회 실패는 무시하고
목록 필드만 저장" 같은 정책 판단은 호출부(`collector.py`)의 몫이다.
"""

from __future__ import annotations

from datetime import date

import httpx

from src.collectors import http as collector_http
from src.collectors.http import CALENDAR_HTML_HEADERS

SOURCE = "jobkorea"

# 월간 달력 페이지(사람이 보는 화면과 같은 응답).
CALENDAR_URL = "https://www.jobkorea.co.kr/Starter/calendar/sub/month"
# 일간 상세 팝업. 월간 응답은 하루치 앞 6건만 노출하고 나머지를 `+N건`으로 줄이므로,
# 시작 공고 전체를 얻으려면 화면이 "더보기"에 쓰는 이 엔드포인트를 호출해야 한다.
CALENDAR_DAY_URL = "https://www.jobkorea.co.kr/starter/calendar/day"
# 직무 코드→이름 룩업 테이블(CDN 정적 JSON).
CLASSIFICATION_URL = (
    "https://cdn-assets.jobkorea.co.kr/code/client/"
    "job_classification_subcategory-jobkorea-active-visible-code-name-mappingCode-mappingParentCode.json"
)

HEADERS = CALENDAR_HTML_HEADERS


def fetch_classification_table_raw() -> str:
    """직무 코드→이름 룩업 테이블 원본 JSON을 가져온다."""
    resp = collector_http.get(
        CLASSIFICATION_URL, source=SOURCE, headers=HEADERS, follow_redirects=True
    )
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code}")
    return resp.text


def fetch_detail_raw(url: str) -> str:
    """상세페이지 HTML 원본을 가져온다."""
    resp = collector_http.get(url, source=SOURCE, headers=HEADERS, follow_redirects=True)
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code}")
    return resp.text


def fetch_calendar_raw(url: str = CALENDAR_URL) -> str:
    """월간 달력 페이지 HTML 원본을 가져온다(숨겨진 `+N건`은 포함되지 않음 — 위 주석 참고)."""
    print(f"[JobKorea] 달력 요청: {url}")

    try:
        resp = collector_http.get(url, source=SOURCE, headers=HEADERS)
    except httpx.TimeoutException as e:
        raise RuntimeError("요청 타임아웃") from e
    except httpx.RequestError as e:
        raise RuntimeError(f"HTTP 요청 실패: {e}") from e

    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code} 응답")

    return resp.text


def fetch_day_raw(target_date: date) -> str:
    """일간 상세 팝업의 전체 일정 HTML을 가져온다(해당 날짜의 시작·마감 공고 전부)."""
    data = {
        "Sel_Date": target_date.strftime("%Y%m%d"),
        "GI_Ing_Stat_Code_Text": "",
        "Area_Code_Text": "",
        "Jobtype_Code_Text": "",
        "Major_Code_Text": "",
        "Edu_Level_Code_Text": "",
        "Work_Type_Code_Text": "",
        "Co_Type_Code_Text": "",
        "Is_Save": "",
        "Is_Scrap": "0",
        "Is_Interest": "0",
        "GI_Ing_Stat_Code": "",
        "Is_Open": "0",
        "Is_EndOpen": "0",
        "Co_Name": "",
    }
    headers = {
        **HEADERS,
        "Referer": "https://www.jobkorea.co.kr/starter/calendar",
        "X-Requested-With": "XMLHttpRequest",
    }
    print(f"[JobKorea] 일간 상세 요청: {CALENDAR_DAY_URL} (Sel_Date={data['Sel_Date']})")

    try:
        resp = collector_http.post(
            CALENDAR_DAY_URL,
            source=SOURCE,
            data=data,
            headers=headers,
            follow_redirects=True,
        )
    except httpx.TimeoutException as e:
        raise RuntimeError("요청 타임아웃") from e
    except httpx.RequestError as e:
        raise RuntimeError(f"HTTP 요청 실패: {e}") from e

    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code} 응답")

    return resp.text
