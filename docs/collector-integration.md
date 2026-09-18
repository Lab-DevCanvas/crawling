# Collector 연동 표준 — 공통 인프라 · 소스별 수집 흐름 · 신규 collector 추가 절차

> 버전: 2.1 · 최종 갱신: 2026-09-18
> 역할/범위: `src/collectors/` 계층 전체를 다룬다 — 모든 수집기가 공유하는 뼈대(`BaseCollector`,
> 공통 HTTP 정책, 고정 상수, 인스턴스 조립, 단독 실행 규약), 소스 11종이 각각 어떤 방식으로
> 무엇을 수집해 어떻게 MongoDB까지 가는지, 그리고 새 소스를 추가할 때의 체크리스트. 폴더 트리
> 전체는 [`directory-structure.md`](./directory-structure.md), 컬렉션 스키마는
> [`mongodb-schema.md`](./mongodb-schema.md), 환경변수 규칙은
> [`secrets-and-config.md`](./secrets-and-config.md)를 본다.

## 1. BaseCollector 패턴

모든 collector는 `src/collectors/base.py`의 `BaseCollector(ABC)`를 상속한다. 서브클래스는
`source`, `fetch_today()`, `fetch_all()`만 구현하면 재시도·로컬 저장 정책은 베이스 클래스가
공통으로 처리한다(`src/collectors/base.py` docstring 참고).

```python
class BokjiroCollector(BaseCollector):
    source = "bokjiro"                 # 로그 라벨 + raw_<source> 컬렉션명 + 레지스트리 키

    def fetch_today(self) -> list[dict]: ...
    def fetch_all(self) -> list[dict]: ...
```

`run()`은 fetch → transform까지만 하고 items를 반환한다 — collector 계층은 **MongoDB를 모른다.**
MongoDB 적재는 collector 바깥(§3)에서 일어난다. `res/results_YYYY-MM-DD.json` 로컬 저장은
`COLLECTOR_SAVE_LOCAL_JSON=1`을 켰을 때만 추가로 남는 디버깅용 옵션이다(기본 꺼짐 — MongoDB에 이미
저장되는 것과 별도로 컨테이너 쓰기 레이어에 원본을 무한정 중복 적재하지 않기 위함,
`src/collectors/base.py` docstring 참고).

**단독 실행 규약(저장소 전체 공통)**: 수집기 하나를 손으로 돌릴 때는 저장소 루트에서

```bash
python -m src.collectors.<category>.<site>     # 예: python -m src.collectors.contest.allcon
```

각 collector 폴더의 `__main__.py`는 소스명만 넘기고, 실행 본문(필요한 API 키 확인 → 실행 →
예외 한 줄 출력 → 종료 코드)은 `src/collectors/cli.py`의 `run_source_cli()`가 공통으로 갖는다.
그래서 수집기마다 진입점 코드가 조금씩 달라지는 일이 없고, 모듈 상단에서 `sys.path`를 조작할
필요도 없다. 이 경로는 MongoDB에 적재하지 않는다 — 원본 응답을 눈으로 확인하는 용도이고, 정식
실행 경로는 `scripts/run_collectors.py`(cron)와 `/crawl-jobs` API다(§3, §7).

## 2. collector 계층 공통 인프라

같은 값이 수집기마다 복사되지 않도록, 공유되는 것은 전부 아래 네 파일 중 하나가 단일 출처다.

| 파일 | 담는 것 | 담지 않는 것 |
|---|---|---|
| `src/collectors/http.py` | 브라우저 헤더(User-Agent 정의는 이 파일에만 있다), 요청 정책(`request_policy()`), 타임아웃을 채워 주는 `get()`/`post()` | 사이트별 엔드포인트 URL(각 collector의 몫) |
| `src/collectors/constants.py` | 운영 중 바뀌지 않는 고정 상수 — `KST`, 정부 OpenAPI의 페이지 크기·페이지 상한 | 재시도/타임아웃처럼 환경에 따라 조정할 값 |
| `src/shared/config/settings.py` | 운영 중 조정 가능한 실행 정책(아래 표) | 외부 규격에 고정된 값 |
| `src/collectors/factory.py` | `build_collectors()` — 소스명 → collector 인스턴스 조립, 레지스트리 정합성 검사 | 실행·적재 로직(그건 `src/core/services/crawl_runner.py`) |

**고정값이냐 조정값이냐**가 `constants.py`와 `Settings`를 가르는 기준이다. 정부 OpenAPI가 1페이지
100건으로 못박아 둔 값은 환경변수로 뺄 이유가 없고(`constants.py`), 타임아웃·재시도는 운영 중
코드 수정 없이 늘릴 수 있어야 한다(`Settings`).

### 2-1. 실행 정책 설정값

| Settings 필드 | 환경변수 | 기본값 | 쓰는 곳 |
|---|---|---|---|
| `collector_run_retry_count` | `COLLECTOR_RUN_RETRY_COUNT` | `3` | `BaseCollector.run()` — 수집 1회 전체 재시도 |
| `collector_run_retry_delay_seconds` | `COLLECTOR_RUN_RETRY_DELAY_SECONDS` | `180` | 위 재시도 사이 대기 |
| `collector_http_timeout_seconds` | `COLLECTOR_HTTP_TIMEOUT_SECONDS` | `15.0` | `http.get()`/`http.post()` |
| `collector_request_retry_count` | `COLLECTOR_REQUEST_RETRY_COUNT` | `1` | 요청 1건 단위 재시도(복지로 상세, 온통청년 페이지) |
| `collector_request_retry_delay_seconds` | `COLLECTOR_REQUEST_RETRY_DELAY_SECONDS` | `2.0` | 위 재시도 사이 대기 |
| `collector_request_interval_seconds` | `COLLECTOR_REQUEST_INTERVAL_SECONDS` | `0.2` | 연속 요청 사이 대기(레이트리밋 회피) |
| `collector_source_overrides` | `COLLECTOR_SOURCE_OVERRIDES`(JSON) | 아래 | 위 요청 단위 값의 **소스별 예외** |

소스마다 실제로 필요한 값이 다른 부분만 `collector_source_overrides`에 적는다 — 서로 다른 값을
하나로 뭉개지 않으면서 "어느 소스가 왜 다른가"를 한 곳에서 읽게 하기 위함이다. 현재 기본값:

- `youthcenter`: 타임아웃 30초, 요청 간격 0.5초, 페이지 재시도 2회/3초 — 응답이 느리고 연속 호출 시
  간헐적으로 400을 반환한다.
- `jobkorea`, `saramin`: 타임아웃 20초 — 달력/상세 페이지가 무거워 기본값으로는 간헐적으로 끊긴다.

새 필드를 추가할 때는 `Settings`와 `.env.example`을 함께 갱신한다 —
`tests/unit/test_env_example_alignment.py`가 두 목록의 1:1 정렬을 강제한다.

### 2-2. 수집기가 지켜야 할 것

- `httpx.get`/`httpx.post`를 직접 부르지 않는다. `src/collectors/http.py`의 `get()`/`post()`에
  `source=`를 넘기면 그 소스의 타임아웃이 자동으로 붙는다(타임아웃 리터럴을 다시 코드에 적지 않는다).
- 헤더는 `DEFAULT_HEADERS`(정적 HTML 사이트용) 또는 `CALENDAR_HTML_HEADERS`/`CALENDAR_JSON_HEADERS`
  (채용 달력용)를 쓰고, 사이트별로 더 필요하면 `{**DEFAULT_HEADERS, "X-Requested-With": ...}`처럼
  조합한다. 새 User-Agent 문자열을 collector 안에 적지 않는다.
- 요청 간격·요청 단위 재시도가 필요하면 `request_policy(self.source)`가 주는 값을 쓴다.
- "오늘"이 필요하면 `src/collectors/period.py`의 `today_kst()`를 쓴다(`KST`는
  `src/collectors/constants.py`에만 정의돼 있다).

## 3. collector 결과 → MongoDB 적재 흐름

```text
src/collectors/factory.py: build_collectors()      # 소스명 → collector 인스턴스
  → BaseCollector.run()                            # fetch → transform (+ 옵션: 로컬 JSON 저장)
  → src/core/services/crawl_runner.py: store_collector_result(storage, source, items)
      → storage.store_raw_items(source, items)   # CrawlStoragePort
          → src/infra/crawl_storage.py: RawRepository(db, source).upsert_many(items)
              → raw_<source> 컬렉션에 upsert(고유 키는 §4 표의 "고유 ID 필드")
      → src/core/services/normalize.py: source별 정규화 함수로 공통 스키마 변환
      → storage.store_activities(normalized)     # CrawlStoragePort
          → src/infra/crawl_storage.py: ActivityRepository(db).upsert_many(normalized)
              → common_activities 컬렉션에 upsert
```

`src/core/services/crawl_runner.py`가 "실행하고 저장하는" 로직을 갖고, "무엇을 만드는지"는
`src/collectors/factory.py`가 갖는다. 예전에는 조립 코드가 `crawl_runner.py` 안에 있어
`SOURCE_REGISTRY`(`src/collectors/registry.py`)와 소스 목록이 두 벌 존재했고, 한쪽에만 추가해도
조용히 어긋날 수 있었다. 지금은 `build_collectors()`가 호출될 때마다 자신의 빌더 목록과
`SOURCE_REGISTRY`의 키 집합이 정확히 일치하는지 검사해 어긋나면 무엇이 빠졌는지 알려주며
즉시 실패한다(`tests/unit/test_collector_factory.py`가 이를 고정한다).

이 흐름을 두 진입점이 공유한다:

- **cron(정기 실행)**: `scripts/run_collectors.py`가 `MongoCrawlStorage(db)`를 만들어
  `run_all(storage)`를 호출하는 얇은 CLI 래퍼(배포 서버 OS cron으로 스케줄링 —
  `cron/README.md` 참고).
- **수동 트리거(즉시 실행)**: `/crawl-jobs` API(`src/api/routers/crawl_jobs.py`)가
  `MongoCrawlRunner`(내부적으로 같은 `MongoCrawlStorage`를 만든다)를 거쳐
  `run_source(storage, source)` 또는 `run_all(storage)`를 `BackgroundTasks`에서 호출한다(§7).

수집 배치 자신은 MongoDB를 모른다 — 저장은 `CrawlStoragePort`
(`src/core/ports/crawl_storage.py`)로만 하고, 소스별 저장소를 만드는 일은 구현체
`src/infra/crawl_storage.py`가 맡는다(`docs/architecture.md` 참고).

두 진입점이 같은 함수를 타므로 "cron으로 돌렸을 때와 수동으로 돌렸을 때 저장 동작이 다르다"는
종류의 드리프트가 구조적으로 생기지 않는다.

정규화 함수는 소스마다 필드명이 다르므로 **소스 하나당 매핑 함수 하나**를 만든다:

```python
# src/core/services/normalize.py
def _linkareer(item: dict) -> dict:
    return {
        "title": item.get("title"),
        "source": "linkareer",
        "source_native_id": str(item.get("activity_id")),
        "category": "contest",
        "detail_url": item.get("detail_url"),
        "summary": item.get("organization"),
        "period_status": item.get("period_status", "unknown"),
        "period_start": item.get("period_start"),
        "period_end": item.get("period_end"),
        "raw_period_text": item.get("raw_period_text"),
    }

SOURCE_NORMALIZERS: dict[str, Callable[[dict], dict]] = {"linkareer": _linkareer, ...}
```

## 4. 소스별 수집 흐름

11개 소스 전체. "상세 조회"는 목록 1건마다 추가 HTTP 요청이 발생하는지를 뜻하고, "고유 ID 필드"는
`SOURCE_REGISTRY`에 등록된 raw dedup 키다(비어 있으면 title+detail_url 해시로 폴백).

| source | 수집 방식 | 페이징 | 상세 조회 | 고유 ID 필드 | 정규화 category |
|---|---|---|---|---|---|
| `bokjiro` | 정부 OpenAPI(XML) — 목록 `NationalWelfarelistV001`, 상세 `NationalWelfaredetailedV001` | 있음: `fetch_today`는 1페이지(100건), `fetch_all`은 totalCount까지 순회 | 있음(항목마다 상세 API 1건) | `service_id` | `government_policy` |
| `youthcenter` | 정부 OpenAPI(JSON) — `getPlcy` 목록 | 있음: `fetch_today`는 1페이지(100건), `fetch_all`은 totCount까지 순회 | 없음(목록 응답 자체가 상세 수준) | `policy_id` | `government_policy` |
| `linkareer` | HTML 크롤 — `/list/contest`의 `__NEXT_DATA__`(Apollo 캐시) | 없음(목록 첫 화면) | 있음(상세페이지 `__NEXT_DATA__`) | `activity_id` | `contest` |
| `allcon` | AJAX 엔드포인트 POST(`ajax.contest_list.php`) + 상세 HTML | 없음(1페이지만 — 응답의 totalPage가 광고 조인 때문에 검증되지 않음) | 조건부(목록 상태 텍스트로 "마감"이면 상세를 건너뛰고 제외) | `contest_id` | `contest` |
| `campuspick` | HTML 크롤 — `/contest`의 SSR fallback(`#seo-fallback`) | 없음(fallback에 담긴 항목만) | 있음(목록에 기간 정보가 전혀 없어 필수) | `contest_id` | `contest` |
| `data_go_kr` | HTML 크롤 — 공공데이터포털 예선전 목록의 `.item` 카드 | 없음(카드가 1페이지에 모두 나옴) | 없음(상세 링크가 기관별 사이트로 흩어져 일반 파서 불가) | 없음(해시 폴백, 허용목록 등재) | `contest` |
| `linkareer_activity` | HTML 크롤 — `/list/{activity,club,education}` 3개 목록을 한 collector가 순회(`activityTypeID` 필터만 다름) | 없음(목록별 첫 화면) | 있음(상세페이지 `__NEXT_DATA__`) | `activity_id` | `activity` |
| `campuspick_activity` | HTML 크롤 — `/activity`의 SSR fallback(`campuspick`과 같은 파싱, 경로만 다름) | 없음 | 있음 | `activity_id` | `activity` |
| `allforyoung` | HTML 크롤 — RSC 스트리밍 페이로드(`self.__next_f.push`)의 react-query 상태 | 없음(목록 첫 화면) | 있음(상세페이지의 같은 RSC 패턴) | `post_id` | `activity` |
| `saramin` | 공개 JSON API(달력 화면이 호출하는 엔드포인트 직접 호출) | 응답이 월 단위 1건 — 그중 그날 키만 사용 | 없음 | `source_job_id` | `job` |
| `jobkorea` | HTML 크롤 — 일간 상세 팝업 + 공고별 상세페이지 | 없음(하루치 일간 응답 1건. 월간 달력은 하루 앞 6건만 노출해 쓰지 않는다) | 있음(공고마다 상세페이지 1건 + 직무 코드 테이블 1회) | `source_job_id` | `job` |

**기간 판정 시점의 차이**: 대부분의 소스는 collector 단계에서 `src/collectors/period.py`의
`judge_period()`를 호출해 `period_status`/`period_start`/`period_end`/`period_basis`/
`raw_period_text`를 raw에 넣고, 정규화 함수는 그 값을 복사만 한다. 예외가 셋이다.

- `bokjiro`: 목록·상세 API 어디에도 접수기간 필드가 없어(실제 응답을 확인) 항상 `always_open`으로
  저장하고 만료 필터 대상에서 제외한다.
- `saramin`/`jobkorea`: collector는 `start_date`/`deadline` 원문만 저장하고, 정규화 시점에
  `src/core/services/normalize.py`의 `_judge_job_period()`가 판정한다. `judge_period()`가 돌려주는
  5개 필드 중 `period_basis`는 다른 소스와 필드 집합을 맞추기 위해 빼고 4개만 쓴다.

**만료 항목 제외**: `period_status == "expired"`로 판정된 항목만 저장에서 제외한다.
`always_open`/`unknown`은 "언제 끝나는지 모른다"는 뜻이지 "끝났다"는 뜻이 아니므로 보존한다
(`src/collectors/period.py` docstring의 보수적 원칙).

**source 네이밍 규칙**: 같은 사이트에 이미 공모전 collector가 있으면(링커리어·캠퍼스픽) 대외활동
collector의 `source`는 `<site>_activity`로 구분한다 — 같은 사이트라도 raw 컬렉션과 dedup 공간을
완전히 분리하기 위함(`mongodb-schema.md` 참고). 새 사이트만 있으면(요즘것들) 사이트명을 그대로 쓴다.

## 5. 신규 collector 추가 체크리스트

새 사이트를 추가할 때 순서:

1. `src/collectors/<category>/<site>/` 폴더를 만들고 `<site>.py`에 `<Site>Collector(BaseCollector)`를
   작성한다(`docs/coding-standards.md` §1·§6 네이밍/docstring 규칙 그대로). 네트워크 호출
   (`_fetch_*_raw`)과 순수 파싱(`_parse_*`)을 **반드시 분리**한다 — `_parse_*`는 원본 HTML/JSON
   문자열만 받아 결과를 돌려주는 순수 함수여야 fixture 기반 회귀 테스트가 가능하다(9단계).
   HTTP는 `src/collectors/http.py`를 통해서만 부른다(§2-2).
   파일이 300줄을 넘거나 책임이 셋 이상으로 늘어나면 `<site>/` 폴더를 패키지로 바꾸고
   `client.py`(네트워크) / `parser.py`(순수 파싱) / `collector.py`(오케스트레이션 + 래퍼)로 나눈다
   (§6의 `job/jobkorea`, `job/saramin`이 그 형태다).
2. 같은 폴더에 `__main__.py`를 만들어 단독 실행 진입점을 붙인다 — 내용은 네 줄이다.

   ```python
   from src.collectors.cli import run_source_cli

   if __name__ == "__main__":
       raise SystemExit(run_source_cli("<source>"))
   ```

3. 필요하면 `src/collectors/period.py`의 `judge_period()`로 기간 판정 필드 5종을 채운다.
4. `src/core/services/normalize.py`에 `_<site>(item)` 매핑 함수를 추가하고 `SOURCE_NORMALIZERS`에
   등록한다.
5. `src/core/types/persistence/raw/<source>.py`에 raw 필드를 명시한 dataclass를 추가하고
   `RAW_DTO_MAP`(`src/core/types/persistence/raw/__init__.py`)에 등록한다(`mongodb-schema.md`
   "소스별 raw DTO" 참고).
6. `src/collectors/registry.py`의 `_NATIVE_ID_FIELDS`에 원본 고유 ID 필드명을 **반드시** 등록한다.
   이 필드가 없으면 title+detail_url 해시로 자동 폴백하는데, 예외도 테스트 실패도 없이 조용히
   일어나므로 "등록을 깜빡함"과 "그 사이트에 진짜 고유 ID가 없어서 의도적으로 해시를 씀"을 코드만
   보고는 구분할 수 없다. 그 사이트에 정말 안정적인 고유 ID가 없는 경우에만 `None`으로 두고
   **같은 파일의 `NATIVE_ID_FALLBACK_ALLOWLIST`에 이유와 함께 소스명을 추가**한다 — 추가하지 않으면
   `tests/unit/test_raw_dto_registry.py`가 실패해 등록 누락을 바로 알려준다. `SOURCE_REGISTRY`가
   native_id 필드·정규화 함수(4)·DTO(5)를 `SourceSpec` 하나로 묶어 자동 조립하므로 4~6단계만 각각
   등록하면 된다. DTO 등록(5)을 빠뜨리면 `src/collectors/registry.py` import 시점에 어떤 소스가
   빠졌는지 알려주는 `ValueError`가 난다.
7. `src/collectors/factory.py`의 `_builders()`에 한 줄 추가한다(API 키가 필요하면 bokjiro/youthcenter
   예시처럼 키가 없을 때 `None`을 반환하는 빌더 함수를 쓴다). 이 한 곳만 등록하면 cron과 수동 트리거
   API 양쪽에서 새 소스를 즉시 쓸 수 있다. 6단계를 하고 여기를 빠뜨리면(또는 그 반대면)
   `build_collectors()`가 즉시 `ValueError`로 알려준다.
8. `python scripts/gen_source_enum.py`를 실행해 `RawSource` Enum(`src/shared/generated/
   raw_source_enum.py`)을 재생성한다 — 잊으면 `tests/unit/test_generated_source_enum.py`가 실패한다.
9. 새 환경변수가 필요하면 `Settings` 필드와 `.env.example` 키를 함께 추가한다
   ([`secrets-and-config.md`](./secrets-and-config.md)). 실행 정책값이면 §2-1 표도 갱신한다.
10. `tests/unit/`에 정규화 함수(또는 기간 판정 등 순수 로직) 최소 테스트를 추가한다. `_parse_*`
    함수에 대해서는 실제 사이트에서 한 번 받아 저장한 fixture(HTML/JSON)로 회귀 테스트도 추가한다
    (`testing.md` "collector fixture 회귀 테스트" 참고).
11. §4의 소스별 수집 흐름 표에 새 행을 추가한다.

이 순서를 지키면 API 서버 코드(`src/api/`)는 전혀 건드리지 않고도 새 소스가 `/activities`에서
바로 조회 가능해진다 — `common_activities`가 이미 소스 불문 공통 스키마이기 때문이다.

## 6. 큰 collector를 패키지로 나누는 기준

한 파일이 (1) HTTP 수집 (2) HTML/JSON 파싱 (3) 부가 데이터 로딩·캐시 (4) 오케스트레이션
(5) `BaseCollector` 래퍼를 모두 갖고 있으면, 파싱만 바꾸고 싶을 때도 네트워크 코드를 함께 읽어야
하고 파싱 회귀 테스트가 네트워크 코드에 끌려 들어간다. 그래서 커진 collector는 폴더를 패키지로
바꾸고 책임별 파일로 나눈다. 현재 그렇게 나뉜 것은 채용 소스 둘이다.

```text
src/collectors/job/jobkorea/
├── client.py          # 네트워크 호출. 엔드포인트 URL·헤더의 단일 출처, 파싱은 하지 않는다
├── parser.py          # 순수 파싱. 원본 문자열만 받아 dict/list를 돌려준다(fixture 회귀 테스트 대상)
├── classification.py  # 직무 코드→이름 룩업 테이블의 원격 로딩·캐시
├── collector.py       # 위 셋을 엮는 오케스트레이션 + JobkoreaCollector
└── __main__.py        # python -m src.collectors.job.jobkorea

src/collectors/job/saramin/   # client.py / parser.py / collector.py / __main__.py
```

**캐시는 전역 변수로 두지 않는다.** 잡코리아 직무 코드 테이블은 예전에 모듈 전역 딕셔너리에
캐시했는데, 전역 가변 상태는 테스트끼리 캐시를 물려받아 실행 순서에 따라 결과가 달라지고 캐시를
비울 소유자도 불분명하다. 지금은 `ClassificationTable` 인스턴스가 캐시를 갖고,
`JobkoreaCollector`가 그 인스턴스의 수명을 소유한다(같은 collector로 여러 번 수집해도 원격 조회는
한 번, 로딩에 실패하면 빈 표로 진행하고 다음 호출에서 다시 시도).

**순수 파싱 모듈은 네트워크 상수를 복사하지 않는다.** `jobkorea/parser.py`의 `parse_day()`는
상대 링크를 절대 URL로 만들 기준을 인자(`base_url`)로 받는다 — 엔드포인트 URL의 단일 출처는
`client.py`이기 때문이다.

**저장소 루트의 `main.py`는 레거시 진입점이다** — 실제 실행 경로는 `scripts/run_collectors.py`
(→ `src/core/services/crawl_runner.py`)이고, `main.py`는 과거 출력 포맷(`res/results_YYYY-MM-DD.json`의
`{"jobs": {...}}` 구조)이 필요한 경우에만 쓴다.

**확장 후보(아직 미구현)**: 씽유(공모전 사이트라 "공모전 제외" 원칙과 겹쳐 범위에서 제외),
드림스폰·더드림(장학금 — 별도 도메인으로 취급해 범위에서 제외). 필요해지면 §5 절차로 추가한다.

## 7. 수동 크롤링 트리거 API (`/crawl-jobs`)

cron(매일 KST 12시/18시 자동 실행, `cron/README.md`)과 별개로, 특정 소스 하나 또는 전체 소스를 사람이
즉시 실행시키고 싶을 때 쓰는 API다.

```text
POST /crawl-jobs {"source": "linkareer"}   # 또는 {} / {"source": "all"} → 전체 소스
  → CrawlJobService.create_job() — crawl_jobs 컬렉션에 status="pending"으로 즉시 저장, id 반환
  → 라우터가 background_tasks.add_task(service.execute_job, job_id) 예약
  → 202 Accepted로 즉시 응답(크롤링 완료를 기다리지 않음)

(백그라운드에서, 응답 전송 이후)
CrawlJobService.execute_job(job_id)
  → status="running"으로 갱신
  → src/infra/crawl_runner.py: MongoCrawlRunner가 run_source(storage, source) 또는
    run_all(storage) 호출
      (cron이 타는 것과 완전히 동일한 저장 로직 — §3 참고)
  → 성공: status="completed" + result(수집 건수 등)
  → 실패: status="failed" + error(마지막 예외 메시지) — 예외를 다시 던지지 않고 여기서 흡수한다
    (백그라운드 태스크의 예외는 어차피 HTTP 클라이언트에 전달되지 않으므로, "예외를 삼키지 않는다"는
    coding-standards.md 원칙의 의도적 예외 — docs/error-handling-and-logging.md 참고)

GET /crawl-jobs/{job_id}
  → status(pending|running|completed|failed)와 result/error 조회. MongoDB에 저장되므로 API 서버가
    재시작돼도 과거 작업 이력이 남아있다.
```

**인증은 아직 붙이지 않았다**(데모/내부용 엔드포인트 — 추후 별도 라운드에서 처리).
`CrawlJobService`는 repository 하나가 아니라 `CrawlRunnerPort`
(`src/core/ports/crawl_runner.py`)를 주입받는다 — 실행할 소스가 요청 시점에야 정해지고 소스별
저장소를 그때그때 만들어야 하기 때문이다. MongoDB 핸들을 아는 것은 구현체
`src/infra/crawl_runner.py`뿐이다(`docs/layer-responsibilities.md` 참고). 테스트는
`tests/api/test_crawl_jobs.py`(`src.infra.crawl_runner`의 `run_source`/`run_all`을
monkeypatch해 실제 네트워크 호출 없이 검증)와 `tests/unit/test_crawl_runner.py`,
`tests/unit/test_crawl_job_repository.py`를 본다.
