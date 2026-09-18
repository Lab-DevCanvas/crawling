"""
복지로 정책 정보 수집

방식: data.go.kr OpenAPI(B554287) 호출 — 목록은 NationalWelfarelistV001, 상세는
NationalWelfaredetailedV001(같은 서비스키로 접근 가능, 2026-08-19 추가).
추출 필드(목록): 서비스명, 소관부처, 지원대상 요약, 상세 URL, 최초등록일
추출 필드(상세, 신규): 지원대상 상세조건, 선정기준, 서비스 내용, 지원주기, 제공방법, 생애주기/대상특성/
관심주제 분류, 신청방법 목록, 문의처, 관련 서식(다운로드 링크), 근거법령

실행법:
    cd Project/crawling
    pip install -r requirements.txt
    python src/collectors/government_policy/bokjiro/bokjiro.py

필요 환경변수(Project/crawling/.env — .env.example 참고):
    DATA_GO_KR_SERVICE_KEY_DECODING

출력: src/collectors/government_policy/bokjiro/res/results_YYYY-MM-DD.json

비고: 이 API는 "당일 신규분"을 별도로 구분해주지 않는다(전체 목록을 페이지 단위로 내려줌).
fetch_today()는 1페이지(최근 100건)만, fetch_all()은 totalCount까지 페이지네이션해 전량을 가져온다.

기간 판정(2026-08-19 확장): 목록/상세 API 어디에도 "접수기간(시작·종료일)" 필드가 없다 — 실제 상세 API
원본 응답을 직접 조회해 확인했다. 복지로가 다루는 서비스 대부분이 상시 운영되는 복지 제도(아이돌봄,
교육비 지원 등)라 애초에 "접수 마감"이라는 개념이 없는 것으로 보인다. 그래서 복지로 항목은 항상
period_status="always_open"으로 저장하고 만료 필터링 대상에서 제외한다(제외할 근거 데이터 자체가 없음).

상세 조회는 항목 수만큼 추가 HTTP 요청이 발생해 실행 시간이 늘어난다. 100건 연속 조회 시 데이터포털
상세 API가 간헐적으로 429 Too Many Requests를 반환하는 것을 테스트 중 확인했다 — 요청 사이 간격과
요청 단위 재시도는 `src/collectors/http.py`의 `request_policy("bokjiro")`가 준다(설정값이라 운영 중
조정 가능). 그래도 실패하면 해당 항목은 목록 필드만 저장하고 상세 필드는 비워둔다(전체 수집을 막지 않음).

출력 데이터 구조 예시(필드별 의미 포함, 2026-08-20 추가 — 실제 데이터를 보지 않아도 구조 파악 가능):
{
  "source": "bokjiro",                  // 고정값 — 데이터 출처 식별자
  "service_id": "WLF00000024",          // 복지로 내부 서비스 ID(상세 API 조회 키)
  "title": "아이돌봄서비스",              // 서비스명
  "department": "성평등가족부",           // 소관부처
  "summary": "...",                     // 서비스 한 줄 요약(목록 API 제공)
  "detail_url": "https://...",          // 복지로 웹사이트 상세페이지 링크(사람이 열람용)
  "first_registered": "20210903",       // 복지로에 최초 등록된 일자(YYYYMMDD) — 신청기간 아님, 주의
  "period_status": "always_open",       // 기간 판정 결과(ongoing/upcoming/always_open/unknown/expired 중 하나) — src/collectors/period.py 참고
  "period_start": null,                 // 판정된 시작일(ISO, 있으면) — 복지로는 접수기간 필드 자체가 없어 항상 null
  "period_end": null,                   // 판정된 종료일(ISO, 있으면) — 복지로는 항상 null
  "period_basis": "always_open_hint",   // 위 판정을 내린 근거(어떤 원본 필드/로직으로 판정했는지)
  "raw_period_text": "복지로 API에 접수기간(시작/종료일) 필드 없음 — 상시 운영 복지 서비스로 판단",  // 판정 근거가 된 원본 텍스트(사람이 재검증할 때 참고)
  "target_detail": "...",               // (상세 API) 지원대상 상세조건 서술
  "selection_criteria": "...",          // (상세 API) 선정기준 서술
  "service_content": "...",             // (상세 API) 실제 제공되는 서비스 내용 서술
  "support_cycle": "수시",               // (상세 API) 지원주기(예: 수시/월 1회 등)
  "provision_method": "기타",            // (상세 API) 제공방법 분류명
  "life_cycle": "아동, 영유아, 청소년",    // (상세 API) 대상 생애주기 분류(콤마 구분 원문 그대로)
  "target_characteristic": "다자녀, ...", // (상세 API) 대상 특성 분류(콤마 구분 원문 그대로)
  "interest_theme": "보호·돌봄, 보육",    // (상세 API) 관심주제 분류(콤마 구분 원문 그대로)
  "apply_methods": ["..."],             // (상세 API) 신청방법 설명 목록(리스트, 항목 없으면 null)
  "contact": "1577-8136",               // (상세 API) 문의처 연락처
  "forms": [{"name": "...", "url": "..."}]  // (상세 API) 관련 서식 목록 — 파일 링크만 저장, 실제 파일 내용은 다운로드하지 않음(범위 밖)
}
"""

import os
import sys
import time
from xml.etree import ElementTree

import httpx

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
from src.collectors import http as collector_http
from src.collectors.base import BaseCollector
from src.collectors.constants import OPEN_API_MAX_PAGES, OPEN_API_PAGE_SIZE
from src.collectors.period import judge_period, today_kst
from src.shared.config import get_settings

LIST_API_URL = (
    "https://apis.data.go.kr/B554287/NationalWelfareInformationsV001/"
    "NationalWelfarelistV001"
)
DETAIL_API_URL = (
    "https://apis.data.go.kr/B554287/NationalWelfareInformationsV001/"
    "NationalWelfaredetailedV001"
)


class BokjiroCollector(BaseCollector):
    source = "bokjiro"

    def __init__(self, service_key: str):
        self.service_key = service_key

    def _fetch_page_raw(self, page_no: int, num_of_rows: int) -> str:
        """목록 API에 네트워크 요청을 보내 raw XML 응답 문자열을 받는다(파싱 없음)."""
        params: dict[str, str | int] = {
            "serviceKey": self.service_key,
            "callTp": "L",
            "pageNo": page_no,
            "numOfRows": num_of_rows,
            "srchKeyCode": "003",
        }
        resp = collector_http.get(LIST_API_URL, source=self.source, params=params)
        resp.raise_for_status()
        return resp.text

    @staticmethod
    def _parse_page(raw_xml: str) -> tuple[list[dict], int]:
        """목록 API의 raw XML을 (항목 리스트, totalCount)로 변환한다. 순수 함수 — 네트워크 호출 없음."""
        root = ElementTree.fromstring(raw_xml)
        result_code = root.findtext("resultCode")
        if result_code != "0":
            raise RuntimeError(f"복지로 API 오류: {root.findtext('resultMessage')}")

        items = [
            {
                "source": "bokjiro",
                "service_id": serv.findtext("servId"),
                "title": serv.findtext("servNm"),
                "department": serv.findtext("jurMnofNm"),
                "summary": serv.findtext("servDgst"),
                "detail_url": serv.findtext("servDtlLink"),
                "first_registered": serv.findtext("svcfrstRegTs"),
            }
            for serv in root.findall("servList")
        ]
        total_count = int(root.findtext("totalCount") or 0)
        return items, total_count

    def _fetch_page(self, page_no: int, num_of_rows: int) -> tuple[list[dict], int]:
        """1페이지를 조회해 (항목 리스트, totalCount)를 반환한다."""
        raw_xml = self._fetch_page_raw(page_no, num_of_rows)
        return self._parse_page(raw_xml)

    def _fetch_detail_raw(self, service_id: str) -> str | None:
        """상세 API에 네트워크 요청을 보내 raw XML 응답 문자열을 받는다(파싱 없음). 429 등 실패 시
        요청 정책(`request_policy`)의 재시도 횟수만큼 다시 시도하고, 그래도 실패하면 None을 반환한다
        (상세는 보강 정보이지 필수 정보가 아니므로 — 목록 필드는 이미 확보돼 있음)."""
        params = {"serviceKey": self.service_key, "callTp": "D", "servId": service_id}
        policy = collector_http.request_policy(self.source)
        last_error: Exception | None = None
        for attempt in range(policy.retry_count + 1):
            try:
                resp = collector_http.get(DETAIL_API_URL, source=self.source, params=params)
                resp.raise_for_status()
                return resp.text
            except httpx.HTTPError as e:
                last_error = e
                if attempt < policy.retry_count:
                    time.sleep(policy.retry_delay_seconds)
        print(f"  [Bokjiro] WARN: 상세 조회 실패({service_id}): {last_error}")
        return None

    @staticmethod
    def _parse_detail(raw_xml: str) -> dict:
        """상세 API의 raw XML을 부가 필드 dict로 변환한다. 순수 함수 — 네트워크 호출 없음.
        resultCode가 실패거나 파싱 자체가 안 되면 빈 dict를 반환한다."""
        try:
            root = ElementTree.fromstring(raw_xml)
        except ElementTree.ParseError:
            return {}

        if root.findtext("resultCode") != "0":
            return {}

        apply_methods = [
            el.findtext("servSeDetailLink")
            for el in root.findall("applmetList")
            if el.findtext("servSeDetailLink")
        ]
        forms = [
            {"name": el.findtext("servSeDetailNm"), "url": el.findtext("servSeDetailLink")}
            for el in root.findall("basfrmList")
            if el.findtext("servSeDetailLink")
        ]

        return {
            "target_detail": root.findtext("tgtrDtlCn") or None,
            "selection_criteria": root.findtext("slctCritCn") or None,
            "service_content": root.findtext("alwServCn") or None,
            "support_cycle": root.findtext("sprtCycNm") or None,
            "provision_method": root.findtext("srvPvsnNm") or None,
            "life_cycle": root.findtext("lifeArray") or None,
            "target_characteristic": root.findtext("trgterIndvdlArray") or None,
            "interest_theme": root.findtext("intrsThemaArray") or None,
            "apply_methods": apply_methods or None,
            "contact": root.findtext("rprsCtadr") or None,
            "forms": forms or None,
        }

    def _fetch_detail(self, service_id: str) -> dict:
        """상세 API(NationalWelfaredetailedV001)를 호출해 부가 필드를 가져온다.
        실패해도 전체 수집을 막지 않도록 예외를 삼키고 빈 값을 반환한다(상세는 보강 정보이지 필수
        정보가 아니므로 — 목록 필드는 이미 확보돼 있음)."""
        raw_xml = self._fetch_detail_raw(service_id)
        if raw_xml is None:
            return {}
        return self._parse_detail(raw_xml)

    def _enrich(self, items: list[dict]) -> list[dict]:
        """목록 항목에 기간 판정(항상 always_open — 위 docstring 참고) + 상세 API 부가 필드를 채운다."""
        request_interval = collector_http.request_policy(self.source).interval_seconds
        enriched = []
        for idx, item in enumerate(items):
            if idx > 0:
                time.sleep(request_interval)
            # 목록·상세 API 어디에도 접수기간 필드 자체가 없음(위 docstring 조사 결과) → 항상 always_open
            period = judge_period(
                today=today_kst(),
                always_open_hint=True,
                raw_period_text="복지로 API에 접수기간(시작/종료일) 필드 없음 — 상시 운영 복지 서비스로 판단",
            )
            item = {**item, **period}
            item.update(self._fetch_detail(item["service_id"]))
            enriched.append(item)
        return enriched

    def fetch_today(self) -> list[dict]:
        """최근 목록 1페이지(최대 OPEN_API_PAGE_SIZE건)를 조회하고, 각 항목의 상세 정보를 보강한다."""
        items, _ = self._fetch_page(page_no=1, num_of_rows=OPEN_API_PAGE_SIZE)
        return self._enrich(items)

    def fetch_all(self) -> list[dict]:
        """totalCount에 도달할 때까지 페이지네이션해 전체 목록을 조회하고, 각 항목의 상세 정보를 보강한다."""
        all_items: list[dict] = []
        page_no = 1
        while page_no <= OPEN_API_MAX_PAGES:
            items, total_count = self._fetch_page(page_no=page_no, num_of_rows=OPEN_API_PAGE_SIZE)
            all_items.extend(items)
            if not items or len(all_items) >= total_count:
                break
            page_no += 1
        return self._enrich(all_items)


if __name__ == "__main__":
    service_key = get_settings().data_go_kr_service_key_decoding
    if not service_key:
        raise SystemExit("DATA_GO_KR_SERVICE_KEY_DECODING이 비어 있다 — .env를 확인한다.")
    collector = BokjiroCollector(service_key=service_key)
    try:
        collector.run(mode="today")
    except Exception as e:
        print(f"[Bokjiro] 실패: {e}")
