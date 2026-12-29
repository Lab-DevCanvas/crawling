# Collector 연동 표준 — 공통 인프라 · 소스별 수집 흐름 · 신규 collector 추가 절차

> 버전: 2.43 · 최종 갱신: 2026-12-29
> 역할/범위: `src/collectors/` 계층 전체를 다룬다 — 모든 수집기가 공유하는 뼈대(`BaseCollector`,
> 공통 HTTP 정책, 고정 상수, 인스턴스 조립, 단독 실행 규약), 소스 13종이 각각 어떤 방식으로
> 무엇을 수집해 어떻게 MongoDB까지 가는지, 그리고 새 소스를 추가할 때의 체크리스트. 폴더 트리
> 전체는 [`directory-structure.md`](./directory-structure.md), 컬렉션 스키마는
> [`mongodb-schema.md`](./mongodb-schema.md), 환경변수 규칙은
> [`secrets-and-config.md`](./secrets-and-config.md)를 본다.

## 채용 홈페이지 지원 URL 보충

상세 HTML의 RSC 청크를 합쳐 대상 공고의 `POSITION_JOB` 접수 옵션을 읽는다. 해당 쿼리가
없는 기존 공고는 `JOBS` 접수 옵션을 읽는다. 추천 공고는 제외한다. 확인된 홈페이지 지원
주소를 `application_url`에 담고, 다른 지원 방식은 `null`로 둔다. 접수 구조 누락, 잘못된
주소, 복수 목적지는 상세 실패다. 버튼 클릭이나 로그인은 필요하지 않다.
필드의 저장·조회 의미는 [MongoDB 스키마](mongodb-schema.md)의 지원 URL 절이 소유한다.

사람인은 공개 모바일 상세의 접수방법 `a.sri_link_homepage_apply`에서 대상 공고 ID와
`data-href`를 확인한다. 기업 대표 홈페이지와 별도로 보존하며 로그인·지원 추적 경로를
요청하지 않는다. 기업별 사람인 채용관은 접수방법의 HTTPS 하위 도메인 첫 화면과 그 기업의 지원 화면(`/service/<기업>/…`)만
허용한다. 접수방법이 없거나 ID·외부 주소가 잘못되면 미확인 실패로 남긴다. 지원 주소만 잘못됐으면
기업 대표 주소와 본문은 저장한다.

사람인 달력은 늦게 올라온 공고도 그 공고의 시작일 칸에 싣는다. 그래서 오늘 칸과 함께 최근 30일
칸을 보고, 저장돼 있지 않고 마감되지 않은 공고를 회차당 60건까지 받는다. 넘친 것은 이연으로 세고
다음 회차가 이어받는다. 두 숫자는 `src/collectors/job/saramin/collector.py`가 소유한다.

기존 공고는 새 수집기 버전을 배포한 뒤 다음 순서로 보충한다. 이전 버전의 수집기는 재수집할 때
새 raw 필드를 지울 수 있다.

```bash
python scripts/backfill_jobkorea_application_urls.py --dry-run --limit 20
python scripts/backfill_jobkorea_application_urls.py --limit 100 --delay 1
python scripts/backfill_saramin_application_urls.py --dry-run --limit 20
python scripts/backfill_saramin_application_urls.py --limit 100 --delay 1
```

- 기본 대상은 마감일이 오늘(KST) 이후이거나 미상인 raw 공고다. `--include-expired`는 마감
  공고도 포함한다. 상세 페이지가 사라졌으면 실패로 남긴다.
- `--limit`는 ID 순으로 확인할 원본 수다. 마지막 요약의 `after`를 다음 실행의 `--after`로
  넘겨 이어간다. 실패 항목은 그 ID 이전부터 재실행한다. 이미 확인된 URL은 재요청하지 않는다.
- raw 필드 없음·빈 문자열은 미확인이라 상세를 조회한다. `null`은 확인된 홈페이지 지원 없음이다.
  기존 URL은 공통 문서의 빈 값을 보충하는 데 재사용하므로 두 저장 사이 중단도 재실행으로 복구한다.
- `--dry-run`도 원천 조회는 하지만 DB에는 쓰지 않는다. 항목별 JSON과 마지막 요약이 stdout에
  나오므로 실행 로그를 보관한다. 실패·공통 문서 누락이 있으면 종료 코드 1이며 다음 항목은 계속한다.
- raw의 다른 내용과 전체 수집 시각은 보존하고 URL 변경의 해시·버전 이력을 갱신한다.
  공통 문서는 URL만 조건부 갱신하며, 검색 이벤트가 켜져 있으면 색인 이벤트도 남긴다.

## 1. BaseCollector 패턴

모든 collector는 `src/collectors/base.py`의 `BaseCollector(ABC)`를 상속한다. 서브클래스는
`source`, `fetch_today()`, `fetch_all()`만 구현하면 재시도·로컬 저장 정책은 베이스 클래스가
공통으로 처리한다(`src/collectors/base.py` docstring 참고).

```python
class BokjiroCollector(BaseCollector):
    source = "bokjiro"  # 로그 라벨 + raw_<source> 컬렉션명 + 레지스트리 키

    def fetch_today(self) -> list[dict]: ...
    def fetch_all(self) -> list[dict]: ...
```

`run()`은 fetch → transform까지만 하고 items를 반환한다 — collector 계층은 **MongoDB를 모른다.**
MongoDB 적재는 collector 바깥(§3)에서 일어난다. `res/results_YYYY-MM-DD.json` 로컬 저장은
`COLLECTOR_SAVE_LOCAL_JSON=1`을 켰을 때만 추가로 남는 디버깅용 옵션이다(기본 꺼짐 — MongoDB에 이미
저장되는 것과 별도로 컨테이너 쓰기 레이어에 원본을 무한정 중복 적재하지 않기 위함,
`src/collectors/base.py` docstring 참고). 이렇게 남은 파일은 디버그 산출물이라 저장소에 커밋하지
않는다 — `.gitignore`가 `res/`를 무시한다.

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
| `src/collectors/factory.py` | `build_collectors()` — 소스명 → collector 인스턴스 조립, 레지스트리 정합성 검사 | 실행·적재 로직(그건 `src/core/services/collection/crawl_runner.py`) |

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
| `collector_request_interval_seconds` | `COLLECTOR_REQUEST_INTERVAL_SECONDS` | `0.2` | 연속 요청 사이 대기(레이트리밋 회피). 링커리어 둘은 1초, 온통청년은 0.5초다 |
| `collector_detail_max_attempts` | `COLLECTOR_DETAIL_MAX_ATTEMPTS` | `3` | `http.get_detail()` — 일시 오류 시 총 시도 횟수 |
| `collector_detail_backoff_seconds` | `COLLECTOR_DETAIL_BACKOFF_SECONDS` | `2.0` | 위 재시도의 첫 대기(지수 백오프) |
| `collector_retry_after_max_seconds` | `COLLECTOR_RETRY_AFTER_MAX_SECONDS` | `120.0` | 이보다 긴 `Retry-After`는 한도 소진으로 본다 |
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
  → src/core/services/collection/crawl_runner.py: store_collector_result(storage, source, items)
      → storage.store_raw_items(source, items)   # CrawlStoragePort
          → src/infra/crawl_storage.py: RawRepository(db, source).upsert_many(items)
              → raw_<source> 컬렉션에 upsert(고유 키는 §4 표의 "고유 ID 필드")
      → src/core/services/collection/schema_mapping.py: source별 정규화 함수로 공통 스키마 변환
      → storage.store_activities(normalized)     # CrawlStoragePort
          → src/infra/crawl_storage.py: ActivityRepository(db).upsert_many(normalized)
              → common_activities 컬렉션에 upsert
```

`src/core/services/collection/crawl_runner.py`가 "실행하고 저장하는" 로직을 갖고, "무엇을 만드는지"는
`src/collectors/factory.py`가 갖는다. `build_collectors()`는 호출될 때마다 자신의 빌더 목록과
`SOURCE_REGISTRY`(`src/collectors/registry.py`)의 키 집합이 정확히 일치하는지 검사해, 어긋나면
무엇이 빠졌는지 알려주며 즉시 실패한다 — 소스 목록이 두 벌로 갈라져 조용히 어긋나는 것을 막는
장치다(`tests/unit/test_collector_factory.py`가 이를 고정한다).

`upsert`의 실제 동작은 raw와 common이 다르다. `ActivityRepository.upsert_one()`은
`(source, source_native_id)` 키로 `find_one_and_update(..., upsert=True)` 한 번이지만,
`RawRepository.upsert_one()`(`src/infra/repositories/raw_repository.py`)은 원문 내용을 비교해
원문이 바뀌었을 때만 갱신하고 교체 직전 문서를 `raw_<source>_versions`에 보존한다 — 자세한 내용은
[`mongodb-schema.md`](./mongodb-schema.md)가 소유한다.

여러 건을 저장하는 `upsert_many()`는 둘 다 **묶음으로 읽어 달라진 것만** `upsert_one()`으로 쓰고,
그대로인 것은 마지막 확인 시각만 한 번에 갱신한다. 전체 목록을 매번 받는 소스는 수천 건 중 대부분이
그대로여서, 건마다 DB를 오가면 그것만으로 작업 제한 시간을 넘긴다.

이 흐름을 두 진입점이 공유한다:

- **cron(정기 실행)**: `scripts/run_collectors.py`가 `MongoCrawlStorage(db)`를 만들어
  `run_all(storage)`를 호출하는 얇은 CLI 래퍼(§3-1).
- **수동 트리거(즉시 실행)**: `/crawl-jobs` API(`src/api/routers/crawl_jobs.py`)가
  `MongoCrawlRunner`(내부적으로 같은 `MongoCrawlStorage`를 만든다)를 거쳐
  `run_source(storage, source)` 또는 `run_all(storage)`를 `BackgroundTasks`에서 호출한다(§7).

**소스 활성화 확인은 두 경로가 공유한다.** `run_source()`/`run_all()`은 collector를 돌리기 전에
`storage.is_source_enabled(source)`를 먼저 본다 — `source_configs`에 그 소스의 레코드가 있고
`enabled=False`면 수집하지 않는다(레코드 자체가 없으면 활성으로 본다). `run_all()`은 그런 소스를
반환값의 `skipped` 목록에 담고 넘어가고, `run_source()`는 `SourceDisabledError`(409)를 던진다.

수집 배치 자신은 MongoDB를 모른다 — 저장은 `CrawlStoragePort`
(`src/core/ports/crawl_storage.py`)로만 하고, 소스별 저장소를 만드는 일은 구현체
`src/infra/crawl_storage.py`가 맡는다(`docs/architecture.md` 참고).

두 진입점이 같은 함수를 타므로 "cron으로 돌렸을 때와 수동으로 돌렸을 때 저장 동작이 다르다"는
종류의 드리프트가 구조적으로 생기지 않는다.

정규화 함수는 소스마다 필드명이 다르므로 **소스 하나당 매핑 함수 하나**를 만든다:

```python
# src/core/services/collection/schema_mapping.py
def _linkareer(item: dict) -> dict:
    return {
        "title": item.get("title"),
        "source": "linkareer",
        "source_native_id": str(item.get("activity_id")),
        "category": "contest",
        "detail_url": item.get("detail_url"),
        # 본문만 넣는다. 본문이 없으면 비우고 기관명으로 대신하지 않는다.
        "summary": item.get("detail_text"),
        "period_status": item.get("period_status", "unknown"),
        "period_start": item.get("period_start"),
        "period_end": item.get("period_end"),
        "raw_period_text": item.get("raw_period_text"),
    }

SOURCE_NORMALIZERS: dict[str, Callable[[dict], dict]] = {"linkareer": _linkareer, ...}
```

### 3-1. cron 정기 수집이 실제로 도는 순서

스케줄은 `cron/crontab.example`이 단일 출처다(등록 방법과 타임존 근거는 [`cron/README.md`](../cron/README.md)).
등록된 한 줄이 배포 서버에서 하는 일은 "`cron/collect_all.sh`를 실행하고 그 표준출력/표준에러를
VM 홈 디렉터리의 로그 파일에 덧붙이는 것"이 전부다. 실행되면 아래 순서로 진행된다.

1. `cron/collect_all.sh`가 `run_collectors.py --list`로 실행 대상 소스 목록을 얻는다(목록의 단일
   출처는 `build_collectors()`다 — 셸 스크립트에 소스 이름을 적어두지 않는다).
2. 소스마다 **별도 컨테이너**를 띄워 `python scripts/run_collectors.py <source>`를 실행한다.
   컨테이너는 메모리 상한이 걸린 채 뜨고 소스가 끝나면 사라진다. 소스끼리 **순차** 실행이며
   동시 실행은 없다 — 상대 사이트에 동시 부하를 주지 않고, e2-micro 1GB RAM 안에서 돌기
   위해서다. 프로세스를 소스마다 끊는 이유는 [`cron/README.md`](../cron/README.md)
   "왜 소스마다 별도 컨테이너인가"가 소유한다.
3. 각 컨테이너 안에서 `scripts/run_collectors.py`가 `.env`를 로드하고 `get_batch_db()` →
   `ensure_indexes()`로 인덱스를 보장한 뒤 `MongoCrawlStorage(db, retry)`를 만들어 `run_source()`에
   넘긴다. 활성화 확인 → `collector.run(mode="today")`(=`fetch_today()` + 재시도) →
   `store_collector_result()`로 raw·common 적재 순이다.
4. 소스마다 적재 건수(또는 실패 사유)를 콘솔에 출력하고, 마지막에 루프가 실패한 소스를 모아
   한 줄로 요약한다.

`python scripts/run_collectors.py`를 인자 없이 부르면 예전처럼 전체 소스를 **한 프로세스에서**
순차 실행한다(`run_all()`). 개발 중 한 번에 돌려보는 용도로 남아 있는 형태이고, 배포 서버의
정기 수집 경로는 위의 소스별 컨테이너다.

**실패하면 어떻게 되는가**는 층별로 나뉜다. 분류 기준과 근거는
[`error-handling-and-logging.md`](./error-handling-and-logging.md) §1이 소유한다.

| 실패 층위 | 담당 | 동작 |
|---|---|---|
| 항목 상세 1건 | `src/collectors/http.py`의 `get_detail()` | 일시 오류는 총 3회 지수 백오프, 404/410은 영구 실패, 그 밖의 4xx는 설정 오류, `Retry-After` 없는 429는 한도 소진으로 분류한다 |
| 항목 1건 | `DetailTracker`(`src/collectors/outcome.py`) | 상세를 못 받으면 **그 항목을 저장하지 않고** `collection_failures`에 남긴다. 기존 문서는 그대로 둔다. 한도 소진이면 호출을 멈추고 남은 항목을 이연으로 센다. 일시 오류가 연달아 10건이면 사이트가 거절하는 것으로 보고 멈춘 뒤, 남은 항목을 다음 회차로 미룬다 |
| 항목 1건(덧붙이는 상세) | 같은 곳 | 상세가 **값만 더하는** 소스(`detail_completes_item = False`)는 못 받아도 항목을 남기고, 실패는 똑같이 기록한다 — 값 하나를 못 얻었다고 이미 가진 항목을 버리지 않는다 |
| HTTP 요청 1건(목록) | `src/collectors/http.py`의 `get()`/`post()` | `request_policy(source)`의 요청 단위 재시도 횟수만큼 그 요청만 다시 보낸다(§2-1) |
| 수집 1회 전체 | `BaseCollector.run()` | `collector_run_retry_count`회까지 `fetch_today()` 전체를 다시 시도하고(사이 대기 `collector_run_retry_delay_seconds`), 모두 실패하면 마지막 예외를 다시 던진다 |
| 소스 하나 | `cron/collect_all.sh`의 루프(전체 실행 시에는 `run_all()`) | 그 소스의 컨테이너가 0이 아닌 코드로 끝나면 실패로 기록하고 **다음 소스로 넘어간다** — 한 소스 실패가 나머지 수집을 막지 않는다 |
| 저장 | `src/infra/retry.py`의 `StorageRetry` | 연결 계열 오류만 총 3회 다시 시도한다. 수집은 다시 돌리지 않는다. 그래도 안 되면 그 소스를 `FAILED`로 끝낸다 |
| VM 전체 | 메모리 상한(`--memory`) | 수집이 상한을 넘으면 커널이 그 컨테이너만 종료한다(종료 코드 137). API 컨테이너와 호스트는 영향을 받지 않는다 — [`cron/README.md`](../cron/README.md) "사고 이력" |

`scripts/run_collectors.py`는 실패한 소스가 있으면 종료 코드 1로 끝나고(등록되지 않은 소스 이름을
받으면 2), `cron/collect_all.sh`도 실패가 하나라도 있으면 1로 끝난다 — cron 로그에서 성공 실행과
실패 실행이 종료 코드로 구분된다. 운영자가 비활성화한 소스는 고장이 아니므로 실패로 세지 않는다.
cron은 이 실패를 재실행하지 않는다(다음 정기 실행이 같은 소스를 다시 수집하고,
그 사이 즉시 다시 돌리고 싶으면 §7의 `/crawl-jobs`를 쓴다). 배포된 서버가 실제로 수집을 하고
있는지는 별도로 `.github/workflows/server-verify.yml`이 매일 확인한다([`ci-cd.md`](./ci-cd.md)).

## 4. 소스별 수집 흐름

사람인은 본문이 없으면 기업·근무지·마감 중 두 가지 이상이 있는 경우에만 채용 목록 기준임을 명시한 요약을 만든다. 본문 필드는 비워 두며 이후 원문이나 OCR 본문을 확보하면 목록 요약을 교체한다.

사람인 본문이 비어 있고 사람인 CDN의 채용 포스터가 한 장이면 수동으로 보충할 수 있다.
`GOOGLE_VISION_API_KEY`가 있으면 공식 Vision API에만 전용 키를 헤더로 보낸다.
키는 Vision 서비스와 운영 서버의 외부 IP로 제한한다. 키가 없으면 `GOOGLE_CLOUD_PROJECT`와
애플리케이션 기본 인증 정보(ADC)를 사용한다.
`python -m scripts.backfill_saramin_ocr 공고ID --preview`는 이미지 해시별로 로컬에
텍스트를 저장하고 경로와 검토용 해시를 출력한다. 첫 인식에는 과금될 수 있다.
표의 읽기 순서와 마감일, 연락처 등을 검토한 뒤 같은 환경에서
`python -m scripts.backfill_saramin_ocr 공고ID --apply 검토용해시`를 실행하면 원본과 공통 문서의
빈 본문과 공통 문서의 빈 요약을 보충한다. 이미 원본에 본문이 있으면 그 값으로 공통 문서만 복구한다.
정기 수집은 `POSTER_OCR_MONTHLY_LIMIT`가 양수일 때만 사람인·잡코리아·링커리어 공모전과 대외활동·요즘것들에서 자동 인식한다.
기본값 0에서는 자동 호출을 끄고 수동 미리보기는 별도로 허용한다. 양수이면 수동 미리보기와
정기 수집이 한국 시간 월별 요청 한도를 공유한다. 이미지 캐시 적중은 차감하지 않는다. 링커리어 공모전·대외활동과 요즘것들은 전체 한도를 사용할 수 있다. 채용과 수동 미리보기는 합산해 월 한도의 25%(올림)까지만 사용한다. 월 800회일 때 일반 요청은 최대 200회다.
Airflow의 `collect_sources`는 `scripts/run_collectors.py`를 통해 저장 전에 포스터를 읽는다.
일반 요청 또는 전체 월 한도가 차면 정기 수집은 같은 컨테이너의 Tesseract(한국어·영어)로 전환한다.
이미지별로 한도를 다시 확인하므로 한국 시간 다음 달부터 새 이미지는 Vision을 다시 쓴다.
양쪽 결과는 이미지 해시로 공유하고 로컬 인식은 사용량에서 제외한다. 인식 실패는 다음에 재시도할 수 있다.
LS메카피온은 날짜별로 등록된 이미지의 HTTPS 연결이 인증서 검증 오류로 실패하면 동일 URL에서
정상 TLS로 확보한 포스터만 사용한다. `verified_posters`의 보관 기간은 45일이며 SHA-256이 다른 사본은 거부한다.
수동 미리보기에는 이 자동 전환을 적용하지 않는다.
우선 세 소스는 본문과 이미지 주소를 함께 수집한다. 본문이 있어도 참여 방식이 비어 있으면 포스터를 읽고 확인된 방식만 원문의 `poster_activity_mode`에 담는다. 본문과 공개 조건의 판정이 우선한다. 채용은 본문이 비었을 때만 읽는다.
정기 인식에서는 로고·배너 등 장식용 파일명, 짧은 변이 180픽셀 미만인 이미지, 가로가 세로의 4배 이상인 이미지를 건너뛴다. 한 장이 실패해도 다른 이미지는 처리한다.
중복 제거한 본문 이미지가 1~4장(사람인은 8장까지)인 경우 허용한
공고 CDN 및 LS메카피온의 날짜별 편집기 이미지 경로에서 PNG·JPEG만 읽는다. 빈 본문은 인식 결과가 80자 이상 60,000자 미만이면 채운다. 우선 소스는 80자 미만이어도 방식은 판정한다.
잡코리아는 상세 설명 프레임에서 직접 얻은 80자 이상 본문을 우선한다. OCR 실패는 공고 저장을
막지 않는다. 사람인은 재수집 본문이 비었을 때만 같은 공고 번호·제목·이미지 주소 목록(순서 포함)의
직전 본문을 재사용한다. 이미지 주소가 비었거나 새 본문이 있으면 재사용하지 않는다.
같은 주소의 이미지 파일만 바뀌면 새 본문을 읽을 때까지 기존 본문이 남을 수 있다.
링커리어는 상세 HTML, 요즘것들은 설명이 없을 때 본문 HTML에서 글을 먼저 읽는다.
본문 필드가 있는 소스는 적재 시 본문 누락 수와 전체 건수를 경고 로그로 남긴다.

LH 정기 수집은 OCR 한도와 독립적으로 공고 첨부 중 파일명에 공고·모집·분양광고문이 포함된 PDF 한 건을 공고 우선으로 읽는다.
신청서·양식·제출서류는 제외한다. 12 MB 이하 문서의 앞 3쪽에서 최대 12,000자를 발췌한다.
80자 또는 한글 30자에 못 미치면 본문을 비워 두며 첨부 링크와 공급 조건은 그대로 유지한다.

사람인은 상세에서 **기업 자체 주소**(메타 설명의 `홈페이지:` 줄)만 읽어 `homepage_url`에 둔다.
공고별 외부 지원 링크는 사람인 `robots.txt`가 막은 경로를 거치므로 받지 않는다 — 그 판단은
[소스별 수집 허용 범위](./source-crawl-policy.md)가 소유한다. 주소가 없으면 **비운다**(집계
사이트 주소로 메우지 않는다). 그 값은 검색 뷰의 `search_official_url`로 간다.

공모전 소스 allcon·linkareer는 상세 본문을 raw의 `detail_text`에 문단 단위로 보존한다. 링커리어는 요청한 공고 ID의 Apollo 객체와 그 본문 참조를 읽으며 이전 상세 형식도 지원한다. 목록 요약에는 본문 전체를 복사하지 않는다.


13개 소스 전체. "상세 조회"는 목록 1건마다 추가 HTTP 요청이 발생하는지를 뜻하고, "고유 ID 필드"는
`SOURCE_REGISTRY`에 등록된 raw dedup 키다(비어 있으면 title+detail_url 해시로 폴백). "raw DTO"는
`src/core/types/persistence/raw/<source>.py`에 정의돼 `RAW_DTO_MAP`에 등록된 dataclass다 —
`raw_<source>` 컬렉션의 필드 정의가 그 파일에 있다.

"수집 시점 category"는 `src/core/services/collection/schema_mapping.py`가 소스 단위로 붙이는 **잠정값**이다. 수집
시점에는 문서 내용을 읽지 않으므로 소스만 보고 정할 수 있는 값이 한계이고, 최종 카테고리는 정제
배치의 AI 분류(`src/core/services/refinement/categorization.py`의 `CATEGORY_CHOICES` 8종이 유일 진실)가 다시
정한다([`data-refinement.md`](./data-refinement.md)). 정부 정책 두 소스에 `youth-policy`가 붙는 것도
그 8종 중 가장 근접한 기본값이라서이지, 그 소스의 모든 문서가 청년정책이라는 뜻이 아니다.

| source | 수집 방식 | 페이징 | 상세 조회 | 고유 ID 필드 | raw DTO | 수집 시점 category |
|---|---|---|---|---|---|---|
| `bokjiro` | 정부 OpenAPI(XML) — 목록 `NationalWelfarelistV001`, 상세 `NationalWelfaredetailedV001` | 있음: `fetch_today`·`fetch_all` 모두 totalCount까지 순회 | 있음(항목마다 상세 API 1건, 키당 하루 100건 — 받은 지 오래된 순으로 받고 남은 한도가 0이면 멈춘다) | `service_id` | `BokjiroRaw` | `youth-policy` |
| `youthcenter` | 정부 OpenAPI(JSON) — `getPlcy` 목록 | 있음: `fetch_today`·`fetch_all` 모두 totCount까지 순회(약 40쪽) | 없음(목록 응답 자체가 상세 수준) | `policy_id` | `YouthcenterRaw` | `youth-policy` |
| `linkareer` | HTML 크롤 — `/list/contest`의 `__NEXT_DATA__`(Apollo 캐시) | 없음(목록 첫 화면) | 있음(상세페이지 `__NEXT_DATA__`) | `activity_id` | `LinkareerContestRaw` | `contest` |
| `allcon` | AJAX 엔드포인트 POST(`ajax.contest_list.php`) + 상세 HTML | 없음(1페이지만 — 응답의 totalPage가 광고 조인 때문에 검증되지 않음) | 조건부(목록 상태 텍스트로 "마감"이면 상세를 건너뛰고 제외) | `contest_id` | `AllconRaw` | `contest` |
| `campuspick` | HTML 크롤 — `/contest`의 SSR fallback(`#seo-fallback`) | 없음(fallback에 담긴 항목만) | 있음(목록에 기간 정보가 전혀 없어 필수) | `contest_id` | `CampuspickContestRaw` | `contest` |
| `data_go_kr` | HTML 크롤 — 공공데이터포털 예선전 목록의 `.item` 카드 | 없음(카드가 1페이지에 모두 나옴) | 없음(상세 링크가 기관별 사이트로 흩어져 일반 파서 불가) | 없음(해시 폴백, 허용목록 등재) | `DataGoKrRaw` | `contest` |
| `linkareer_activity` | HTML 크롤 — `/list/{activity,club,education}` 3개 목록을 한 collector가 순회(목록 읽기는 공모전과 같은 `src/collectors/linkareer_list.py`) | 있음: `fetch_today`는 목록마다 최대 5쪽(아는 공고만 나오면 멈춘다), `fetch_all`은 끝까지 순회하며 저장하지 않은 것만 받는다 | 있음(상세페이지 `__NEXT_DATA__`) | `activity_id` | `LinkareerActivityRaw` | `activity` |
| `campuspick_activity` | HTML 크롤 — `/activity`의 SSR fallback(`campuspick`과 같은 파싱, 경로만 다름) | 없음 | 있음 | `activity_id` | `CampuspickActivityRaw` | `activity` |
| `allforyoung` | HTML 크롤 — RSC 스트리밍 페이로드(`self.__next_f.push`)의 react-query 상태 | 없음(목록 첫 화면) | 있음(상세페이지의 같은 RSC 패턴) | `post_id` | `AllforyoungRaw` | `activity` |
| `saramin` | 공개 JSON API(달력 화면이 호출하는 엔드포인트 직접 호출) + 공고별 상세 HTML | 응답이 월 단위 — 오늘 시작한 공고와, 최근 30일 안에 시작했으나 저장돼 있지 않은 공고 | 있음(**덧붙이는 상세** — 기업 대표 주소와 홈페이지 지원 주소를 얻는다. 못 받아도 공고는 남는다) | `source_job_id` | `SaraminRaw` | `job` |
| `jobkorea` | HTML 크롤 — 일간 상세 팝업 + 공고별 상세페이지 | 없음(하루치 일간 응답 1건. 월간 달력은 하루 앞 6건만 노출해 쓰지 않는다) | 있음(공고마다 상세페이지 1건 + 직무 코드 테이블 1회) | `source_job_id` | `JobkoreaRaw` | `job` |
| `applyhome` | HTML 크롤 — 청약홈 APT 분양정보 목록의 서버 렌더링 표(`tr[data-pbno]`) | 있음: `pageIndex`. `fetch_today`는 1쪽, `fetch_all`은 마감 공고만 나오는 쪽을 만나면 멈춘다(상한 10쪽) | 없음(필요한 필드는 목록에 다 있다. 원문 주소는 공고번호로 만든다) | `pblanc_no` | `ApplyhomeRaw` | `housing` |
| `lh_apply` | HTML 크롤 — LH 청약플러스 공고 목록의 서버 렌더링 표. 메뉴 번호(`mi`)로 나뉜 임대(1026)·분양(1027) 두 목록을 한 collector가 순회 | 있음: `currPage`. 쪽이 빌 때까지(상한 20쪽) | 있음(공고마다 상세 1건 — 주택형·전용면적·보증금·월임대료가 목록에 전혀 없고 상세의 주택형별 표에만 있다) | `pan_id` | `LhApplyRaw` | `housing` |

**기간 판정 시점의 차이**: 대부분의 소스는 collector 단계에서 `src/collectors/period.py`의
`judge_period()`를 호출해 `period_status`/`period_start`/`period_end`/`period_basis`/
`raw_period_text`를 raw에 넣고, 정규화 함수는 그 값을 복사만 한다. 세 소스가 다르게 동작한다.

- `bokjiro`: 목록·상세 API 어디에도 접수기간 필드가 없어 항상 `always_open`으로 저장하고 만료
  필터 대상에서 제외한다.
- `saramin`/`jobkorea`: collector는 `start_date`/`deadline` 원문만 저장하고, 정규화 시점에
  `src/core/services/collection/schema_mapping.py`의 `_judge_job_period()`가 판정한다. `judge_period()`가 돌려주는
  5개 필드 중 `period_basis`는 다른 소스와 필드 집합을 맞추기 위해 빼고 4개만 쓴다.

**주택청약 두 소스가 기간을 판정하는 기준**: `applyhome`은 청약기간(`2026-10-12 ~ 2026-10-14`),
`lh_apply`는 게시일과 마감일이다. 둘 다 "신청할 수 있는 창"을 그대로 쓴다 — 당첨자발표일이나
입주 예정일은 신청 마감과 무관하므로 판정에 넣지 않는다.

**주택청약 두 소스는 원본 어휘를 번역하지 않는다**: 분양·임대 구분과 유형명(`민영`/`국민`,
`분양주택`, `국민임대`, `행복주택`, `매입임대` …)을 사이트 원문 그대로 raw에 보존하고, 수집 시점
category는 두 소스 모두 `housing`으로 둔다. 수집기가 공통 어휘로 접으면 원본 구분이 사라지고,
어떤 어휘로 접을지는 문서 내용을 읽는 정제 단계의 판단이다. 같은 이유로 `lh_apply`는 유형 코드를
이름으로 바꾸는 표를 들고 있지 않다 — 코드는 상세 URL을 조립할 때만 쓰고, 이름은 목록 표의 원문을
그대로 쓴다.

**첨부파일은 내려받지 않는다**: `lh_apply` 공고에는 공고문 PDF·HWP가 붙어 있지만 링크 주소만
raw에 보존한다. 외부 URL로 파일을 받는 경로는 저장 정책과 접근 제어가 따로 필요해 수집기의 범위가
아니다([`limitations.md`](./limitations.md) 참고).

**먼 종료일은 "종료일 없음"이다**: `judge_period()`는 2099년 이후의 종료일(`2099-12-31` 등)을
날짜로 두지 않고 `always_open`으로 판정한다. 끝이 없는 사업을 그렇게 적어 보내는 소스가 있고, 날짜로
두면 마감일로 읽힌다.

**제목은 저장 경로에서 다듬는다**: `ActivityRepository`가 저장 직전에 제목의 이스케이프된 HTML을
풀고, 연달은 공백을 하나로 접고, 맨 앞의 남은 날 표시(`[D-3]`)를 뗀다
(`src/core/services/collection/titles.py`). 소스마다 고치면 하나는 빠지므로 쓰기 경로 한 곳에 둔다.

**만료 항목 제외**: `period_status == "expired"`로 판정된 항목만 저장에서 제외한다.
`always_open`/`unknown`은 "언제 끝나는지 모른다"는 뜻이지 "끝났다"는 뜻이 아니므로 보존한다
(`src/collectors/period.py` docstring의 보수적 원칙).

**source 네이밍 규칙**: 한 사이트의 **첫 collector**는 `source`를 사이트명 그대로 쓴다(`linkareer`,
`allforyoung`). 같은 사이트에 **다른 카테고리 collector를 덧붙일 때**는 `<site>_<category>`로
구분한다 — 지금 그 경우인 대외활동 collector가 `linkareer_activity`·`campuspick_activity`다.
같은 사이트라도 raw 컬렉션과 dedup 공간을 완전히 분리하기 위함이다(`mongodb-schema.md` 참고).
모듈 파일명은 이 `source`명과 같다(`linkareer_activity.py`) — 파일명 규칙의 단일 진실은
[`directory-structure.md`](./directory-structure.md) "네이밍 규칙" 표다.

## 5. 신규 collector 추가 체크리스트

새 사이트를 추가할 때 순서:

1. `src/collectors/<category>/<site>/` 폴더를 만들고 `<source>.py`(파일명은 §4의 source 네이밍
   규칙으로 정한 `source`명과 같다)에 `<Site>Collector(BaseCollector)`를 작성한다
   (`docs/coding-standards.md` §1 네이밍, 같은 문서 §6-A의 docstring 서식 그대로). 네트워크 호출
   (`_fetch_*_raw`)과 순수 파싱(`_parse_*`)을 **반드시 분리**한다 — `_parse_*`는 원본 HTML/JSON
   문자열만 받아 결과를 돌려주는 순수 함수여야 fixture 기반 회귀 테스트가 가능하다(10단계).
   HTTP는 `src/collectors/http.py`를 통해서만 부른다(§2-2).
   파일이 300줄을 넘거나 책임이 셋 이상으로 늘어나면 `<site>/` 폴더를 패키지로 바꾸고
   `client.py`(네트워크) / `parser.py`(순수 파싱) / `collector.py`(오케스트레이션 + 래퍼)로 나눈다
   (§6의 `job/jobkorea`, `job/saramin`이 그 형태다). 이때 `docs/coding-standards.md` §6-A의 6항목
   docstring은 그 패키지의 `__init__.py`로 옮기고, 쪼갠 각 모듈은 같은 문서 §6-C 서식을 쓴다.
2. 같은 폴더에 `__main__.py`를 만들어 단독 실행 진입점을 붙인다 — 내용은 네 줄이다.

   ```python
   from src.collectors.cli import run_source_cli

   if __name__ == "__main__":
       raise SystemExit(run_source_cli("<source>"))
   ```

3. 필요하면 `src/collectors/period.py`의 `judge_period()`로 기간 판정 필드 5종을 채운다.
   **클래스에 `fetches_detail`을 선언한다.** 항목마다 상세를 받으면 `True`로 두고, 상세 요청은
   `collector_http.get_detail()`로 보내며, `self.details.enrich(...)`로 합친다. 파서는 구조가 다르면 예외를
   던진다(빈 값 반환 금지). 선언을 빠뜨리거나 `tests/unit/test_detail_atomicity.py`의 표에 넣지 않으면 그
   테스트가 실패한다.
4. `src/core/services/collection/schema_mapping.py`에 `_<site>(item)` 매핑 함수를 추가하고 `SOURCE_NORMALIZERS`에
   등록한다.
5. `src/core/types/persistence/raw/<source>.py`에 raw 필드를 명시한 dataclass를 추가하고
   `RAW_DTO_MAP`(`src/core/types/persistence/raw/__init__.py`)에 등록한다(`mongodb-schema.md`
   "소스별 raw DTO" 참고).
6. `src/collectors/registry.py`의 `_NATIVE_ID_FIELDS`에 원본 고유 ID 필드명을 등록한다. dedup 키
   규칙은 "원본에 안정적인 고유 ID가 있으면 그 필드를, 없으면 title+detail_url 내용 해시를 쓴다"이고,
   내용 해시를 쓰는 소스는 `None`으로 두는 것에 더해 **같은 파일의 `CONTENT_HASH_DEDUP_SOURCES`에
   이유와 함께 소스명을 적는 것까지가 규칙**이다 — 필드가 비어 있다는 사실만으로는 "원본에 ID가
   없다"와 "등록을 빠뜨렸다"를 구분할 수 없기 때문이다. 적지 않으면
   `tests/unit/test_raw_dto_registry.py`가 실패해 바로 알려준다. `SOURCE_REGISTRY`가
   native_id 필드·정규화 함수(4)·DTO(5)를 `SourceSpec` 하나로 묶어 자동 조립하므로 4~6단계만 각각
   등록하면 된다. DTO 등록(5)을 빠뜨리면 `src/collectors/registry.py` import 시점에 어떤 소스가
   빠졌는지 알려주는 `ValueError`가 난다.
7. `src/collectors/factory.py`의 `_builders()`에 한 줄 추가한다(API 키가 필요하면 bokjiro/youthcenter
   예시처럼 키가 없을 때 `None`을 반환하는 빌더 함수를 쓴다). 이 한 곳만 등록하면 cron과 수동 트리거
   API 양쪽에서 새 소스를 즉시 쓸 수 있다. 6단계를 하고 여기를 빠뜨리면(또는 그 반대면)
   `build_collectors()`가 즉시 `ValueError`로 알려준다.
8. **코드젠 4종을 전부 다시 돌린다.** 소스를 하나 추가하면 레지스트리·raw DTO·API 스펙이 모두
   달라지므로 네 생성물이 연쇄로 바뀐다:

   ```bash
   python scripts/gen_source_enum.py       # src/shared/generated/raw_source_enum.py
   python scripts/gen_raw_item_schemas.py  # src/shared/generated/raw_item_schemas.py
   python scripts/gen_openapi_spec.py      # openapi.json
   python scripts/gen_api_docs.py          # docs/api-reference.md
   ```

   - `gen_source_enum.py`는 `SOURCE_REGISTRY` 키에서 `RawSource` Enum을 만든다(6·7단계로 키가
     늘었다). 빠뜨리면 `tests/unit/test_generated_source_enum.py`가 실패한다.
   - `gen_raw_item_schemas.py`는 소스별 raw dataclass(5단계)에서 `RawItemResponse` 판별 유니온의
     멤버 모델 `<Site>RawItem`을 만든다. 빠뜨리면
     `tests/unit/test_generated_raw_item_schemas.py`가 실패한다.
   - 위 둘의 결과가 `GET /raw/{source}` 계열의 경로 파라미터 Enum과 응답 유니온에 그대로
     들어가므로 **소스 추가는 `openapi.json`까지 바꾼다** — `RawSource`에 값 하나, 스키마에
     `<Site>RawItem` 하나가 늘어난다. 그래서 `gen_openapi_spec.py`와, 그 산출물에서 다시
     생성되는 `gen_api_docs.py`까지 돌려야 한다. 빠뜨리면
     `tests/unit/test_openapi_spec.py`(스펙)와 `tests/unit/test_api_reference_docs.py`(문서)의
     드리프트 검사가 실패한다.

   FE SDK는 `openapi.json`에서 코드젠되므로 `cd sdk && npm run codegen`으로 확인한다
   ([`sdk.md`](./sdk.md)). 새 엔드포인트를 만든 것이 아니라 기존 엔드포인트의 스키마만 넓어진
   것이므로 `sdk/scripts/gen-sdk.mjs`의 오퍼레이션 매핑은 손대지 않는다.
9. 새 환경변수가 필요하면 `Settings` 필드와 `.env.example` 키를 함께 추가한다
   ([`secrets-and-config.md`](./secrets-and-config.md)). 실행 정책값이면 이 문서 §2-1 표도 갱신한다.
10. `tests/unit/`에 정규화 함수(또는 기간 판정 등 순수 로직) 최소 테스트를 추가한다. `_parse_*`
    함수에 대해서는 실제 사이트에서 한 번 받아 저장한 fixture(HTML/JSON)로 회귀 테스트도 추가한다
    ([`testing.md`](./testing.md) "collector 파싱 회귀 테스트" 참고).
11. §4의 소스별 수집 흐름 표에 새 행을 추가한다.

이 순서를 지키면 API 서버 코드(`src/api/`)는 전혀 건드리지 않고도 새 소스가 `/activities`에서
바로 조회 가능해진다 — `common_activities`가 이미 소스 불문 공통 스키마이기 때문이다.

## 5-1. 주택청약 — 사이트 직접 수집(구현됨)과 공식 API(사람의 조치 대기)

주택청약 정보에는 두 경로가 있다. **사이트 직접 수집은 구현돼 운영 중이고**(§4의 `applyhome`·
`lh_apply` 행), 공식 공개 API는 활용신청이라는 사람의 조치를 기다린다. 신청이 끝나면 같은
데이터를 API로 바꿔 받는다 — 계약이 문서로 고정된 쪽이 장기적으로 안전하다.

### 경로 1 — 공식 공개 API (사람의 조치 대기)

쓰고 있는 공공데이터 인증키로 부르면 `401 {"code":-4,"msg":"등록되지 않은 인증키 입니다."}`가
온다. **키가 잘못된 것이 아니다** — 같은 키로 이미 쓰는 복지 API는 정상 응답한다(둘을 대조해
확인했다). 포털은 API마다 따로 **활용신청**을 받고, 이 API는 아직 신청되지 않았다. 신청이 끝나면
저장소에 새로 넣을 비밀값은 없다(같은 키를 쓴다).

### 경로 2 — 사이트 직접 수집 (구현됨)

자동수집 허용 여부를 실제로 확인했다. **사이트마다 답이 다르고, 한 곳은 명시적으로 거부한다.**

| 사이트 | 자동수집 허용 여부 | 판단 |
|---|---|---|
| LH 청약플러스 | `User-agent: *`에 로그인·파일 경로만 금지. 공고 목록·상세는 금지 목록에 없다 | **수집 중**(`lh_apply`) |
| 청약홈 | robots.txt가 없고, 푸터 정책은 개인정보처리방침과 이메일 추출방지뿐이다 — 자동수집을 금지하는 문구가 없다 | **수집 중**(`applyhome`) |
| GH 청약 | `User-agent: * / Allow: /*` | 허용되지만 페이지 구조를 더 봐야 한다 |
| SH | robots.txt가 AI 크롤러 여러 종과 **일반 HTTP 클라이언트 식별자까지** 지목해 전체 경로를 금지한다 | **쓰지 않는다** |

마지막 줄이 중요하다. SH는 특정 봇 이름을 나열해 막았으므로, 다른 식별자를 써서 우회하면
robots.txt가 막은 것을 **기술적으로만 비켜가는** 셈이 된다. 금지의 뜻이 분명한 곳은 수집 대상에서
뺀다 — 필요하면 기관에 직접 허가를 받거나 공식 데이터 경로를 쓴다.

**두 곳을 같이 쓰는 이유**: 청약홈이 민영 분양까지 덮어 범위가 가장 넓고, LH가 공공임대 10여 종과
공공분양을 덮는다. 한쪽만으로는 절반이 빈다. 같은 공고가 양쪽에 나올 수 있으므로 교차 출처 중복
판정의 대상이다([`data-refinement.md`](./data-refinement.md)).

### 수집하면서 확인된, 두 사이트의 다루기 까다로운 지점

| | 청약홈(`applyhome`) | LH 청약플러스(`lh_apply`) |
|---|---|---|
| 원본 고유 ID | 목록 행의 `data-pbno`(공고번호) | 제목 링크의 `data-id1`(공고 ID) |
| 상세 | **받지 않는다** — 주택명 링크가 `href="#b"`이고 이동을 외부 스크립트가 처리해 GET으로 열 주소가 HTML에 없다. 그래서 `detail_url`은 항상 비어 있다 | 공고 ID와 유형 코드 3종(`ccrCnntSysDsCd`/`uppAisTpCd`/`aisTpCd`)을 쿼리로 넘기면 GET으로 열린다 |
| 목록 범위 | 마감된 과거 공고까지 모집공고일 역순으로 모두 담는 게시판이라 기간 판정으로 걸러야 한다 | 화면 기본 조건이 "공고중 + 최근 2개월"이라 열려 있는 공고만 온다 — 그래서 조건 파라미터를 넘기지 않고 `fetch_all`과 `fetch_today`가 같다 |
| 상세 구조 | 해당 없음 | 공고 유형마다 다른 표 묶음을 **한 페이지에 모두** 렌더링하고 화면에는 하나만 보인다(빈 표는 "조회된 데이터가 없습니다" 한 줄). 그래서 표를 순서로 집으면 유형이 바뀔 때 엉뚱한 표를 읽는다 — 주택형별 표를 헤더 이름으로 찾고 열도 헤더 이름으로 집는다. 주택형별 표가 아예 없는 유형(매입임대·전세임대 등)은 빈 목록이 된다 |
| 중첩 데이터 | 없음 | 보증금·월임대료·전용면적은 공고가 아니라 **주택형 단위**로 정해지고 상세의 주택형별 표에만 있다 — 공고 단위 필드로 눌러 담으면 어느 주택형의 값인지가 사라지므로 raw에 중첩 목록(`house_types`)으로 담는다 |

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

**캐시는 전역 변수로 두지 않는다.** 전역 가변 상태는 테스트끼리 캐시를 물려받아 실행 순서에
따라 결과가 달라지고, 캐시를 비울 소유자도 불분명하다. 잡코리아 직무 코드 테이블은
`ClassificationTable` 인스턴스가 캐시를 갖고,
`JobkoreaCollector`가 그 인스턴스의 수명을 소유한다(같은 collector로 여러 번 수집해도 원격 조회는
한 번, 로딩에 실패하면 빈 표로 진행하고 다음 호출에서 다시 시도).

**순수 파싱 모듈은 네트워크 상수를 복사하지 않는다.** `jobkorea/parser.py`의 `parse_day()`는
상대 링크를 절대 URL로 만들 기준을 인자(`base_url`)로 받는다 — 엔드포인트 URL의 단일 출처는
`client.py`이기 때문이다.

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
  → 실패: status="failed" + error(마지막 예외 메시지) — 응답이 이미 나간 뒤라 HTTP로 알릴 수 없으므로
    실패를 작업 문서에 기록해 전달한다(docs/error-handling-and-logging.md §2-2-1)

GET /crawl-jobs/{job_id}
  → status(pending|running|completed|failed)와 result/error 조회. MongoDB에 저장되므로 API 서버가
    재시작돼도 과거 작업 이력이 남아있다.
```

작업 생성 단계(`CrawlJobService.create_job()`)에서 나갈 수 있는 에러는 둘이다 —
등록되지 않은 소스면 `UnknownSourceError`(422), 같은 대상(`source` 또는 `"all"`)의 작업이 이미
`pending`/`running`이면 `CrawlJobAlreadyRunningError`(409)다. 후자는 같은 수집을 중복으로 돌려
상대 사이트에 두 배 요청을 보내는 것을 막는다. 백그라운드 실행 단계에서 소스가 비활성이면
`SourceDisabledError`(409)가 나고 작업은 `failed`로 기록된다. 각 예외의 상태코드·에러코드는
[`exceptions.md`](./exceptions.md)가 소유한다.

**인증은 아직 붙이지 않았다** — 이유와 해소 조건은 [`limitations.md`](./limitations.md)가 소유한다.
`CrawlJobService`는 repository 하나가 아니라 `CrawlRunnerPort`
(`src/core/ports/crawl_runner.py`)를 주입받는다 — 실행할 소스가 요청 시점에야 정해지고 소스별
저장소를 그때그때 만들어야 하기 때문이다. MongoDB 핸들을 아는 것은 구현체
`src/infra/crawl_runner.py`뿐이다(`docs/layer-responsibilities.md` 참고). 테스트는
`tests/api/test_crawl_jobs.py`(`src.infra.crawl_runner`의 `run_source`/`run_all`을
monkeypatch해 실제 네트워크 호출 없이 검증)와 `tests/unit/test_crawl_runner.py`,
`tests/unit/test_crawl_job_repository.py`를 본다.

## 크롤링 후 검색 색인 갱신

공고 저장 시 변경 작업을 원장과 함께 커밋하고 별도 RAG 워커가 처리할 수 있다.
크롤링 프로세스에서는 임베딩 API를 호출하지 않는다. 활성화 조건·재시도·원장 읽기 권한은
[AI 검색 문서](./ai-search.md)의 크롤링 연동 증분 색인이 소유한다.

## 상세 본문과 조건 보존

잡코리아는 대상 공고의 `JOBS`, `POSITION_JOB`, `POSITION_JOB_POSITIONS` RSC 쿼리를
복원해 기간·근무지·경력·고용형태를 읽는다. 기존 HTML 표에 구체적인 경력 연수가 있으면 그 값을 우선한다. 포지션별 제목과 조건은
`positions`로 분리하고 `position_count`와 실제 수집 개수를 함께 표시한다. 일부 포지션의 경력
연수를 전체 지원자 조건으로 쓰지 않는다. 제목이나 주요 조건 전체가 없으면 상세 실패로 기록한다.
링커리어 대외활동도 공모전과 같은 본문 파서를 사용해 `detail_text`를 저장한다.
온통청년은 신청기간 구분을 우선해 기간을 판정한다(특정기간은 신청기간, 마감은 종료, 상시는
사업기간). 구분이 없을 때만 사업기간으로 판정하고, 두 사업기간 필드가 모두 비어 있으면 기타
사업기간의 완전한 날짜 범위를 읽는다. 모호한 문구는 미상으로 남긴다.

활동 장소·주소로 표시한 캠퍼스, 교육기관, 도로명과 건물 번호를 대면 근거로 쓴다. 포스터가 대면 또는 혼합 방식이면 구체적인 활동 지역이 없는 공고에 시도도 보충한다.
활동 조건은 `activity_fields.py`가 수집 때마다 본문과 공개 조건에서 판정한다.
본문에서 참여 방식을 찾지 못하면 포스터 인식에서 흔한 글자 간격과 표의 줄바꿈을 보정한다. 방식·장소 항목은 바로 다음 줄까지만 연결하고, 온라인 라이브 등 명확한 행사 표제도 읽는다. 단독 온라인 표기는 제외한다. 이 판정은 저장된 본문에도 적용하며 이미지를 다시 요청하지 않는다.
진행 문장과 정기 모임 표현, 근무지·활동지역의 방식 표기도 읽는다. 방식 단서가 없으면 활동·교육 등 용도가 명시된 장소의 강의실·층수 같은 물리적 단서로 오프라인을 판정한다. 지역명만으로는 방식을 정하지 않는다.
기관 주소, 신청 방법, 면접 장소는 제외한다. 명시된 장소가 전국 모집보다 우선한다.
저장 형태는 [수집 원문 표시 모델](./mongodb-schema.md#수집-원문-표시-모델)을 따른다.

기존 공통 문서에는 아래 명령으로 활동 조건만 보충한다. 외부 호출 없이 현재 저장된 원문을
읽고 빈 키만 채운다. 원문이 동시에 변경되면 쓰기를 건너뛰고 충돌을 보고한다.
`all`은 이 모드에서만 허용하며 전체를 처리하려면 문서 수 이상으로 한도를 잡는다.

```bash
python scripts/backfill_collected_content.py --source all --activity-only --limit 50000 --dry-run
python scripts/backfill_collected_content.py --source all --activity-only --limit 50000 --apply
```

`collected_content.py`의 소스별 허용 목록이 원문 설명과 표시용 조건을 공통 문서에 옮긴다.
모든 등록 소스에 명시적 매핑을 요구하는 테스트가 있고, 담당자 연락처 같은 임의 raw 필드는
그대로 공개하지 않는다. 표준 지역·기관·자격조건은 이 경로가 아니라 아래 "구조화 공통 필드"가 채운다.
필드 계약은 [MongoDB 스키마](./mongodb-schema.md)를 따른다.

### 구조화 공통 필드

기관·지역·혜택·분류·지원 정보·자격조건은 AI 정제를 기다리지 않고 수집 시점에 채운다. 원본의
구조화된 값에서 규칙으로 확정되는 것만 옮기고, 해석이 필요한 값은 비워 둔다.

| 역할 | 파일 |
|---|---|
| 소스별로 원본의 어느 필드를 읽는가 | `src/core/services/collection/canonical_mapping.py` |
| 그 결과를 공통 문서의 필드로 바꾼다 | `src/core/services/collection/structured_fields.py` |
| 어느 소스가 어느 필드를 채우는가 | `src/core/services/collection/canonical_coverage.py` |
| 실제로 얼마나 채워져야 하는가 | `src/core/services/collection/field_contract.py` |

정제가 만든 값은 재수집이 바꾸지 않는다(`ActivityRepository`). 나이와 거주지역은 온통청년만 코드로
주므로 자동 판정 규칙도 그 소스만 만든다. 추가 조건에 예외(군 복무, 관내 대학 재학 등)가 적혀
있으면 자동으로 부적격을 판정하지 않고 확인할 조건으로 담는다.

### 수집 품질 기준

수집이 성공해도 원천 구조가 바뀌면 특정 필드가 비게 된다. 회차마다 다음을 확인하고, 문제가 있으면
`collect_sources`의 `verify_quality`가 실패로 끝나며 알림과 자동 수정 이벤트(`COLLECTION_QUALITY`)를
보낸다. 이때도 원본과 공통 문서는 저장한다.

- 소스별 필드의 최소 채움 비율(`field_contract.py`, 20건 이상 수집한 회차만)
- 온통청년 응답의 선언하지 않은 필드와 코드표에 없는 코드

### 기존 공고 보충

구조화 공통 필드는 아래 명령으로 채운다. 기본은 미리보기이고, 빈 값만 채우며, 다시 실행해도 된다.

```bash
python scripts/backfill_structured_fields.py
python scripts/backfill_structured_fields.py --source bokjiro --limit 20 --apply
python scripts/backfill_structured_fields.py --apply
```

본문과 미상 기간은 아래 명령으로 채운다.

```bash
python scripts/backfill_collected_content.py --source jobkorea --dry-run --limit 20
python scripts/backfill_collected_content.py --source jobkorea --apply --limit 100
python scripts/backfill_collected_content.py --source linkareer_activity --apply --limit 100
python scripts/backfill_collected_content.py --source youthcenter --apply --limit 100
```

기본은 쓰지 않는 미리보기다. 잡코리아·링커리어 대외활동의 누락 상세는 원천에서 재조회하고,
다른 소스는 저장된 raw를 사용한다. 원본의 빈 필드만 보충하고 이력·해시를 갱신하며 수집 시각과
이미 있는 값은 보존한다. 온통청년은 명확한 날짜 범위가 있는 미상 기간만 보충한다.
공통 문서는 빈 `collected_content`와 미상 기간만 보충한다. AI 필드는 보존하고, 검색 이벤트가
켜져 있으면 공통 문서 변경과 같은 트랜잭션에서 이벤트를 발행한다.
마감 공고도 포함하며, `--after`에 직전 요약의 ID를 넣어 다음 묶음을 진행한다. 실패 항목은
ID별로 보고하고 종료 코드 1을 반환하므로 재실행한다. 수집기와 같은 제한 속도를 존중한다.

## 원문 접근 상태와 공개 목록

링커리어·캠퍼스픽 각 공모전과 대외활동, 올콘, 요즘것들, 잡코리아, 사람인은 정기 수집이 성공하면 마감일이 지나지 않았거나
마감일이 없는 공고를 오래된 확인 순으로 점검한다. 소스별 한 회차에 재확인 15건,
일반 20건, 복구 확인 10건까지 조회한다. 100초가 지나거나 판정 불가가 3번 이어지면
추가 요청을 멈춘다. 점검 오류는 이미 수집한 공고의 저장 결과를 바꾸지 않는다.

404·410, 링커리어 홈페이지로의 301·302 이동, 올콘의 게시물 없음 오류 화면을 구분한다.
같은 신호가 10분 이상 3일 이내 간격으로 연속 두 번 확인되면 기본 목록·검색·상세에서 제외한다.
로그인 이동, 접근 제한, 서버 오류, 타임아웃과 알 수 없는 HTML은 노출을 바꾸지 않는다.
잡코리아는 상세 데이터의 공고 ID를, 사람인·캠퍼스픽·요즘것들은 대표 주소와 공고 ID를
확인해 일치하면 자동 숨김을 해제한다. 사람인의 점검 안내 이동은 판정을 보류한다.
링커리어·올콘은 정상 상세 확인이나 상세 주소를 포함한 재수집으로 자동 숨김을 해제한다.
원래 마감일과 관리자의 공개 상태는 보존한다. [저장 필드](mongodb-schema.md)를 참고한다.
