# Collector 연동 표준 — BaseCollector 재사용 + 신규 collector 추가 절차

> **이 문서의 역할/범위**: 기존 `BaseCollector` 패턴(`docs/coding-standards.md` §3에서 처음 정의됨)이
> `src/` 구조로 옮긴 뒤 어떻게 유지되는지, 그리고 이 collector의 결과물이 MongoDB
> (`mongodb-schema.md`)와 어떻게 연결되는지, 신규 collector를 추가할 때 체크리스트를 정의한다.
>
> **최종 갱신**: 2026-09-18

## 1. BaseCollector 패턴

모든 collector는 `src/collectors/base.py`의 `BaseCollector(ABC)`를 상속한다. 서브클래스는
`source`, `fetch_today()`, `fetch_all()`만 구현하면 재시도·로컬 저장 정책은 베이스 클래스가
공통으로 처리한다(`src/collectors/base.py` docstring 참고).

```python
class BokjiroCollector(BaseCollector):
    source = "bokjiro"

    def fetch_today(self) -> list[dict]: ...
    def fetch_all(self) -> list[dict]: ...


if __name__ == "__main__":
    BokjiroCollector(service_key=get_settings().data_go_kr_service_key_decoding).run(mode="today")
```

`run()`은 fetch → transform까지만 하고 items를 반환한다 — collector 계층은 **MongoDB를 모른다.**
MongoDB 적재는 collector 바깥(`scripts/run_collectors.py`)에서 일어난다. `res/results_YYYY-MM-DD.json`
로컬 저장은 `COLLECTOR_SAVE_LOCAL_JSON=1`을 켰을 때만 추가로 남는 디버깅용 옵션이다(기본 꺼짐 —
MongoDB에 이미 저장되는 것과 별도로 컨테이너 쓰기 레이어에 원본을 무한정 중복 적재하지 않기 위함,
`src/collectors/base.py` docstring 참고). 로컬에서 collector를 단독 스크립트로
실행해 원본 응답을 눈으로 직접 확인하고 싶을 때(`python src/collectors/.../bokjiro.py`)만 켠다.

## 2. collector 결과 → MongoDB 적재 흐름

```text
BaseCollector.run()
  → (COLLECTOR_SAVE_LOCAL_JSON=1일 때만) res/results_YYYY-MM-DD.json 로컬 저장
  → src/core/services/crawl_runner.py의 store_collector_result(db, source, items)가
      → src/infra/repositories/raw_repository.py: RawRepository(db, source).upsert_many(items)로
        raw_<source> 컬렉션에 upsert
      → src/core/services/normalize.py: source별 정규화 함수로 변환
      → src/infra/repositories/activity_repository.py: ActivityRepository(db).upsert_many(normalized)로
        common_activities 컬렉션에 upsert
```

`src/core/services/crawl_runner.py`가 "collector를 만들고(`build_collectors()`) 실행하고 저장하는"
로직 전체를 갖고 있고, 이걸 두 진입점이 공유한다:

- **cron(정기 실행)**: `scripts/run_collectors.py`가 `run_all(db)`를 호출하는 얇은 CLI 래퍼(배포
  서버 OS cron으로 스케줄링 확정 — `cron/README.md` 참고).
- **수동 트리거(즉시 실행)**: `/crawl-jobs` API(`src/api/routers/crawl_jobs.py`)가
  `run_source(db, source)`(단일 소스) 또는 `run_all(db)`(전체)를 `BackgroundTasks`에서 호출한다
  (아래 §6 참고). 두 진입점이 같은 함수를 타므로 "cron으로 돌렸을 때와 수동으로 돌렸을 때 저장
  동작이 다르다"는 종류의 드리프트가 구조적으로 생기지 않는다.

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

SOURCE_NORMALIZERS: dict[str, Callable[[dict], dict]] = {
    "linkareer": _linkareer,
    # ...
}
```

## 3. 신규 collector 추가 체크리스트

새 사이트(예: 대외활동 소스)를 추가할 때 순서:

1. `src/collectors/<category>/<site>/` 폴더 생성, `<site>.py`에 `<Site>Collector(BaseCollector)`
   작성(`docs/coding-standards.md` §1·§6 네이밍/docstring 규칙 그대로 적용). `fetch`(네트워크 호출)와
   `_parse_*`(순수 파싱 함수)를 분리해서 짠다 — `_parse_*`는 원본 HTML/JSON 문자열을 인자로 받고
   결과 리스트를 반환하는 순수 함수여야 fixture 기반 회귀 테스트가 가능하다(§5 참고).
2. 필요하면 `src/collectors/period.py`의 `judge_period()`로 기간 판정 필드 5종을 채운다.
3. `src/core/services/normalize.py`에 `_<site>(item)` 매핑 함수를 추가하고 `SOURCE_NORMALIZERS`에 등록한다.
4. `src/core/types/persistence/raw/<source>.py`에 raw 필드를 명시한 dataclass를 추가하고 `RAW_DTO_MAP`
   (`src/core/types/persistence/raw/__init__.py`)에 등록한다(`mongodb-schema.md` "소스별 raw DTO" 참고).
5. `src/collectors/registry.py`의 `_NATIVE_ID_FIELDS`에 원본 고유 ID 필드명을 **반드시** 등록한다.
   이 필드가 없으면 title+detail_url 해시로 자동 폴백하는데, 예외도 테스트 실패도 없이 조용히
   일어나므로 "등록을 깜빡함"과 "그 사이트에 진짜 고유 ID가 없어서 의도적으로 해시를 씀"을 코드만
   보고는 구분할 수 없다. 그 사이트에 정말 안정적인 고유 ID가 없는 경우에만 `None`으로 두고
   **같은 파일의 `NATIVE_ID_FALLBACK_ALLOWLIST`에 이유와 함께 소스명을 추가**하라 — 추가하지
   않으면 `tests/unit/test_raw_dto_registry.py`가 실패해 등록 누락을 바로 알려준다
   (`mongodb-schema.md` "source_native_id를 만들 수 없는 소스" 참고). `SOURCE_REGISTRY`
   (`src/collectors/registry.py`)가 native_id 필드·정규화 함수(3)·DTO(4)를 `SourceSpec` 하나로
   묶어 자동 조립하므로, 위 3~5단계만 각각 등록하면 된다. DTO 등록(4) 자체를 빠뜨리면
   `src/collectors/registry.py` import 시점에 바로 어떤 소스가 빠졌는지 알려주는 `ValueError`가 난다.
6. `python scripts/gen_source_enum.py`를 실행해 `RawSource` Enum(`src/shared/generated/
   raw_source_enum.py`)을 재생성한다 — 잊으면 `tests/unit/test_generated_source_enum.py`가 실패한다.
7. `src/core/services/crawl_runner.py`의 `build_collectors()`에 인스턴스 생성 코드를 추가한다(API 키가
   필요하면 bokjiro/youthcenter 예시처럼 존재 여부를 확인 후 조건부로 추가). 이 한 곳만 등록하면
   cron(`scripts/run_collectors.py`)과 수동 트리거 API(`/crawl-jobs`) 양쪽에서 새 소스를 즉시 쓸 수
   있다.
8. 새 환경변수가 필요하면 `Settings` 필드와 `.env.example` 키를 함께 추가한다
   ([`secrets-and-config.md`](./secrets-and-config.md)).
9. `tests/unit/`에 정규화 함수(또는 기간 판정 등 순수 로직) 최소 테스트를 추가한다. `_parse_*`
   함수에 대해서는 실제 사이트에서 한 번 받아 저장한 fixture(HTML/JSON)로 회귀 테스트도 추가한다
   (`testing.md` "collector fixture 회귀 테스트" 참고).

이 순서를 지키면 API 서버 코드(`src/api/`)는 전혀 건드리지 않고도 새 소스가 `/activities`에서
바로 조회 가능해진다 — `common_activities`가 이미 소스 불문 공통 스키마이기 때문이다.

## 4. 대외활동(공모전 제외) 수집 모듈

공모전 제외 대외활동 수집은 새 category `"activity"`와 `src/collectors/activity/<site>/` 폴더로
구현됐다.

| collector | source | 방식 | 비고 |
|---|---|---|---|
| `LinkareerActivityCollector` | `linkareer_activity` | SSR(`__NEXT_DATA__`) | 링커리어의 대외활동(activityTypeID=1)/교육(=6)/동아리(=2) 3개 목록을 한 collector가 순회, `sub_category`로 구분 |
| `CampuspickActivityCollector` | `campuspick_activity` | 정적 SSR fallback(`#seo-fallback`) | 기존 `contest/campuspick.py`와 완전히 같은 파싱 패턴(경로만 `/contest`→`/activity`) |
| `AllforyoungCollector` | `allforyoung` | RSC 스트리밍 페이로드(`self.__next_f.push`) | jobkorea.py의 RSC 파싱 패턴 재사용 |

**확장 후보(아직 미구현)**: 씽유(공모전 사이트라 "공모전 제외" 원칙과 겹쳐 이번 범위에서 제외),
드림스폰·더드림(장학금 — 별도 도메인으로 취급해 이번 범위에서 제외). 필요해지면 위 표와 같은
패턴으로 `src/collectors/activity/<site>/`에 추가한다.

## 5. job(채용) 소스를 common_activities에 통합하는 방법

`saramin`/`jobkorea`는 다른 소스와 달리 collector 단계에서 `judge_period()`를 호출하지 않고
`start_date`/`deadline` 원본 문자열만 raw에 저장한다(달력 API 응답 구조상 그렇게 구현돼 있음).
그래서 `src/core/services/normalize.py`의 `_saramin`/`_jobkorea`가 그 두 필드를 받아 정규화 시점에
`_judge_job_period()`(내부에서 `judge_period(start=..., end=..., today=today_kst())` 호출)로
기간 필드를 채운다. `judge_period()`가 반환하는 5개 필드 중 `period_basis`는 다른 소스와 필드
집합을 맞추기 위해 제외하고 4개(`period_status`/`period_start`/`period_end`/`raw_period_text`)만
쓴다 — 다른 소스의 정규화 함수는 collector가 이미 판정해 raw에 넣어둔 같은 4개 값을 그대로
복사하기만 하는 것과 다르다. 새 collector를 §3 체크리스트대로 만들었는데 collector 단계에서
기간 판정을 하지 않는 구조라면, 이 두 함수를 참고해 정규화 함수 안에서 `judge_period()`를
호출하되 `period_basis`는 제외하는 방식을 쓴다.

**source 네이밍 규칙**: 같은 사이트에 이미 공모전 collector가 있는 경우(링커리어·캠퍼스픽), 대외활동
collector의 `source`는 `<site>_activity`로 구분한다(`linkareer`≠`linkareer_activity`) — 같은
사이트라도 raw 컬렉션과 dedup 공간을 완전히 분리하기 위함(`mongodb-schema.md` 참고). 새 사이트만
있는 경우(요즘것들)는 그냥 사이트명을 source로 쓴다.

**신규 collector 추가 시 참고**: 위 3개 collector 모두 §3의 체크리스트를 그대로 따랐고,
`common_activities`(category="activity")에도 정규화 매핑됐다(`src/core/services/normalize.py`).
`tests/unit/test_activity_collectors.py`, `tests/unit/test_normalize.py`에 최소 테스트가 있다
(`docs/testing.md` 참고).

**저장소 루트의 `main.py`는 레거시 진입점이다** — 실제 실행 경로는 `scripts/run_collectors.py`
(→ `src/core/services/crawl_runner.py`)이고, `main.py`는 과거 출력 포맷(`res/results_YYYY-MM-DD.json`의
`{"jobs": {...}}` 구조)이 필요한 경우에만 쓴다. `raw_saramin`/`raw_jobkorea` MongoDB 컬렉션은
`scripts/run_collectors.py`가 적재한다.

## 6. 수동 크롤링 트리거 API (`/crawl-jobs`)

cron(매일 KST 12시/18시 자동 실행, `cron/README.md`)과 별개로, 특정 소스 하나 또는 전체 소스를 사람이 즉시
실행시키고 싶을 때 쓰는 API다.

```text
POST /crawl-jobs {"source": "linkareer"}   # 또는 {} / {"source": "all"} → 전체 소스
  → CrawlJobService.create_job() — crawl_jobs 컬렉션에 status="pending"으로 즉시 저장, id 반환
  → 라우터가 background_tasks.add_task(service.execute_job, job_id) 예약
  → 202 Accepted로 즉시 응답(크롤링 완료를 기다리지 않음)

(백그라운드에서, 응답 전송 이후)
CrawlJobService.execute_job(job_id)
  → status="running"으로 갱신
  → src/core/services/crawl_runner.py: run_source(db, source) 또는 run_all(db) 호출
      (cron이 타는 것과 완전히 동일한 저장 로직 — §2 참고)
  → 성공: status="completed" + result(수집 건수 등)
  → 실패: status="failed" + error(마지막 예외 메시지) — 예외를 다시 던지지 않고 여기서 흡수한다
    (백그라운드 태스크의 예외는 어차피 HTTP 클라이언트에 전달되지 않으므로, "예외를 삼키지 않는다"는
    §coding-standards.md 원칙의 의도적 예외 — docs/error-handling-and-logging.md 참고)

GET /crawl-jobs/{job_id}
  → status(pending|running|completed|failed)와 result/error 조회. MongoDB에 저장되므로 API 서버가
    재시작돼도 과거 작업 이력이 남아있다.
```

**인증은 이번 라운드에 붙이지 않는다**(요구사항 명시, 추후 별도 라운드에서 처리) — 데모/내부용
엔드포인트다. `CrawlJobService`는 다른 서비스와 달리 `Database` 핸들을 직접 들고 있다는 점에서
예외적이다 — `crawl_runner`가 실행 시점에야 알 수 있는 소스별로 RawRepository/ActivityRepository를
동적으로 만들기 때문에, 이 서비스는 그 함수들에 db 핸들을 전달만 하는 얇은 오케스트레이션 역할만
한다(직접 pymongo 쿼리를 작성하지 않으므로 레이어 분리 원칙 자체는 유지 —
`docs/layer-responsibilities.md` "새 도메인을 추가할 때" 절 참고). 테스트는
`tests/api/test_crawl_jobs.py`(`src.api.services.crawl_job_service`의 `run_source`/`run_all`을
monkeypatch해 실제 네트워크 호출 없이 검증)와 `tests/unit/test_crawl_runner.py`,
`tests/unit/test_crawl_job_repository.py`를 본다.
