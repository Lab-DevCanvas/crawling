"""
복지로 정책 정보 수집

방식: data.go.kr OpenAPI(B554287) 호출 — 목록은 NationalWelfarelistV001, 상세는
NationalWelfaredetailedV001(같은 서비스키로 접근 가능).
추출 필드(목록): 서비스명, 소관부처, 지원대상 요약, 상세 URL, 최초등록일
추출 필드(상세, 신규): 지원대상 상세조건, 선정기준, 서비스 내용, 지원주기, 제공방법, 생애주기/대상특성/
관심주제 분류, 신청방법 목록, 문의처, 관련 서식(다운로드 링크), 근거법령

실행법:
    cd <저장소 루트>
    pip install -r requirements.txt
    python -m src.collectors.government_policy.bokjiro

필요 환경변수(저장소 루트의 .env — .env.example 참고):
    DATA_GO_KR_SERVICE_KEY_DECODING

출력: 수집 결과는 호출자(`src/core/services/collection/crawl_runner.py`)가 MongoDB에 적재한다.
      `COLLECTOR_SAVE_LOCAL_JSON=1`일 때만 디버그용으로
      src/collectors/government_policy/bokjiro/res/results_YYYY-MM-DD.json에도 남긴다(커밋하지 않는다).

비고: 이 API는 "당일 신규분"을 별도로 구분해주지 않는다(전체 목록을 페이지 단위로 내려줌). 그래서
fetch_today()와 fetch_all()은 같고, 목록을 끝까지 받은 뒤 상세를 **받은 지 가장 오래된 순**(처음 본 항목이
먼저)으로 받는다.

호출 한도: 상세 API는 키당 **하루 100건**이다(응답 헤더 `x-ratelimit-limit`, 초과 시 HTTP 429와
`returnReasonCode` 22, `Retry-After` 없음). 요청 간격이나 재시도로 풀리지 않으므로 응답마다
`x-ratelimit-remaining`을 보고 0이 되면 호출을 멈추고, 남은 항목은 다음 회차로 미룬다. 전체 461건을 한
바퀴 도는 데 약 5일이 걸린다. 한도를 다 쓴 날의 다음 회차는 요청을 한 건도 보내지 않는다
(`CollectorContext.quota_exhausted_today`, 판정과 기록은 `crawl_runner`).

기간 판정: 목록/상세 API 어디에도 "접수기간(시작·종료일)" 필드가 없다 — 실제 상세 API
원본 응답을 직접 조회해 확인했다. 복지로가 다루는 서비스 대부분이 상시 운영되는 복지 제도(아이돌봄,
교육비 지원 등)라 애초에 "접수 마감"이라는 개념이 없는 것으로 보인다. 그래서 복지로 항목은 항상
period_status="always_open"으로 저장하고 만료 필터링 대상에서 제외한다(제외할 근거 데이터 자체가 없음).

항목은 상세까지 받았을 때만 저장한다. 상세를 받지 못한 항목은 이번 회차에서 빠지고 기존 문서는 그대로
남는다(`src/collectors/outcome.py`). 요청 간격과 재시도는 `src/collectors/http.py`가 정한다.

출력 데이터 구조 예시(필드별 의미 포함 — 실제 데이터를 보지 않아도 구조 파악 가능):
{
  "source": "bokjiro",                  // 고정값 — 데이터 출처 식별자
  "service_id": "WLF00000024",          // 복지로 내부 서비스 ID(상세 API 조회 키)
  "title": "아이돌봄서비스",              // 서비스명
  "department": "성평등가족부",           // 소관부처
  "summary": "...",                     // 서비스 한 줄 요약(목록 API 제공)
  "detail_url": "https://...",          // 복지로 웹사이트 상세페이지 링크(사람이 열람용)
  "first_registered": "20210903",       // 복지로에 최초 등록된 일자(YYYYMMDD) — 신청기간 아님, 주의
  "period_status": "always_open",       // 기간 판정 결과 — src/collectors/period.py 참고
  "period_start": null,                 // 판정된 시작일(ISO, 있으면) — 복지로는 접수기간 필드 자체가 없어 항상 null
  "period_end": null,                   // 판정된 종료일(ISO, 있으면) — 복지로는 항상 null
  "period_basis": "always_open_hint",   // 위 판정을 내린 근거(어떤 원본 필드/로직으로 판정했는지)
  // 판정 근거가 된 원본 텍스트(사람이 재검증할 때 참고)
  "raw_period_text": "복지로 API에 접수기간(시작/종료일) 필드 없음 — 상시 운영 복지 서비스로 판단",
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
  "forms": [{"name": "...", "url": "..."}]  // (상세 API) 관련 서식 목록 — 링크만 저장(파일 내용은 범위 밖)
}
"""

from xml.etree import ElementTree

from src.collectors import http as collector_http
from src.collectors.base import BaseCollector
from src.collectors.constants import OPEN_API_MAX_PAGES, OPEN_API_PAGE_SIZE
from src.collectors.outcome import CollectorContext
from src.collectors.period import judge_period, today_kst
from src.shared.errors.collection import (
    FailureKind,
    ItemDetailError,
    QuotaExhaustedError,
    SourceConfigError,
)

LIST_API_URL = (
    "https://apis.data.go.kr/B554287/NationalWelfareInformationsV001/NationalWelfarelistV001"
)
DETAIL_API_URL = (
    "https://apis.data.go.kr/B554287/NationalWelfareInformationsV001/NationalWelfaredetailedV001"
)


def _raise_for_gateway_error(root: ElementTree.Element) -> None:
    """공공데이터포털 게이트웨이의 오류 본문(`OpenAPI_ServiceResponse`)을 예외로 바꾼다. 22는 일일
    한도 초과, 그 밖의 코드는 키 미등록 등 설정 문제다."""
    code = root.findtext(".//returnReasonCode")
    if code is None:
        return
    if code == "22":
        raise QuotaExhaustedError(root.findtext(".//errMsg") or "일일 호출 한도 초과")
    raise SourceConfigError(f"공공데이터포털 오류 {code}: {root.findtext('.//errMsg')}")


class BokjiroCollector(BaseCollector):
    source = "bokjiro"
    fetches_detail = True
    uses_collection_context = True

    def __init__(self, service_key: str):
        self.service_key = service_key
        self._context = CollectorContext(last_collected={}, quota_exhausted_today=False)

    def prepare(self, context: CollectorContext) -> None:
        self._context = context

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
        if resp.status_code == 429:
            raise QuotaExhaustedError("복지로 목록 API 호출 한도 소진")
        resp.raise_for_status()
        return resp.text

    @staticmethod
    def _parse_page(raw_xml: str) -> tuple[list[dict], int]:
        """목록 API의 raw XML을 (항목 리스트, totalCount)로 변환한다. 순수 함수 — 네트워크 호출 없음."""
        root = ElementTree.fromstring(raw_xml)
        _raise_for_gateway_error(root)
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

    def _fetch_detail_raw(self, service_id: str) -> str:
        """상세 API의 raw XML 응답을 받는다. 이 응답으로 한도를 다 썼으면 이후 호출을 멈춘다."""
        params = {"serviceKey": self.service_key, "callTp": "D", "servId": service_id}
        resp = collector_http.get_detail(DETAIL_API_URL, source=self.source, params=params)
        if collector_http.quota_spent(resp):
            self.details.stop_for_quota()
        return resp.text

    @staticmethod
    def _parse_detail(raw_xml: str) -> dict:
        """상세 API의 raw XML을 부가 필드 dict로 변환한다. 순수 함수 — 네트워크 호출 없음.
        200 응답이어도 본문이 오류면 예외를 던진다(한도 초과가 200으로 오는 경우 포함)."""
        try:
            root = ElementTree.fromstring(raw_xml)
        except ElementTree.ParseError as e:
            raise ItemDetailError(FailureKind.PERMANENT, f"XML이 아니다: {e}") from e
        _raise_for_gateway_error(root)
        if root.findtext("resultCode") != "0":
            raise ItemDetailError(
                FailureKind.PERMANENT, f"복지로 API 오류: {root.findtext('resultMessage')}"
            )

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

    def _fetch_detail(self, item: dict) -> dict:
        return self._parse_detail(self._fetch_detail_raw(item["service_id"]))

    @staticmethod
    def _with_period(item: dict) -> dict:
        # 목록·상세 API 어디에도 접수기간 필드 자체가 없음(위 docstring 조사 결과) → 항상 always_open
        period = judge_period(
            today=today_kst(),
            always_open_hint=True,
            raw_period_text="복지로 API에 접수기간(시작/종료일) 필드 없음 — 상시 운영 복지 서비스로 판단",
        )
        return {**item, **period}

    def _in_collection_order(self, items: list[dict]) -> list[dict]:
        """처음 본 항목을 먼저, 그다음 받은 지 오래된 순으로 줄 세운다. 한도가 항목 수보다 작아도
        모든 항목이 차례로 갱신되게 한다."""
        seen = self._context.last_collected
        never_seen = [item for item in items if item["service_id"] not in seen]
        known = [item for item in items if item["service_id"] in seen]
        return never_seen + sorted(known, key=lambda item: seen[item["service_id"]])

    def _fetch_list_all(self) -> list[dict]:
        """totalCount에 도달할 때까지 페이지네이션해 전체 목록을 조회한다."""
        all_items: list[dict] = []
        page_no = 1
        while page_no <= OPEN_API_MAX_PAGES:
            items, total_count = self._fetch_page(page_no=page_no, num_of_rows=OPEN_API_PAGE_SIZE)
            all_items.extend(items)
            if not items or len(all_items) >= total_count:
                break
            page_no += 1
        return all_items

    def _collect(self) -> list[dict]:
        tracker = self.details
        if self._context.quota_exhausted_today:
            # 요청을 보내지 않으므로 목록 크기를 모른다. 이연 건수는 아는 항목 수로 센다.
            tracker.deferred = len(self._context.last_collected)
            print("  [bokjiro] 오늘 호출 한도를 이미 다 썼다 — 요청 없이 끝낸다")
            return []
        try:
            items = self._fetch_list_all()
        except QuotaExhaustedError:
            tracker.stop_for_quota()
            tracker.deferred = len(self._context.last_collected)
            return []
        ordered = [self._with_period(item) for item in self._in_collection_order(items)]
        return tracker.enrich(ordered, lambda item: str(item["service_id"]), self._fetch_detail)

    def fetch_today(self) -> list[dict]:
        """전체 목록을 받고, 한도 안에서 받은 지 오래된 항목부터 상세까지 받아 돌려준다."""
        return self._collect()

    def fetch_all(self) -> list[dict]:
        """`fetch_today()`와 같다 — 이 API에는 당일분 구분이 없고, 상세는 한도 안에서만 받을 수 있다."""
        return self._collect()
