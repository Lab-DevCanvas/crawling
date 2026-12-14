"""
사람인 채용달력 API **네트워크 호출** 전담 — 원본 JSON 문자열만 돌려주고 파싱은 하지 않는다.

역할/범위: 엔드포인트 URL, 요청 헤더, 기본 필터 파라미터가 이 파일의 단일 출처다. 타임아웃은
`src/collectors/http.py`의 요청 정책(설정값)이 채우므로 여기에 시간 상수는 없다.

상세 페이지도 여기서 받는다(`fetch_detail_raw`). 그 페이지에서 얻는 것은 **기업 자체 주소**
하나뿐이고, 그것이 어디에 실려 있는지는 `parser.py`가 안다.

왜 공고별 지원 링크가 아니라 기업 주소인가: 사람인 화면의 "홈페이지 지원" 버튼은
`/zf_user/track-apply-form/`을 거쳐 나가는데, 그 경로는 사람인 `robots.txt`가 막는다. 막힌 경로를
받아 가지 않으므로, 열려 있는 상세 페이지에 실린 기업 주소까지가 이 저장소가 얻는 범위다.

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


# 상세 페이지. `robots.txt`가 막지 않는 경로다(`/zf_user/jobs/relay/` 아래는 허용되어 있고,
# 막힌 것은 지원 추적 경로 `/zf_user/track-apply-form/`다).
DETAIL_URL_TMPL = "https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx={rec_idx}"

DETAIL_HEADERS = {
    **CALENDAR_JSON_HEADERS,
    "Accept": "text/html,application/xhtml+xml",
    "Referer": "https://www.saramin.co.kr/",
}

#: 본문(상세요강)을 주는 주소. **공고 페이지에는 본문 글자가 없다** — 그 페이지는 본문 자리에
#: 빈 iframe만 두고, 그 iframe이 이 주소를 불러 채운다. 2026-12-12에 공고 100건을 재 보니
#: 그중 82건이 여기서 글자 본문을 주고 17건은 이미지뿐이었다(1건은 만료되어 404).
#:
#: 그래서 공고 페이지만 받으면 본문을 영원히 얻지 못한다 — 실제로 1,100여 건의 요약이 회사
#: 이름 몇 글자로 남아 있었다. 머리 없는 브라우저는 필요하지 않다: 이것은 평범한 GET이다.
BODY_URL_TMPL = (
    "https://www.saramin.co.kr/zf_user/jobs/relay/view-detail"
    "?rec_idx={rec_idx}&rec_seq=0"
)


def fetch_detail_raw(rec_idx: str) -> str:
    """공고 하나의 상세 페이지 HTML을 반환한다.

    재시도·실패 분류는 `collector_http.get_detail()`이 소유한다 — 여기서 예외를 빈 값으로
    바꾸지 않는다. 빈 값으로 바꾸면 "주소가 원래 없는 공고"와 "받다가 실패한 공고"가 섞인다.
    """
    response = collector_http.get_detail(
        DETAIL_URL_TMPL.format(rec_idx=rec_idx), source=SOURCE, headers=DETAIL_HEADERS
    )
    return response.text


def fetch_body_raw(rec_idx: str) -> str:
    """공고 하나의 **본문**(상세요강) HTML을 반환한다.

    공고 페이지와 다른 주소다 — 이유는 `BODY_URL_TMPL`에 적혀 있다. 예외를 빈 값으로 바꾸지
    않는 이유는 `fetch_detail_raw()`와 같다."""
    response = collector_http.get_detail(
        BODY_URL_TMPL.format(rec_idx=rec_idx),
        source=SOURCE,
        headers={**DETAIL_HEADERS, "Referer": DETAIL_URL_TMPL.format(rec_idx=rec_idx)},
    )
    return response.text
