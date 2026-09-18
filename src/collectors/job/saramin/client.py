"""
사람인 채용달력 API **네트워크 호출** 전담 — 원본 JSON 문자열만 돌려주고 파싱은 하지 않는다.

역할/범위: 엔드포인트 URL, 요청 헤더, 기본 필터 파라미터가 이 파일의 단일 출처다. 타임아웃은
`src/collectors/http.py`의 요청 정책(설정값)이 채우므로 여기에 시간 상수는 없다.

엔드포인트를 알아낸 경위: 사람인 달력은 Next.js CSR 앱이라 `__NEXT_DATA__`의 pageProps가 비어 있고
SSR 데이터가 없다. 화면이 로드된 뒤 아래 API를 직접 호출하며, 그 API는 인증 없이 열려 있다
(단 CORS용 Origin 헤더가 필요하다). 기본 필터값(지역/산업/기업규모/직군)은 사람인 화면이 보내는
값을 그대로 쓴다 — 넓히면 결과가 사람인 화면과 달라진다.
"""

from __future__ import annotations

import httpx

from src.collectors import http as collector_http
from src.collectors.http import CALENDAR_JSON_HEADERS

SOURCE = "saramin"

API_URL = "https://api-enricher.saramin.co.kr/calendar/recruits/schedule"

# 사람인 달력 화면의 기본 필터값 — 전국 17개 시도, 산업 10종, 기업규모 기본값, 직군 기본값.
DEFAULT_AREAS = [
    "101000",
    "102000",
    "104000",
    "105000",
    "106000",
    "107000",
    "108000",
    "109000",
    "110000",
    "111000",
    "112000",
    "113000",
    "114000",
    "115000",
    "116000",
    "117000",
    "118000",
]
DEFAULT_INDUSTRIES = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "10"]
DEFAULT_COMPANY_TYPE = "scale001"
DEFAULT_EXPERIENCE = "1,3"  # 신입·경력무관
DEFAULT_JOB_TYPE = "1,4"
DEFAULT_DATE_TYPES = "OPEN,CLOSE,ACCEPTANCE,APTITUDE"

HEADERS = {
    **CALENDAR_JSON_HEADERS,
    "Origin": "https://calendar.saramin.co.kr",
    "Referer": "https://calendar.saramin.co.kr",
}


def fetch_calendar_raw(month_str: str) -> str:
    """달력 API(월 단위, month_str=YYYYMM)를 호출해 원본 JSON 텍스트를 반환한다."""
    params = {
        "dateType": DEFAULT_DATE_TYPES,
        "expCd": DEFAULT_EXPERIENCE,
        "jobType": DEFAULT_JOB_TYPE,
        "companyType": DEFAULT_COMPANY_TYPE,
        "indBcd": ",".join(DEFAULT_INDUSTRIES),
        "locBcd": ",".join(DEFAULT_AREAS),
        "month": month_str,
    }

    print(f"[Saramin] API 요청: {API_URL}?month={month_str}")

    try:
        resp = collector_http.get(API_URL, source=SOURCE, params=params, headers=HEADERS)
    except httpx.TimeoutException as e:
        raise RuntimeError("요청 타임아웃") from e
    except httpx.RequestError as e:
        raise RuntimeError(f"HTTP 요청 실패: {e}") from e

    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code} 응답")

    return resp.text
