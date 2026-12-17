"""
온통청년 청년정책 정보 수집

방식: youthcenter.go.kr 오픈API(apiKeyNm 인증) 호출 — 청년정책 목록
추출 필드: 정책명, 키워드, 대분류/중분류, 정책 설명, 지원 내용, 신청 방법, 소관/운영/등록기관, 사업기간
(시작/종료/기타), 신청기간과 구분코드, 지원규모, 지원대상 연령·거주지역·학력·취업상태·전공·특화분야·
혼인·소득 조건, 추가 자격조건, 참여 제한 대상, 제출서류, 신청 URL, 참고 URL, 조회수, 등록/수정일
— 목록 API 응답 자체가 필드가 매우 많아, 별도 상세페이지 호출 없이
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

비고: 이 API에는 "당일 신규분" 구분이 없고 목록 순서도 등록·수정 순서와 일치하지 않는다. 최신 한
쪽(100건)만 읽으면 나머지 정책의 등록·수정·마감을 반영하지 못하므로 fetch_today()도 fetch_all()과
같이 totCount까지 전체를 조회한다(약 40쪽). 페이지 사이에 간격을 둔다 — 간격 없이 연속 호출하면
간헐적으로 400 Bad Request가 발생하는 것을 테스트 중 확인했다(레이트리밋으로 추정). 간격·타임아웃·
페이지 재시도 값은 `src/collectors/http.py`의 `request_policy("youthcenter")`가 설정값에서 만들어 준다.

코드값 처리:
    지역·학력·취업상태 등은 API가 준 코드 문자열 그대로 저장한다. 명칭과 시도 코드로 바꾸는 표는
    같은 폴더의 `codes.py`가 소유한다. `sprtTrgtAgeLmtYn`(연령 제한 여부)은 실제 나이 값과 반대로
    기록된 정책이 많아 판정에 쓰지 않는다 — 나이 숫자만 사용한다.

API 필드 선언:
    응답의 모든 키는 `STORED_KEYS`(저장)나 `IGNORED_KEYS`(저장하지 않는 이유가 있음) 중 하나에
    있어야 한다. 어느 쪽에도 없는 키나 `codes.py`에 없는 코드가 나타나면 수집 품질 문제로 보고한다.

기간 판정(src/collectors/period.py 공용 로직):
    신청기간 구분(aplyPrdSeCd)을 우선한다.
    - 특정기간: 신청기간(aplyYmd)으로 판정한다. 여러 회차가 있으면 진행 중인 회차, 다음 회차,
      마지막 회차 순으로 고른다.
    - 마감: 날짜와 관계없이 expired다.
    - 상시: 사업기간 종료일이 있으면 그 날짜로, 없으면 always_open으로 판정한다.
    구분값이나 신청기간이 없으면 사업기간(bizPrdBgngYmd/bizPrdEndYmd)으로 판정한다. 두 날짜가 모두
    비어 있으면 기타 사업기간(bizPrdEtcCn)의 완전한 날짜 범위를 먼저 읽고, 날짜 범위도 상시 표현도
    없으면 unknown으로 저장한다(제외하지 않음).
    expired 항목은 저장에서 제외하되, 이미 저장된 정책이면 함께 반환한다 — 제외하면 저장된 문서가
    계속 모집 중으로 남는다.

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
  "apply_period_code": "0057002",       // 신청기간 구분 코드(특정기간/상시/마감)
  "apply_period_text": null,            // 신청기간 원문("20260901 ~ 20260918")
  "business_period_start": null,        // 사업 시작일 원문
  "business_period_end": null,          // 사업 종료일 원문
  "business_period_text": "연중",        // 기타 사업기간 원문
  "region_codes": "11110,11140",        // 거주지역 법정동 코드(쉼표 구분)
  "school_codes": "0049010",            // 학력·취업상태·전공·특화분야·혼인·소득 조건 코드
  ...                                    // 나머지 필드는 src/core/types/persistence/raw/youthcenter.py 참고
  "period_status": "always_open",       // 기간 판정 결과 — 위 "기간 판정" 참고
  "period_start": null,                 // 판정에 쓴 기간의 시작일(ISO, 있으면)
  "period_end": null,                   // 판정에 쓴 기간의 종료일(ISO, 있으면)
  "period_basis": "always_open_hint",   // 위 판정을 내린 근거
  "raw_period_text": "연중"              // 판정 근거가 된 원본 텍스트(신청기간 또는 기타 사업기간)
}
"""

import json
import re
import time
from datetime import date

import httpx

from src.collectors import http as collector_http
from src.collectors.base import BaseCollector
from src.collectors.constants import OPEN_API_MAX_PAGES, OPEN_API_PAGE_SIZE
from src.collectors.government_policy.youthcenter.codes import (
    APPLY_PERIOD_ALWAYS,
    APPLY_PERIOD_CLOSED,
    APPLY_PERIOD_FIXED,
    unknown_codes,
)
from src.collectors.outcome import CollectorContext
from src.collectors.period import (
    PeriodStatus,
    has_always_open_hint,
    is_expired,
    judge_period,
    parse_period_range_text,
    today_kst,
)

API_URL = "https://www.youthcenter.go.kr/go/ythip/getPlcy"


#: API 키 → 저장 필드. 값은 공백을 정리해 문자열 그대로 저장한다.
STORED_KEYS: dict[str, str] = {
    "plcyNo": "policy_id",
    "plcyNm": "title",
    "plcyKywdNm": "keyword",
    "lclsfNm": "category_large",
    "mclsfNm": "category_medium",
    "plcyExplnCn": "description",
    "plcySprtCn": "support_content",
    "plcyAplyMthdCn": "apply_method",
    "srngMthdCn": "screening_method",
    "aplyUrlAddr": "apply_url",
    "refUrlAddr1": "ref_url",
    "refUrlAddr2": "ref_url_2",
    "sbmsnDcmntCn": "submit_documents",
    "etcMttrCn": "etc_notes",
    "sprvsnInstCdNm": "supervising_org",
    "operInstCdNm": "operating_org",
    "rgtrHghrkInstCd": "registrant_top_org_code",
    "rgtrHghrkInstCdNm": "registrant_top_org",
    "rgtrInstCdNm": "registrant_org",
    "sprtSclCnt": "support_scale_count",
    "sprtTrgtMinAge": "target_min_age",
    "sprtTrgtMaxAge": "target_max_age",
    "addAplyQlfcCndCn": "additional_qualification",
    "ptcpPrpTrgtCn": "excluded_target",
    "zipCd": "region_codes",
    "schoolCd": "school_codes",
    "jobCd": "job_codes",
    "plcyMajorCd": "major_codes",
    "sbizCd": "special_codes",
    "mrgSttsCd": "marriage_code",
    "earnCndSeCd": "income_code",
    "earnMinAmt": "income_min",
    "earnMaxAmt": "income_max",
    "earnEtcCn": "income_text",
    "plcyPvsnMthdCd": "provision_code",
    "aplyPrdSeCd": "apply_period_code",
    "aplyYmd": "apply_period_text",
    "bizPrdSeCd": "business_period_code",
    "bizPrdBgngYmd": "business_period_start",
    "bizPrdEndYmd": "business_period_end",
    "bizPrdEtcCn": "business_period_text",
    "inqCnt": "view_count",
    "frstRegDt": "first_registered_at",
    "lastMdfcnDt": "last_modified_at",
}

#: 저장하지 않는 API 키 → 이유.
IGNORED_KEYS: dict[str, str] = {
    "bscPlanCycl": "기본계획 관리번호",
    "bscPlanPlcyWayNo": "기본계획 관리번호",
    "bscPlanFcsAsmtNo": "기본계획 관리번호",
    "bscPlanAsmtNo": "기본계획 관리번호",
    "pvsnInstGroupCd": "중앙부처/지자체 구분 — 기관명으로 확인된다",
    "plcyAprvSttsCd": "승인 상태 — 공개 목록에는 승인된 정책만 있다",
    "sprvsnInstCd": "기관 코드 — 기관명을 저장한다",
    "sprvsnInstPicNm": "담당자 개인 이름",
    "operInstCd": "기관 코드 — 기관명을 저장한다",
    "operInstPicNm": "담당자 개인 이름",
    "sprtSclLmtYn": "지원 규모 제한 여부 — 규모 숫자를 저장한다",
    "sprtArvlSeqYn": "선착순 여부 — 빈 값이 많아 판정에 쓸 수 없다",
    "sprtTrgtAgeLmtYn": "실제 나이 값과 반대로 기록된 정책이 많다",
    "rgtrInstCd": "기관 코드 — 기관명을 저장한다",
    "rgtrUpInstCd": "기관 코드 — 최상위 기관을 저장한다",
    "rgtrUpInstCdNm": "중간 기관명 — 최상위 기관을 저장한다",
}


class YouthcenterCollector(BaseCollector):
    source = "youthcenter"
    fetches_detail = False
    uses_collection_context = True

    def __init__(self, api_key: str):
        self.api_key = api_key
        self._known_ids: frozenset[str] = frozenset()

    def prepare(self, context: CollectorContext) -> None:
        """이미 저장된 정책 번호를 받는다. 저장된 정책이 마감되면 그 사실을 갱신해야 한다."""
        self._known_ids = frozenset(context.last_collected)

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
        items, total_count = self._parse_page(raw_json)
        self._report_unknown(json.loads(raw_json)["result"]["youthPolicyList"], items)
        return items, total_count

    @staticmethod
    def _parse_policy(policy: dict) -> dict:
        """API가 주는 필드를 저장 필드로 옮기고 기간을 판정한다(목록 응답 자체가 상세 수준이라 별도
        상세페이지 호출이 없다)."""
        item: dict = {"source": "youthcenter"}
        for key, field in STORED_KEYS.items():
            item[field] = _clean(policy.get(key))
        item["keyword"] = _sorted_list(item["keyword"])
        item.update(_judge_policy_period(item, today_kst()))
        return item

    def _report_unknown(self, policies: list[dict], items: list[dict]) -> None:
        """선언하지 않은 API 키와 코드를 수집 품질 문제로 보고한다."""
        keys = {key for policy in policies for key in policy} - {*STORED_KEYS, *IGNORED_KEYS}
        for key in sorted(keys):
            self.details.note(f"선언하지 않은 API 필드: {key}")
        for code in sorted({code for item in items for code in unknown_codes(item)}):
            self.details.note(f"코드표에 없는 코드: {code}")

    def _keep(self, item: dict) -> bool:
        """마감된 정책은 이미 저장된 것만 남긴다."""
        return not is_expired(item["period_status"]) or str(item["policy_id"]) in self._known_ids

    def fetch_today(self) -> list[dict]:
        """전체 목록을 조회한다. 이유는 모듈 docstring의 비고에 있다."""
        return self.fetch_all()

    def fetch_all(self) -> list[dict]:
        """totalCnt에 도달할 때까지 페이지네이션해 전체 목록을 조회한다. 종료된(expired) 항목은 이미
        저장된 정책일 때만 남긴다.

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
        return [item for item in all_items if self._keep(item)]


def _clean(value: object) -> str | None:
    """앞뒤 공백을 떼고, 빈 값은 None으로 바꾼다."""
    return str(value).strip() or None if value is not None else None


def _sorted_list(text: str | None) -> str | None:
    """쉼표로 이은 키워드를 가나다순으로 맞춘다. API가 호출마다 순서를 바꿔 돌려주므로, 그대로 두면
    달라진 것이 없는 정책이 매 회차 바뀐 것으로 저장된다."""
    return ",".join(sorted(part.strip() for part in text.split(","))) if text else text


def _apply_rounds(text: str | None) -> list[tuple[date, date]]:
    """신청기간 원문을 회차별 (시작일, 종료일)로 읽는다. 여러 회차는 문자 `\\N`으로 이어져 있다."""
    rounds = []
    for part in re.split(r"\\N|\n", text or ""):
        start, end = parse_period_range_text(part)
        if start and end and start <= end:
            rounds.append((start, end))
    return sorted(rounds)


def _current_round(rounds: list[tuple[date, date]], today: date) -> tuple[date, date] | None:
    """진행 중인 회차, 다음 회차, 마지막 회차 순으로 고른다."""
    if not rounds:
        return None
    return next((r for r in rounds if r[1] >= today), rounds[-1])


def _judge_policy_period(item: dict, today: date) -> dict:
    """신청기간 구분을 우선해 기간을 판정한다. 기준은 모듈 docstring의 "기간 판정"에 있다."""
    code = item["apply_period_code"]
    current = _current_round(_apply_rounds(item["apply_period_text"]), today)
    if code == APPLY_PERIOD_FIXED and current:
        return judge_period(
            start=current[0], end=current[1], today=today, raw_period_text=item["apply_period_text"]
        )

    etc = item["business_period_text"]
    start, end = item["business_period_start"], item["business_period_end"]
    text_start, text_end = parse_period_range_text(etc)
    if not start and not end and text_start and text_end and text_start <= text_end:
        start, end = text_start.isoformat(), text_end.isoformat()
    period = judge_period(
        start=start,
        end=end,
        today=today,
        always_open_hint=code == APPLY_PERIOD_ALWAYS or has_always_open_hint(etc or ""),
        raw_period_text=etc,
    )
    if code == APPLY_PERIOD_CLOSED and not is_expired(period["period_status"]):
        # 신청이 끝난 정책이다. 남은 사업기간을 종료일로 두면 신청 마감일로 읽힌다.
        period |= {
            "period_status": PeriodStatus.EXPIRED,
            "period_end": None,
            "period_basis": "apply_period_closed",
        }
    return period
