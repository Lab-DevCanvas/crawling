"""
온통청년 청년정책 정보 수집

방식: youthcenter.go.kr 오픈API(apiKeyNm 인증) 호출 — 청년정책 목록
추출 필드: 정책명, 키워드, 대분류/중분류, 정책 설명, 지원 내용, 신청 방법, 소관/운영기관, 사업기간
(시작/종료/기타), 신청기간 구분코드, 지원규모, 지원대상 연령, 추가 자격조건, 제출서류, 신청 URL,
참고 URL, 조회수, 등록/수정일 — 목록 API 응답 자체가 필드가 매우 많아, 별도 상세페이지 호출 없이
이 목록 응답에서 얻을 수 있는 값을 최대한 그대로 저장한다.

실행법:
    cd <저장소 루트>
    pip install -r requirements.txt
    python -m src.collectors.government_policy.youthcenter

필요 환경변수(저장소 루트의 .env — .env.example 참고):
    YOUTHCENTER_API_KEY

출력: 수집 결과는 호출자(`src/core/services/collection/crawl_runner.py`)가 MongoDB에 적재한다.
      `COLLECTOR_SAVE_LOCAL_JSON=1`일 때만 디버그용으로
      src/collectors/government_policy/youthcenter/res/results_YYYY-MM-DD.json에도 남긴다(커밋하지 않는다).

비고: 이 API도 "당일 신규분" 구분이 없다(전체 정책 목록을 페이지 단위로 내려줌).
fetch_today()는 1페이지(최근 100건)만, fetch_all()은 totalCnt까지 페이지네이션해 전체를 가져온다.
fetch_all()은 페이지 사이에 간격을 둔다 — 간격 없이 연속 호출하면 간헐적으로 400 Bad Request가
발생하는 것을 테스트 중 확인했다(레이트리밋으로 추정). 간격·타임아웃·페이지 재시도 값은
`src/collectors/http.py`의 `request_policy("youthcenter")`가 설정값에서 만들어 준다.

기간 판정(src/collectors/period.py 공용 로직):
    bizPrdBgngYmd/bizPrdEndYmd(사업기간)로 판정한다. 값이 공백/빈 문자열인 경우가 많은데(API가 그대로
    그렇게 줌 — 코드 결함 아님), 이때는 bizPrdEtcCn(예: "연중")에 "상시/수시/연중" 등의 표현이 있으면
    always_open으로 저장한다. 두 날짜 필드가 모두 비어 있으면 기타 사업기간의 완전한 날짜 범위를
    먼저 읽고, 날짜 범위도 상시 표현도 없으면 unknown으로 보수적으로 저장한다(제외하지 않음). period_status가
    "expired"(오늘 이전에 이미 종료)로 판정된 항목만 저장에서 제외한다.

출력 데이터 구조 예시(필드별 의미 포함 — 실제 데이터를 보지 않아도 구조 파악 가능):
{
  "source": "youthcenter",              // 고정값 — 데이터 출처 식별자
  "policy_id": "202608...",             // 온통청년 내부 정책 번호
  "title": "...",                       // 정책명
  "keyword": "보조금",                   // 정책 키워드(사이트 분류 태그)
  "category_large": "금융・복지・문화",     // 대분류
  "category_medium": "취약계층 및 금융지원", // 중분류
  "description": "...",                 // 정책 설명 전문
  "support_content": "...",             // 지원 내용 상세 서술
  "apply_method": "...",                // 신청 방법 서술
  "screening_method": "...",            // 심사(선정) 방법 서술(없으면 null)
  "apply_url": "https://...",           // 실제 신청 페이지 링크(없으면 null)
  "ref_url": "https://...",             // 참고(공고 원문 등) 링크(없으면 null)

// 이 응답에 **정책 원문 주소는 없다.** `apply_url`·`ref_url`은 둘 다 보통 다른 기관의
// 홈페이지이고, 그것을 원문 자리에 넣고 있었던 탓에 저장된 1,286건 중 443건이 정책으로
// 가는 길을 주지 못했다(2026-12-12). 원문 주소는 `policy_id`로 만든다 —
// `src/core/services/collection/schema_mapping.py`의 `youthcenter_detail_url()`이 소유한다.
  "submit_documents": "...",            // 제출서류 안내(없으면 null)
  "supervising_org": "...",             // 소관기관명
  "operating_org": "...",               // 운영기관명(없으면 null)
  "support_scale_count": "...",         // 지원 규모(인원/건수 등, 없으면 null)
  "target_min_age": "...",              // 지원대상 최소연령(없으면 null)
  "target_max_age": "...",              // 지원대상 최대연령(없으면 null)
  "additional_qualification": "...",    // 추가 자격조건 서술(없으면 null)
  "view_count": "30",                   // 조회수
  "first_registered_at": "2026-08-18 09:25:57",  // 정책 최초 등록 일시
  "last_modified_at": "...",            // 정책 최종 수정 일시(없으면 null)
  "period_status": "always_open",       // 기간 판정 결과 — src/collectors/period.py 참고
  "period_start": null,                 // 판정된 사업 시작일(ISO, bizPrdBgngYmd 기반, 있으면)
  "period_end": null,                   // 판정된 사업 종료일(ISO, bizPrdEndYmd 기반) — 오늘 이전이면 제외
  "period_basis": "always_open_hint",   // 위 판정을 내린 근거
  "raw_period_text": "연중"              // 판정 근거가 된 원본 텍스트(bizPrdEtcCn 등)
}
"""

import json
import time

import httpx

from src.collectors import http as collector_http
from src.collectors.base import BaseCollector
from src.collectors.constants import OPEN_API_MAX_PAGES, OPEN_API_PAGE_SIZE
from src.collectors.period import (
    has_always_open_hint,
    is_expired,
    judge_period,
    parse_period_range_text,
    today_kst,
)

API_URL = "https://www.youthcenter.go.kr/go/ythip/getPlcy"


class YouthcenterCollector(BaseCollector):
    source = "youthcenter"
    fetches_detail = False

    def __init__(self, api_key: str):
        self.api_key = api_key

    def _fetch_page_raw(self, page_num: int, page_size: int) -> str:
        """API에 네트워크 요청을 보내 raw JSON 응답 문자열을 받는다(파싱 없음)."""
        params: dict[str, str | int] = {
            "apiKeyNm": self.api_key,
            "pageNum": page_num,
            "pageSize": page_size,
            "rtnType": "json",
        }
        resp = collector_http.get(API_URL, source=self.source, params=params)
        resp.raise_for_status()
        return resp.text

    @classmethod
    def _parse_page(cls, raw_json: str) -> tuple[list[dict], int]:
        """raw JSON 응답을 (항목 리스트, totalCnt)로 변환한다. 순수 함수 — 네트워크 호출 없음."""
        data = json.loads(raw_json)

        if data.get("resultCode") != 200:
            raise RuntimeError(f"온통청년 API 오류: {data.get('resultMessage')}")

        result = data["result"]
        items = [cls._parse_policy(policy) for policy in result["youthPolicyList"]]
        total_count = int(result.get("pagging", {}).get("totCount") or len(items))
        return items, total_count

    def _fetch_page(self, page_num: int, page_size: int) -> tuple[list[dict], int]:
        """1페이지를 조회해 (항목 리스트, totalCnt)를 반환한다."""
        raw_json = self._fetch_page_raw(page_num, page_size)
        return self._parse_page(raw_json)

    @staticmethod
    def _parse_policy(policy: dict) -> dict:
        """API가 주는 필드 중 저장할 값을 골라 딕셔너리로 만든다(목록 응답 자체가 상세 수준이라 별도
        상세페이지 호출 없이 여기서 최대한 뽑는다)."""
        bgng = policy.get("bizPrdBgngYmd")
        end = policy.get("bizPrdEndYmd")
        etc = (policy.get("bizPrdEtcCn") or "").strip()

        text_start, text_end = parse_period_range_text(etc)
        if (
            not str(bgng or "").strip()
            and not str(end or "").strip()
            and text_start
            and text_end
            and text_start <= text_end
        ):
            bgng, end = text_start, text_end

        period = judge_period(
            start=bgng,
            end=end,
            today=today_kst(),
            always_open_hint=has_always_open_hint(etc),
            raw_period_text=etc or None,
        )

        item = {
            "source": "youthcenter",
            "policy_id": policy.get("plcyNo"),
            "title": policy.get("plcyNm"),
            "keyword": policy.get("plcyKywdNm"),
            "category_large": policy.get("lclsfNm"),
            "category_medium": policy.get("mclsfNm"),
            "description": policy.get("plcyExplnCn"),
            "support_content": policy.get("plcySprtCn"),
            "apply_method": policy.get("plcyAplyMthdCn"),
            "screening_method": policy.get("srngMthdCn") or None,
            "apply_url": policy.get("aplyUrlAddr") or None,
            "ref_url": policy.get("refUrlAddr1") or None,
            "submit_documents": policy.get("sbmsnDcmntCn") or None,
            "supervising_org": policy.get("sprvsnInstCdNm"),
            "operating_org": policy.get("operInstCdNm") or None,
            "support_scale_count": policy.get("sprtSclCnt") or None,
            "target_min_age": policy.get("sprtTrgtMinAge") or None,
            "target_max_age": policy.get("sprtTrgtMaxAge") or None,
            "additional_qualification": policy.get("addAplyQlfcCndCn") or None,
            "view_count": policy.get("inqCnt") or None,
            "first_registered_at": policy.get("frstRegDt") or None,
            "last_modified_at": policy.get("lastMdfcnDt") or None,
        }
        item.update(period)
        return item

    def fetch_today(self) -> list[dict]:
        """최근 목록 1페이지(최대 OPEN_API_PAGE_SIZE건)를 조회하고, 이미 종료된(expired) 항목은 제외한다."""
        items, _ = self._fetch_page(page_num=1, page_size=OPEN_API_PAGE_SIZE)
        return [item for item in items if not is_expired(item["period_status"])]

    def fetch_all(self) -> list[dict]:
        """totalCnt에 도달할 때까지 페이지네이션해 전체 목록을 조회하고, 이미 종료된(expired) 항목은
        제외한다.

        페이지 사이에 짧은 간격을 둔다. 그래도 30페이지 안팎을 연속 호출하면 간헐적으로
        400 Bad Request / ReadTimeout이 발생하는 것을 테스트 중 확인했다(서버 레이트리밋 또는 부하로
        추정 — 매번 재현되지는 않음). 그래서 페이지 단위로도 재시도한다(BaseCollector.run()의
        전체-재시도와는 별개로, 여기서 실패한 그 페이지만 다시 시도). 간격·재시도 횟수·대기는 모두
        `src/collectors/http.py`의 `request_policy("youthcenter")`가 주는 설정값이다.
        """
        policy = collector_http.request_policy(self.source)
        all_items: list[dict] = []
        page_num = 1
        while page_num <= OPEN_API_MAX_PAGES:
            if page_num > 1:
                time.sleep(policy.interval_seconds)

            page_error: Exception | None = None
            for page_attempt in range(policy.retry_count + 1):
                try:
                    items, total_count = self._fetch_page(
                        page_num=page_num, page_size=OPEN_API_PAGE_SIZE
                    )
                    page_error = None
                    break
                except (httpx.HTTPStatusError, httpx.TransportError) as e:
                    page_error = e
                    if page_attempt < policy.retry_count:
                        time.sleep(policy.retry_delay_seconds)
            if page_error is not None:
                raise page_error

            all_items.extend(items)
            if not items or len(all_items) >= total_count:
                break
            page_num += 1
        return [item for item in all_items if not is_expired(item["period_status"])]
