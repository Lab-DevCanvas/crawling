# MongoDB 스키마 표준 — raw 컬렉션 vs 통합 common 컬렉션

> 버전: 2.34 · 최종 갱신: 2026-12-29
> 역할/범위: MongoDB에 데이터를 어떤 컬렉션 구조로 나눠 저장하는지, 중복을 어떤 키로 막는지,
> 그 위에 어떤 인덱스·검색 경로를 두는지를 정의한다. 이 스키마를 실제로 채우는 코드(정규화 매핑)는
> [`collector-integration.md`](./collector-integration.md), 이 데이터를 읽는 API는
> [`layer-responsibilities.md`](./layer-responsibilities.md)를 본다.

추천 일별 집계는 variants 아래 A와 B별 건수도 같은 증가 연산으로 갱신한다. 그룹이 없는 요청은 별도 그룹으로 추정하지 않는다.

vector_coverage 컬렉션의 latest 문서에는 출처별 벡터 보유·대기·재시도 소진·기타 미색인 건수, 점검 시각, 당일 예약 건수와 한도를 보관한다. 개별 공고나 계정 식별자는 포함하지 않는다.

## 두 계층으로 나누는 이유

1. **`raw_<source>` 컬렉션** — 사이트별로 하나씩. 각 collector가 반환한 원본 아이템을 필드 손실
   없이 그대로 저장한다. 상세까지 받은 항목만 쓰며, 받지 못한 항목은 그 회차에 쓰지 않으므로 문서는 언제나
   한 회차의 온전한 내용이다(새 내용에 없는 필드는 지운다). 사이트마다 필드가 제각각이라도(예: bokjiro의 `selection_criteria` vs
   linkareer의 `benefits`) 그대로 둔다.
2. **`common_activities` 컬렉션** — 전체 소스를 통합 조회/처리하기 위한 정규화된 뷰. 공통 필드
   (이름/시간/내용/출처)만 담는다.

**두 컬렉션은 절대 하나로 합치지 않는다** — raw는 "원본 보존", common은
"조회/필터링 최적화"라는 서로 다른 목적을 갖기 때문이다.

## 중복 방지 키(dedup key)

| 컬렉션 | 유니크 인덱스 | 이유 |
|---|---|---|
| `common_activities` | `(source, source_native_id)` 복합 유니크 | 여러 소스가 같은 필드명을 쓸 수 있으므로 source로 먼저 구분해야 함 |
| `auth_sessions` | 세션 식별자를 `_id`로 둔다 | 조회가 항상 식별자 단건이라 별도 유니크 인덱스가 필요하지 않다. 만료는 TTL 인덱스가 치운다 — TTL 감시는 분 단위로 돌아 즉시 지워지지 않으므로, 유효성 판정은 저장된 만료 시각과 현재 시각을 함께 본다 |
| `raw_<source>` | `source_native_id` 단일 유니크 | 컬렉션 자체가 이미 source별로 나뉘어 있어 source를 또 묶을 필요 없음 |

`source_native_id`는 **항상 문자열**로 저장한다 — 사이트마다 원본 ID가 숫자(`activity_id: 12345`)
이거나 문자열이어서, 타입 불일치로 인덱스가 어긋나는 걸 막기 위함.

```python
# src/infra/db.py — 앱 시작 시 1회 인덱스 생성(있으면 no-op)
def ensure_indexes() -> None:
    db = get_db()
    db["common_activities"].create_index(
        [("source", 1), ("source_native_id", 1)],
        unique=True,
        name="uniq_source_source_native_id",
    )
```

```python
# src/infra/repositories/raw_repository.py — raw_<source> 컬렉션은 컬렉션마다 자체 인덱스를 만듦
# (RawRepository 인스턴스 생성 시 자동 실행, ActivityRepository와 동일한 클래스 기반 패턴)
class RawRepository:
    def __init__(self, db: Database, source: str):
        self._collection = db[f"raw_{source}"]
        spec = SOURCE_REGISTRY.get(source)
        self._native_id_field = spec.native_id_field if spec else None
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        self._collection.create_index("source_native_id", unique=True, name="uniq_source_native_id")
```

DB 레벨 유니크 인덱스는 애플리케이션 코드의 upsert 로직과 **이중 방어**를 이룬다 — 코드에 버그가
있거나 동시 실행이 겹쳐도 DB가 최종적으로 중복을 막는다.

### `source_native_id`를 만들 수 없는 소스

`data_go_kr`처럼 사이트가 안정적인 고유 ID를 목록에 내려주지 않는 경우, `title + detail_url`
조합을 해시해 대체 ID로 쓴다(제목이나 URL이 바뀌면 새 문서로 취급됨 — 완벽하지 않지만 "동일
아이템의 중복 저장을 막는다"는 목적은 만족).

```python
# src/core/services/collection/schema_mapping.py, src/infra/repositories/raw_repository.py 공통 패턴
import hashlib

fallback_id = hashlib.sha1(
    f"{item.get('title')}|{item.get('detail_url')}".encode("utf-8")
).hexdigest()[:16]
```

## RawRepository / ActivityRepository — 둘 다 `src/infra/repositories/`

`RawRepository`(`src/infra/repositories/raw_repository.py`)가 raw 저장을, `ActivityRepository`
(`src/infra/repositories/activity_repository.py`)가 `common_activities` 저장을 전담한다. 메서드
이름 패턴(`upsert_one`/`upsert_many`/`find_many`)을 서로 맞췄다. `scripts/run_collectors.py`는
`RawRepository(db, source).upsert_many(items)`와 `ActivityRepository(db).upsert_many(normalized)`
로 각각 호출한다.

`ActivityRepository`는 **호출자가 보는 단일 진입점**이고, 파일 자체는 얇다 — 쓰기(upsert)와 단건
조회, 공개 상태 수동 지정만 직접 수행하고 나머지(쿼리 조립, 조회 실행, DTO 변환, 정제 쓰기, 병합)는
같은 폴더의 책임별 부속 모듈에 위임한다. 어느 파일이 무엇을 맡는지와 그렇게 나누는 규칙은
[`layer-responsibilities.md`](./layer-responsibilities.md) "repository가 커지면 책임별 부속 모듈로
나눈다" 절이 소유한다.

아래 절들이 `find_many()`나 `merge_documents()` 같은 이름을 쓸 때 호출 방법은 언제나
`ActivityRepository` 인스턴스 하나를 통하는 것이고, 구현이 어느 파일에 있는지는 그 절을 본다.

`src/infra/repositories/`에 두는 이유: 둘 다 FastAPI 요청 처리 중에만 쓰이는 게 아니라 API 서버와
무관하게 단독 실행되는 `scripts/run_collectors.py`도 같은 클래스로 upsert하기 때문이다. `src/api/`는
"FastAPI 서버 계층"으로 범위가 고정돼 있어(`directory-structure.md` 참고) collector/scripts가
`src.api`를 import하면 계층 경계가 흐려진다 — 이 판단 기준에 따라 API 전용 리포지토리를 위한
`src/api/repositories/`는 아예 없앴다(`docs/layer-responsibilities.md` 참고).

```python
# src/infra/repositories/raw_repository.py
class RawRepository:
    def __init__(self, db: Database, source: str):
        self._source = source
        self._collection = db[f"raw_{source}"]
        spec = SOURCE_REGISTRY.get(source)
        self._native_id_field = spec.native_id_field if spec else None
        self._ensure_indexes()

    def upsert_one(self, item: dict) -> str: ...  # 반환값: source_native_id
    def upsert_many(self, items: list[dict]) -> int: ...
    def find_many(self, *, skip=0, limit=50) -> tuple[list[dict], int]: ...
    def find_by_native_id(self, native_id: str) -> dict | None: ...
```

`SOURCE_REGISTRY`에 등록되지 않은 소스도 안전망으로 동작한다 — `_native_id()`가 title+detail_url
해시로 자동 폴백한다(`tests/unit/test_raw_repository.py`의
`test_unknown_source_still_works_via_hash_fallback` 참고).

## `SOURCE_REGISTRY` — 소스 하나를 등록하는 유일한 지점

`src/collectors/registry.py`의 `SOURCE_REGISTRY: dict[str, SourceSpec]`가 각 소스의 원본 고유
ID 필드, 정규화 함수, raw dataclass 세 가지를 `SourceSpec` 하나로 묶는다 — 세 조각이 한 곳에
모여 있으므로, 신규 소스를 등록하면서 한 조각을 빠뜨리면 `src/collectors/registry.py` import 시점에
`ValueError`로 바로 드러난다(예: 정규화 함수 등록을 빠뜨리면 raw에만 적재되고
`common_activities`에는 나타나지 않는 상태가 코드로 명시적으로 구분된다).

```python
# src/collectors/registry.py
@dataclass(frozen=True)
class SourceSpec:
    name: str
    native_id_field: str | None
    dto: type
    normalizer: Callable[[dict], dict] | None


SOURCE_REGISTRY: dict[str, SourceSpec] = {...}  # _build_registry()가 세 조각을 조립
```

읽는 쪽은 언제나 `SOURCE_REGISTRY` 하나만 본다 — 조각별 목록(고유 ID 필드만 모은 dict 등)을
따로 재노출하지 않는다. 두 이름으로 같은 사실을 제공하면 어느 쪽이 최신인지 읽는 사람이 판단해야
하기 때문이다.

신규 collector를 추가할 때 실제로 등록해야 하는 곳은 여전히 3곳(정규화 함수 본문 작성, DTO 작성,
`_NATIVE_ID_FIELDS`)이지만, 그 세 조각이 `SOURCE_REGISTRY`로 자동 조립되므로 "등록은 했는데 다른
곳에서 안 읽힌다"는 종류의 누락은 구조적으로 사라진다(`collector-integration.md` 체크리스트 참고).

## `marketing_posts` — 바깥에 올린 글의 이력

발행 회차가 바깥 플랫폼에 글을 올리면 한 줄을 남긴다. 이 컬렉션이 답하는 질문은 둘이다 —
**이 달에 몇 건 올렸나**(플랫폼별 상한을 세는 근거)와 **이 공고를 이미 올렸나**(중복 방지).

| 필드 | 뜻 |
|---|---|
| `platform` | 올린 곳(`x`·`threads`·`linkedin`·`instagram`) |
| `item_id` | 올린 공고 — `common_activities`의 그 공고를 가리킨다 |
| `month` | 상한을 세는 달(`YYYY-MM`) |
| `posted_at` | 올린 시각(UTC) |
| `title` / `url` | 사람이 알림에서 바로 눌러 확인할 수 있게 |

### 중복 방지 키: `(platform, item_id)` 유니크

회차 코드에 이미 두 겹의 확인이 있다(고를 때, 그리고 올리기 직전). 그런데 둘 다 **읽고 나서
쓰는** 사이에 틈이 있다 — n8n이 같은 회차를 다시 돌리면 두 실행이 그 틈에서 겹칠 수 있다.
인덱스가 그 틈을 원장 쪽에서 닫는다.

만드는 자리는 **발행 회차의 시작**이다(`scripts/marketing/run_round.py`). `src/infra/db.py`의
`ensure_indexes()`에 넣지 않는 이유는 그 파일이 인증 인덱스를 거부하는 이유와 같다: 그 함수는
수집 cron이 예외를 감싸지 않고 부르므로, 거기에 넣으면 이 인덱스가 실패하는 날 **수집이 함께
죽는다.**

이미 중복이 들어 있으면 인덱스는 만들어지지 않는다. 그때 **자동으로 지우지 않는다** — 무엇을
남길지는 사람이 고를 일이고, 올라간 글을 기록에서 지우면 그 글은 어디에도 없게 된다. 회차
보고가 그 사실을 적고 코드의 두 겹은 그대로 일한다.

### 보존: **영구**(지우지 않는다)

운영자 결정(2026-12-10). 이유: 이 기록이 중복 발행을 막는 **유일한 근거**다. 지우면 그만큼
오래된 공고가 다시 올라갈 수 있고, 같은 공고를 두 번 올리는 계정은 사람이 보기에 고장이 아니라
**스팸**이다. 양은 하루 몇 건이라 쌓여도 문제가 되지 않는다.

다른 기록의 보존 기간(기계 로그 14일, 작업 이력 1개월, 사고 이력 90일)과 **일부러 다르다** — 저것들은 사람이
읽고 잊는 기록이고, 이것은 기계가 판단에 쓰는 기록이다.

## `source_configs` — 소스 운영 관리(`SOURCE_REGISTRY`와는 다른 층위)

`SOURCE_REGISTRY`가 "이 소스를 어떻게 파싱/정규화하는가"를 코드로 고정하는 **개발자용** 등록
지점이라면, `source_configs` 컬렉션(`src/core/types/persistence/source_config.py`의 `SourceConfig`)은 "이
소스를 지금 실제로 수집해도 되는가"를 **운영자가 `/source-configs` API로 즉시 켜고 끌 수 있는**
운영 제어 레이어다. 둘은 대체 관계가 아니라 함께 쓰인다 — collector 코드는 여전히
`SOURCE_REGISTRY`가 결정하고, "지금 그 collector를 돌려도 되는가"만 `source_configs`가 결정한다.

```python
# src/core/types/persistence/source_config.py
@dataclass
class SourceConfig:
    source_id: str
    name: str
    collection_type: str  # "API" | "STATIC_WEB" | "DYNAMIC_WEB" | "FILE"
    base_url: str
    schedule: str
    rate_limit: float
    policy_status: str  # "PENDING" | "APPROVED" | "REJECTED"
    enabled: bool  # true면 크롤링 대상 — policy_status가 APPROVED일 때만 true로 전환 가능
    created_at: datetime
    updated_at: datetime
```

- **등록·수정**: `PUT /source-configs/{source_id}` — 신규 등록 시 `policy_status=PENDING`,
  `enabled=false`로 시작한다(운영자가 명시적으로 승인·활성화해야 함).
- **정책 승인**: `PUT /source-configs/{source_id}/policy-status`로 `PENDING`/`APPROVED`/`REJECTED`
  전환.
- **활성화/비활성화**: `POST /source-configs/{source_id}/activate`(policy_status가 APPROVED가
  아니면 409로 거부) / `POST /source-configs/{source_id}/deactivate`(승인 상태와 무관하게 항상
  허용).
- **실제 수집 게이팅**: `src/core/services/collection/crawl_runner.py`의 `run_source()`/`run_all()`이 collector 실행
  직전에 `SourceConfigRepository.is_enabled(source)`를 확인한다 — **레코드가 아예 없는 소스는
  안전하게 `True`(등록 여부와 무관하게 실행)** 로 취급한다. `source_configs`에 아직 등록하지
  않은 소스의 수집이 등록 누락만으로 멈추면 안 되기 때문이다.
  명시적으로 등록됐는데 `enabled=false`인 소스만 건너뛴다(`run_all()`의 응답 `skipped` 목록에
  나타남).
- 인증은 붙어 있지 않다 — 이유와 해소 조건은 [`limitations.md`](./limitations.md)가 소유한다
  (`/crawl-jobs`와 동일한 원칙).

## 소스별 raw DTO — `src/core/types/persistence/raw/`

각 소스가 `raw_<source>`에 실제로 어떤 필드를 저장하는지는 `src/core/types/persistence/raw/<source>.py`의
dataclass가 코드/타입으로 명시한다(예: `BokjiroRaw`, `AllforyoungRaw`). collector는 여전히 dict를
반환/저장한다(사이트 필드가 늘거나 빠져도 저장이 깨지지 않아야 하는 raw 보존 원칙) — dataclass는
**읽을 때** 쓰는 타입이다.

필드는 대개 평평한 문자열이지만 **중첩 목록을 담는 소스도 있다.** `raw_lh_apply`의 `house_types`가
그 경우다 — 보증금·월임대료·전용면적이 공고가 아니라 주택형 단위로 정해져서, 공고 단위 필드로
눌러 담으면 어느 주택형의 값인지가 사라진다. 그래서 `list[dict[str, str | None]]`로 보존한다
(`attachments`도 같은 모양이다). `content_hash` 계산과 `_to_dto()` 복원은 중첩 값을 그대로 다루므로
추가 처리가 필요하지 않다.

```python
# src/core/types/persistence/raw/bokjiro.py
@dataclass
class BokjiroRaw:
    source: str
    service_id: str
    title: str | None
    department: str | None
    ...  # 전체 필드는 파일 참고
```

`RawRepository.find_many_typed()` / `find_by_native_id_typed()`가 저장된 dict를 이 dataclass로
복원해 반환한다(`SOURCE_REGISTRY[source].dto`를 통해). `RAW_DTO_MAP`(`src/core/types/persistence/raw/
__init__.py`)과 `_NATIVE_ID_FIELDS`(`src/collectors/registry.py`)의 키 집합은 항상 일치해야
한다(`tests/unit/test_raw_dto_registry.py`가 자동 검증).

## `RawSource` — 코드젠으로 생성되는 API 경로 파라미터 Enum

`src/shared/generated/raw_source_enum.py`의 `RawSource`는 `python scripts/gen_source_enum.py`가
`SOURCE_REGISTRY` 키에서 생성하는 파일이다(직접 손으로 고치지 않음, 파일 상단에 AUTO-GENERATED
경고 포함). `RawSource`를 딕셔너리에서 런타임에 동적으로 만드는 대신 실제 `.py` 파일로 생성하는
이유: IDE 자동완성/정적 분석이 `RawSource.bokjiro` 같은 멤버를 코드만 보고 알 수 있게 하면서도,
소스를 추가/삭제할 때 손으로 나열을 맞출 필요가 없게 하기 위함이다. 재생성을 깜빡하면
`tests/unit/test_generated_source_enum.py`가 실패한다.

## `/raw/{source}` — raw 컬렉션 조회 + 수동 삭제 API

`src/api/routers/raw.py`가 `find_many_typed()`/`find_by_native_id_typed()`를 그대로 노출한다(조회는
읽기 전용 — 생성/수정은 `scripts/run_collectors.py`(또는 `/crawl-jobs` 수동 트리거)만 한다).
`source` 경로 파라미터는 위 `RawSource` Enum이라 등록되지 않은 소스명은 라우터 진입 전에 422로
걸러진다 — 오타 소스명으로 `raw_<오타>` 컬렉션이 실수로 생기는 일을 막는다. 응답은 소스마다 필드가
다르지만 타입 없는 dict로 내려주지 않는다 — `source` 필드를 discriminator로 쓰는 판별 유니온
(`RawItemResponse`, `src/api/schemas/raw.py`)이고, 유니온 멤버인 소스별 pydantic 모델은 위 dataclass를
단일 진실로 삼아 `python scripts/gen_raw_item_schemas.py`가 `src/shared/generated/raw_item_schemas.py`로
생성한다(`RawSource` Enum과 같은 코드젠 방식 — 재생성을 깜빡하면
`tests/unit/test_generated_raw_item_schemas.py`가 실패한다). 정확한 필드는 여전히 위 dataclass가
단일 출처이고, `openapi.json`·FE SDK는 거기서 생성된 소스별 스키마를 그대로 받는다.

버전 이력 조회(`GET /raw/{source}/{native_id}/versions`)만은 저장 문서를 그대로 싣는다 — 이력
문서는 소스별 필드에 더해 저장 메타데이터(`version`/`content_hash`/`raw_id`/`superseded_at`)와 그
버전 시점에만 있던 옛 필드까지 보존하므로, 판별 유니온으로 검증하면 보존 대상이 응답에서 빠진다
(원본 보존이라는 raw 컬렉션의 존재 이유와 충돌).

**삭제(DELETE)만 예외적으로 제공한다** — `DELETE /raw/{source}/{native_id}`
(`RawRepository.delete_by_native_id()`). 잘못 수집된 원본 항목을 수동으로 지우기 위한 용도이며,
생성/수정 API는 없다(raw는 collector 전용 쓰기 경로라는 원칙을 유지). 존재하지 않는 `native_id`면
404를 반환한다(`tests/api/test_raw.py` 참고).

## `/crawl-jobs` — 수동 크롤링 트리거 API (비동기, MongoDB에 작업 이력 저장)

특정 소스 하나 또는 전체 소스를 수동으로 즉시 실행하고 싶을 때 쓰는 API다(매일 2회 자동 실행은
배포 서버(GCP e2-micro VM)의 OS cron이 이 저장소의 `scripts/run_collectors.py`를 직접 실행하는
방식이다 — `docs/deployment-gcp.md`, `cron/README.md` 참고. 이 `/crawl-jobs` API는 그와 별개로
"지금 당장 특정 소스만" 다시 돌리고 싶을 때 쓰는 수동 트리거다). `POST /crawl-jobs`(`{"source": "linkareer"}` 또는 `{}`/`"all"`로
전체)는 작업을 `crawl_jobs` 컬렉션에 `status="pending"`으로 즉시 저장하고 작업 id를 202로 반환한
뒤, 실제 크롤링은 FastAPI `BackgroundTasks`로 응답 전송 이후 실행한다 — 오래 걸리는 크롤링이 HTTP
응답을 막지 않는다. `GET /crawl-jobs/{job_id}`로 진행 상태(`pending`/`running`/`completed`/`failed`)와
결과(수집 건수 또는 실패 사유)를 조회한다. 작업 이력이 MongoDB에 남으므로 API 서버가 재시작돼도
과거 작업 상태를 계속 조회할 수 있다.

실제 collector 실행/적재 로직은 cron(`scripts/run_collectors.py`)과 완전히 같은 코드
(`src/core/services/collection/crawl_runner.py`의 `run_source()`/`run_all()`)를 공유한다 — 수동 트리거와 cron이 서로
다른 저장 로직을 타서 동작이 갈리는 일이 없다. **이 API에는 인증이 붙어 있지 않다** —
`/source-configs`와 동일한 원칙이고, 이유와 해소 조건은 [`limitations.md`](./limitations.md)가
소유한다.

**중복 트리거 가드**: 같은 소스(또는 "all")에 이미 `pending`/`running` job이 있는 상태에서 또
`POST /crawl-jobs`를 호출하면 409를 반환한다(`CrawlJobRepository.find_active_by_source()`,
`CrawlJobService.create_job()`). upsert가 멱등적이라 동시 실행 자체가 데이터를 손상시키진 않지만,
같은 소스를 중복으로 크롤링하는 자원 낭비를 막기 위함이다. `source="linkareer"`가 진행 중일 때
`source="all"`을 트리거하는 것처럼 target 문자열 자체가 다른 경우는 막지 않는다(현재는 정확히
같은 target 문자열 기준의 단순 가드).

**인덱스**: `(source, status)` 복합 인덱스로 `find_active_by_source()` 조회를 지원하고,
`created_at` 인덱스는 향후 이력 목록 API가 추가될 것을 대비해 미리 갖춰둔다(현재 `GET`은 단건
조회뿐이라 당장 필요하진 않음) — `CrawlJobRepository._ensure_indexes()`.

```jsonc
// crawl_jobs 컬렉션 문서 하나(완료된 단일 소스 작업 예시)
{
  "_id": "ObjectId(...)",
  "source": "linkareer",              // 소스명 하나 또는 "all"
  "status": "completed",               // pending | running | completed | failed
  "created_at": "2026-08-27T01:00:00Z",
  "updated_at": "2026-08-27T01:00:12Z",
  "started_at": "2026-08-27T01:00:01Z",
  "finished_at": "2026-08-27T01:00:12Z",
  "result": { "item_count": 42, "raw_count": 42, "common_count": 40 },
  "error": null
}
```

## `common_activities`의 `also_available_on`/`merged_into` — 교차 출처(cross-source) 병합

서로 다른 플랫폼에 올라온 동일한 활동/공고를 하나의 통합 뷰로 보여주기 위한 필드 쌍이다 —
자세한 매칭 로직/판단 근거는 `docs/data-refinement.md`의 `dedup.py` 절을 본다, 여기서는 저장
형태만 다룬다.

- `also_available_on: list[CrossSourceRef]`(`src/core/types/persistence/common_activity.py`,
  `src/api/schemas/activity.py`의 pydantic `CrossSourceRef`도 동일 필드) — 흡수하는 쪽(primary)
  문서에 채워진다. 각 원소는 `{"source": "...", "source_native_id": "...", "detail_url": "..."}`.
- `merged_into: str | None` — 흡수된 쪽(복제본) 문서에 채워진다. 흡수한 쪽의 `opportunity_id`.
  `merge_confidence`/`merged_at`과 함께 감사 기록을 남긴다.

```jsonc
// primary 문서
"also_available_on": [
  { "source": "campuspick", "source_native_id": "912345", "detail_url": "https://campuspick.com/..." }
]

// 복제본(campuspick:912345) 문서
"merged_into": "linkareer:912345",
"merge_confidence": 0.92,
"merged_at": "2026-09-12T10:00:00Z"
```

매칭(중복 판정)은 `src/core/services/refinement/dedup.py`의 `find_duplicate_candidates()`가 제목
유사도(`difflib`) + 주관기관 정보 기반으로 자동 수행하고,
`ActivityRepository.merge_documents()`(구현은 `src/infra/repositories/activity_merge_repository.py`의
`ActivityMergeRepository`)가 실제로 위 필드들을 채운다. 이미 병합된 문서를 다시 병합 대상으로
지정해도 `_resolve_merge_root()`가 병합 체인의 뿌리 문서를 따라가 포인터가 끊기지 않게 한다.
관리자는
`POST /activities/{activity_id}/unmerge`로 병합을 원복할 수 있다 — 필드를 실제로 합치지 않고
포인터만 남기는 설계라 원복이 항상 가능하다(원본 필드 손실 없음).
`GET /activities`는 기본적으로 `merged_into`가 있는 문서를 숨긴다 — `include_merged=true`로
전체를 볼 수 있다.

## `common_activities`에 통합되는 소스

`normalize_item()`(`src/core/services/collection/schema_mapping.py`)에 정규화 함수가 등록된 소스만 raw 저장과 별도로
`common_activities`에도 upsert된다. 등록되지 않은 소스는 raw에만 남고 자동 스킵된다. 현재
`SOURCE_REGISTRY`에 등록된 소스 전부가 정규화 함수를 갖는다(job인 saramin/jobkorea 포함 —
`category="job"`, 주택청약인 applyhome/lh_apply는 `category="housing"`). saramin/jobkorea는
judge_period()를 collector 단계에서 호출하지 않고 `start_date`/`deadline` 원본 문자열만 raw에
저장하므로, `normalize_item()`이 그 값을 받아 기간을 판정한다. `common_activities`에는
`period_basis`를 제외한 4개 필드(`period_status`/`period_start`/`period_end`/`raw_period_text`)만
채운다 — 나머지 소스도 이 4개만 복사하므로 소스 전체가 같은 필드 집합을 유지한다
(`period_basis`는 raw 컬렉션에만 남는 판정 근거 메모).

`organization`·`application`·`benefits`·`regions`·`tags`·`eligibility_rule`은 수집 시점에 원본의 구조화된
값으로 채운다. 정제가 채운 문서(`refined_at`, 자격조건은 `eligibility_classified_at`이 있는 문서)에서는
재수집이 이 필드를 바꾸지 않는다. 규칙으로 만든 자격조건은 `eligibility_confidence`가 1.0이고
`eligibility_classified_at`이 비어 있어 정제 결과와 구분된다.

## 소스별 raw DTO와 마찬가지로, common_activities도 `CommonActivity` 타입이 유일 진실이다

`src/core/types/persistence/common_activity.py`의 `CommonActivity` dataclass가 `common_activities` 문서
구조의 유일 진실이다 — `src/api/schemas/activity.py`의 pydantic 모델(`ActivityBase` 등)은 이
dataclass를 참조해 API 요청/응답 검증만 담당하고 필드 목록을 독립적으로 정의하지 않는다. 두 정의가
어긋나지 않는지는 `tests/unit/test_common_activity_dto.py`가 필드명 집합 비교로 자동 검증한다
(raw DTO와 `SOURCE_REGISTRY`의 관계를 `test_raw_dto_registry.py`가 검증하는 것과 동일한
패턴). `ActivityRepository.find_many_typed()`/`find_by_id_typed()`가 저장된 dict를 이 dataclass로
복원해 반환한다(변환 자체는 `src/infra/repositories/activity_dto_mapper.py`의 `to_dto()`가 담당 —
`RawRepository.find_many_typed()`와 동일한 패턴). 문서에 `schema_version`/`processing_version`이
없는 레거시 문서를 복원할 때는 `src/core/types/persistence/schema_versions.py`의
`CURRENT_SCHEMA_VERSION`/`CURRENT_PROCESSING_VERSION`을 기본값으로 채운다 — 쓰기 경로가 문서에
찍는 값과 읽기 경로가 채우는 기본값이 같은 상수를 보게 해, 버전을 올리면 두 경로가 함께 따라
올라간다.

```python
# src/core/types/persistence/common_activity.py — 기반계약 단계의 핵심 필드만 발췌. 데이터 정제
# 단계가 추가한 organization/application/benefits/regions/tags/status/category_*/
# eligibility_rule/merged_into 등은 여기 다시 나열하지 않는다 — `docs/data-refinement.md`가
# 그 필드들의 유일한 설명 지점이다(두 곳에 나열하면 한쪽만 갱신돼 어긋난다).
@dataclass
class CommonActivity:
    opportunity_id: str
    title: str | None
    source: str
    source_native_id: str
    category: str
    detail_url: str | None
    summary: str | None
    period_status: str
    period_start: str | None
    period_end: str | None
    raw_period_text: str | None
    first_collected_at: datetime
    last_seen_at: datetime
```

## 수집 시점 홈페이지 지원 URL

`raw_jobkorea.application_url`과 `raw_saramin.application_url`은 원천에 등록된 홈페이지 지원 목적지다. 필드 없음은 미확인,
`null`은 홈페이지 지원이 없다고 확인한 상태다. 상세 확인 실패는 필드를 채우지 않는다.
`common_activities.application_url`과 조회 응답은 같은 주소를 담고, 기존 문서는 기본값
`null`로 읽는다. `detail_url`은 원문 공고 주소로 유지한다. AI가 채우는 `application`과
독립되어 재정제의 영향을 받지 않는다. canonical 변환은 기존 `application.apply_url`에 연결한다.

조회·정렬 조건이 아니므로 별도 인덱스는 없다. 기본값이 있는 하위호환 추가라 스키마 버전은
유지한다. 보충은 raw의 해시·버전 이력을 갱신하되 다른 내용과 전체 수집 시각을 보존한다.
실행 절차는 [수집 표준](collector-integration.md)의 채용 홈페이지 지원 URL 보충 절이 소유한다.

## `common_activities`에 필드를 하나 추가하는 절차

신규 collector 추가(`collector-integration.md` §5)와 같은 수준의 순서다. 1~4는 항상 하고, 5~10은
해당될 때만 한다. 이 절차가 이 필드 추가의 단일 진실이고, `src/core/AGENTS.md`는 여기로 안내만 한다.

1. **`src/core/types/persistence/common_activity.py`의 `CommonActivity`에 필드를 추가한다.** 이
   dataclass가 문서 구조의 유일 진실이다. 기존 문서에는 그 필드가 없으므로 **기본값을 반드시
   준다**(`None`, 또는 컬렉션이면 `field(default_factory=...)`). 필드의 의미·채워지는 시점은
   클래스 docstring에 절을 하나 늘려 적는다.
2. **값이 "일반 복원"으로 되살아나는지 판단해, 아니면 `src/infra/repositories/activity_dto_mapper.py`에
   등록한다.** `to_dto()`는 기본적으로 `doc.get(필드명)`으로 채우므로, **기본값이 `None`인 단순
   스칼라 필드는 1번만으로 끝난다.** 아래 셋 중 하나라도 해당하면 `_SPECIAL_FIELDS`에 필드명을
   넣고 `to_dto()`에 복원 한 줄을 직접 추가해야 한다 — 하지 않으면 값이 있는 문서를 typed
   조회할 때 조용히 `None`이 되거나 dataclass가 아닌 raw dict가 들어간다.
   - 리스트/딕셔너리 계열(문서에 키가 없을 때 `None`이 아니라 빈 컬렉션이어야 한다 — kwargs에
     `None`을 명시적으로 넘기면 `default_factory`가 적용되지 않는다)
   - 중첩 dataclass(예: `OrganizationInfo`)라 `dict`를 그 타입으로 감싸야 하는 경우
   - 기본값이 `None`이 아닌 경우(예: `publish_status`, `schema_version` — `doc.get()`의 `None`
     결과를 그대로 쓰면 안 된다)
3. **`src/api/schemas/activity.py`에 같은 필드를 추가한다.** 응답에 노출하려면 이 파일을 고쳐야
   한다 — 클라이언트가 직접 보내는 값이면 `ActivityBase`에, 서버(수집·정제 파이프라인)가 계산해
   채우는 값이면 `ActivityRead`에 둔다. 빠뜨릴 수 없다:
   `tests/unit/test_common_activity_dto.py`가 `CommonActivity`와 `ActivityRead`의 필드명 집합이
   정확히 같은지(차이는 API 전용 `id` 하나뿐) 비교해 실패시킨다.
4. **누가 채우는지를 정하고 그 쓰기 경로에 반영한다.** 판단 기준은 "그 값을 계산하는 데 문서
   내용을 읽어야 하는가"다.
   - **수집 시점**(`src/core/services/collection/schema_mapping.py`의 소스별 `_<site>()` 함수):
     원본 응답의 필드를 옮기거나 그것만으로 계산되는 값. 소스마다 필드명이 다르므로 **소스별
     매핑 함수를 모두** 손대야 전 소스에서 채워진다.
   - **정제 시점**(`src/core/services/refinement/`): 문서 본문을 읽어야 하거나(AI 구조화 추출·분류),
     여러 문서를 함께 봐야 하는 값(중복 병합). 이 경우 쓰기는
     `src/infra/repositories/activity_refinement_writer.py`에 `apply_*()` 메서드를 늘리고, 그
     시그니처를 `src/core/ports/activity_refinement_repository.py`의 Protocol에도 추가한다
     (도메인 계층은 구체 repository를 모르므로 Port를 거치지 않으면 정제 코드가 호출할 수 없다).
   - **매 upsert마다 서버가 재확정하는 값**이면(예: `opportunity_id`) 위 둘 대신
     `ActivityRepository.upsert_one()`의 `$set`에 넣는다.
5. **필수 필드로 만들 거라면 `src/infra/db.py`의 `_COMMON_ACTIVITY_VALIDATOR`에도 넣는다.**
   `required` 목록과 `properties` 타입 양쪽이다 — pydantic만으로는 API를 거치지 않는 쓰기 경로
   (수집 배치)의 누락을 잡지 못한다. 이미 저장된 문서에는 그 필드가 없으므로, 필수로 만들려면
   먼저 전 문서를 채우는 경로가 있어야 한다(위 "필수 필드를 DB가 직접 강제한다" 절).
6. **필터·정렬에 쓸 필드면 인덱스를 그 자리에서 검토한다** — `src/infra/db.py`의
   `_ensure_search_indexes()`에 인덱스를, `src/infra/repositories/activity_query_builder.py`에
   조건 조립을 추가한다. 키워드 검색 대상으로 삼으려면 필드 목록의 단일 출처인
   `src/core/types/persistence/keyword_search.py`의 `KEYWORD_SEARCH_FIELD_WEIGHTS`에 넣는다
   (인덱스 정의와 정규식 폴백이 둘 다 이 상수를 읽는다).
7. **`CURRENT_SCHEMA_VERSION`을 올릴지 판단한다**(`src/core/types/persistence/schema_versions.py`).
   기준은 **하위호환 여부** 하나다 — 1번에서 기본값을 준 필드 추가는 옛 문서를 그대로 읽을 수
   있으므로 **올리지 않는다.** 필드를 지우거나 이름·의미·타입을 바꿔서 옛 문서를 변환 없이 읽을
   수 없게 될 때만 올린다(이 값은 마이그레이션 스크립트가 "이 문서가 구버전 구조인가"를 판단하는
   유일한 근거다). 함께 있는 `CURRENT_PROCESSING_VERSION`은 별개 축이다 — 4번을 수집 시점
   (`schema_mapping.py`)으로 정해서 정규화 로직 자체가 바뀌었고, "이 문서가 그 변경 전후 어느
   로직으로 만들어졌는지" 구분이 필요할 때 올린다.
8. **코드젠 4종 중 둘만 다시 돌린다.** 3번에서 `src/api/schemas/activity.py`가 바뀌었으므로
   API 스펙 계열 둘이 대상이다:

   ```bash
   python scripts/gen_openapi_spec.py   # openapi.json
   python scripts/gen_api_docs.py       # docs/api-reference.md
   ```

   재생성 전까지는 `tests/unit/test_openapi_spec.py`의 드리프트 검사가 실패한다(3단계까지 끝낸
   시점에 전체 테스트를 돌리면 이 하나만 빨간불이다 — 그게 8단계를 아직 안 했다는 신호다).
   `gen_source_enum.py`와 `gen_raw_item_schemas.py`는 `SOURCE_REGISTRY`와 소스별 **raw** dataclass만
   보므로 `common_activities` 필드 추가와 무관하다 — 다시 돌릴 필요가 없다. FE SDK는
   `openapi.json`에서 코드젠되므로 `cd sdk && npm run codegen`으로 확인한다(`docs/sdk.md`).
9. **테스트를 추가한다.** 필드를 채우는 순수 함수(정규화 매핑, 정제 단계)는 `tests/unit/`에,
   응답 노출은 `tests/api/`에 둔다. 2번에서 특수 복원을 추가했으면 "값이 있는 문서"와 "필드가
   아예 없는 문서" 양쪽을 typed 조회하는 테스트를 함께 둔다.
10. **문서를 갱신한다.** 정제 단계가 채우는 필드면 [`data-refinement.md`](./data-refinement.md)가
    그 필드 설명의 유일한 지점이고, 수집 시점에 채우는 공통 필드면 이 문서의 아래 "필드 예시"에
    추가한다 — 같은 필드를 두 문서에 나열하지 않는다.

## `common_activities` 필드 예시

```jsonc
{
  "_id": "ObjectId(...)",
  "opportunity_id": "linkareer:912345",         // f"{source}:{source_native_id}" — 서버가 항상 재계산
  "title": "2026 대학생 아이디어 공모전",     // 활동/공고 이름 (공통 필드 ①)
  "source": "linkareer",                       // 데이터 출처 (공통 필드 ④)
  "source_native_id": "912345",                // 출처 사이트 원본 ID(문자열 고정)
  "category": "contest",                        // 유일 진실은 src/core/services/refinement/categorization.py의 CATEGORY_CHOICES(8종)
  "detail_url": "https://www.linkareer.com/activity/912345",
  "summary": "대학생을 대상으로 아이디어를 공모합니다. …", // 본문. 없으면 null이며 기관명을 넣지 않는다 (공통 필드 ③)
  "period_status": "ongoing",                    // 마지막으로 수집한 날의 기간 판정 (공통 필드 ②)
  "period_start": null,
  "period_end": "2026-09-30",
  "raw_period_text": null,
  "first_collected_at": "2026-08-24T10:00:00Z", // 이 문서가 처음 저장된 시각(재수집돼도 안 바뀜)
  "last_seen_at": "2026-08-24T10:00:00Z",       // 가장 최근에 이 문서가 (재)확인된 시각
  "also_available_on": []                        // 교차 출처 목록(병합 시 채워짐 — 위 `also_available_on`/`merged_into` 절 참고)
}
```

## `raw_<source>` 필드 예시(사이트 그대로 + 최소 메타)

```jsonc
// raw_bokjiro 컬렉션 문서 하나 — 항상 "현재 최신 버전"만 담는다(과거 버전은 아래 raw_bokjiro_versions 참고)
{
  "_id": "ObjectId(...)",
  "service_id": "WLF00000123",                 // 사이트 원본 ID(원본 타입 그대로 보존 가능)
  "source_native_id": "WLF00000123",             // 인덱스용으로 문자열 사본을 추가로 저장
  "title": "...", "department": "...", "target_detail": "...",  // 이하 원본 필드 전부 그대로
  "period_status": "ongoing", "period_start": null, "period_end": "2026-09-30",
  "content_hash": "sha256:...",                 // 이 버전을 만들 때의 원본 해시(변동 필드 제외)
  "version": 2,                                  // 이 native_id에 대해 몇 번째로 다른 내용인지
  "raw_id": "bokjiro:WLF00000123:v2",           // f"{source}:{source_native_id}:v{version}" — 이 버전 자체의 고유 ID
  "first_collected_at": "2026-08-24T10:00:00Z", // 이 native_id를 처음 발견한 시각(버전이 바뀌어도 안 바뀜)
  "last_seen_at": "2026-09-04T09:00:00Z"        // 가장 최근 재수집 시각(내용이 같아도 갱신됨)
}
```

## `collection_failures` — 저장되지 못한 항목의 기록

항목을 저장하지 않으므로 "왜 빠졌는가"는 여기에만 남는다. 회차마다 항목별로 한 건씩 쌓이고,
`GET /crawl-jobs/failures`로 읽는다.

| 필드 | 뜻 |
|---|---|
| `source` | 소스명 |
| `native_id` | 원본 항목 ID. 목록 하나가 통째로 실패하면 `list:<목록명>` |
| `kind` | `transient`(다음 회차에 나을 수 있음) 또는 `permanent`(구조 변경·없어진 항목) |
| `reason` | 사유. 저장 직전에 비밀값을 지운다 |
| `occurred_at` | 기록 시각. TTL 인덱스 `ttl_occurred_at`이 `COLLECTION_RECORD_RETENTION_DAYS`(기본 30일) 뒤에 지운다 |

## `source_quota_markers` — 호출 한도를 다 쓴 날의 표시

`_id`가 `<source>:<KST 날짜>`인 문서 하나다. 있으면 그 소스는 오늘 한도를 다 쓴 것이고, 같은 날의 다음 회차는
요청을 보내지 않는다. 공공데이터포털의 일일 한도가 한국 시간 자정에 풀리므로 날짜도 한국 시간이다. `marked_at`의
TTL 인덱스가 3일 뒤에 지운다.

## `raw_<source>_versions` — 원문 버전 이력(교체되기 직전 상태만 보존)

재수집한 내용이 직전과 다르면 `RawRepository.upsert_one()`이 **교체되기
직전의 상태**를 `raw_<source>_versions` 컬렉션으로 옮겨 보존한 뒤 `raw_<source>`의 `version`을
1 올린다. 내용이 같으면(하루 2회 재수집해도 대부분은 안 바뀐다) 버전은 그대로 두고
`last_seen_at`만 갱신한다 — 매번 동일한 버전을 이력에 쌓지 않기 위함이다.

다음은 "다른 내용"으로 보지 않는다(목록의 단일 출처는 `raw_repository.py`의 상수다):

- **조회수와 남은 날짜**(`view_count`, `raw_dday`): 원문이 그대로여도 조회할 때마다 바뀐다. 새 버전을
  만들지 않고 현재 문서에 최신 값만 쓴다.
- **쉼표로 이은 분류 목록의 순서**(`keyword`, `life_cycle` 등): 사이트가 호출마다 순서를 바꿔 돌려준다.

비교는 저장된 `content_hash`가 아니라 저장된 문서에서 다시 계산한 값으로 한다. 저장된 값은 그 버전을
만들 때의 규칙을 따르므로, 규칙을 바꾼 날 모든 문서가 새 버전이 되지 않게 하기 위함이다.

```jsonc
// raw_bokjiro_versions 컬렉션 문서 하나 — 더 이상 최신이 아닌 과거 버전
{
  "_id": "ObjectId(...)",
  "source_native_id": "WLF00000123",
  "version": 1,                                  // 이 버전 자체의 번호(현재는 raw_bokjiro에 version=2로 있음)
  "raw_id": "bokjiro:WLF00000123:v1",
  "content_hash": "sha256:...",                 // v1 시점의 해시(현재 raw_bokjiro의 content_hash와 다름)
  "title": "...",                                // 그 시점의 원본 필드 전체(교체 당시 그대로)
  "superseded_at": "2026-09-04T09:00:00Z"       // v2로 교체된 시각
}
```

전체 버전 히스토리는 "`raw_<source>_versions`의 과거 버전들 + `raw_<source>`의 현재 버전"을 합쳐서
본다 — 현재 버전 자체를 두 컬렉션에 중복 저장하지 않기 위한 설계다.
`RawRepository.find_versions_by_native_id(native_id)`(별칭 `list_versions()`)가 과거 버전만
오래된 순으로 반환한다. `GET /raw/{source}/{native_id}/versions`로 REST 조회도 가능하다
(아래 롤백을 위한 버전 목록 조회, `src/api/routers/raw.py`).

**롤백**: `RawRepository.restore_version(native_id, version)`이 과거 `version`의
내용으로 되돌린다 — 데이터를 지우지 않고 "현재 최신 상태를 먼저 이력으로 보관한 뒤, 되돌아간
내용을 새 버전(기존 최신 버전 + 1)으로 저장"하는 방식이라 복원의 복원도 항상 가능하다.
`POST /raw/{source}/{native_id}/restore/{version}`으로 트리거한다. **raw를 되돌려도
`common_activities`의 정제 결과는 자동 재계산되지 않는다** — content_hash가 바뀌므로 다음 정제
배치 실행 시 `refined_from_content_hash` 비교 로직이 재추출 대상으로 자동 감지한다
(`docs/data-refinement.md` 참고).

## 원문·대표 공고·버전 3계층 — 추적 가능성과 필수 필드 제약

"기회(Opportunity) 하나 · 그 원문(Source) · 그 버전(Version)"이라는 3계층 모델은 별도 컬렉션이
아니라 아래 대응 관계로 표현된다 — 이름만 다를 뿐 이미 있는 컬렉션이 그 역할을 한다:

| 개념 | 이 저장소의 실제 구현 |
|---|---|
| 기회(공통 필드 + 카테고리별 확장) | `common_activities`의 `CommonActivity`(공통 필드) + `organization`/`application`/`benefits`/`eligibility_rule` 등 정제 필드(카테고리별 확장에 대응, `docs/data-refinement.md`) |
| 원문 관계 | `raw_<source>` 컬렉션 — `source_native_id`로 common 문서와 연결(`opportunity_id = f"{source}:{source_native_id}"`) |
| 버전 | `raw_<source>_versions`(원문 버전 이력, 위 절) + `CommonActivity.refinement_version`(정제 결과 버전) |

이 3계층이 실제로 보장하는 것은 셋이다.

- **원문(raw)→대표 공고(common)→버전을 서로 조회할 수 있다.** 세 방향 모두 `source_native_id`
  하나로 이어진다 — `RawRepository.find_by_native_id()`/`find_versions_by_native_id()`가 원문과
  그 버전 이력을, `ActivityRepository.find_by_opportunity_id()`/`find_by_opportunity_id_typed()`가
  raw 문서의 `source`+`source_native_id`로 계산한 `opportunity_id`로 대표 공고를 돌려준다.
  `_id`가 아니라 이 안정 식별자를 쓰는 이유는 위 `opportunity_id` 설명을 본다. 전체 체인을
  왕복 검증하는 회귀 테스트는 `tests/unit/test_raw_to_common_traceability.py`.
- **필수 필드를 DB가 직접 강제한다.** `src/infra/db.py`의 `ensure_indexes()`가
  `common_activities`에 MongoDB **JSON Schema validator**(`collMod`)를 걸어 `opportunity_id`/
  `source`/`source_native_id`/`category`/`period_status`/`first_collected_at`/`last_seen_at`/
  `schema_version`/`processing_version`을 필수로 요구한다 — pydantic(API 요청/응답 계층)의 검증과
  이중 방어를 이룬다. `validationLevel="moderate"`이므로 이미 이 필드를 갖춘 문서에 대한 이후
  쓰기만 검증하고, 검증기가 생기기 전에 저장된 문서는 다시 upsert되기 전까지 막지 않는다.
  `mongomock`(테스트)은 `collMod`를 지원하지 않으므로 실패를 잡아 경고 로그만 남기고 계속
  진행한다 — 실제 MongoDB(Atlas 포함)에서만 적용된다.
- **기록 시각과 버전이 매 쓰기마다 채워진다.** "마지막으로 기록된 시각"은 `last_seen_at`
  하나가 담당한다 — 매 upsert마다 갱신되므로 같은 의미의 `updated_at`을 따로 두지 않는다(같은
  개념을 두 이름으로 중복 저장하지 않는다는 원칙). `schema_version`/`processing_version`은
  `ActivityRepository.upsert_one()`이 매 upsert(신규 저장·재수집 갱신 모두)마다
  `CURRENT_SCHEMA_VERSION`/`CURRENT_PROCESSING_VERSION` 상수로 덮어쓴다 — "필수 저장"을 문서
  하나하나가 아니라 쓰기 경로 자체가 보장하는 구조다. 두 상수는
  `src/core/types/persistence/schema_versions.py`가 단일 출처이고, 읽기 경로
  (`activity_dto_mapper.to_dto()`가 값 없는 문서를 복원할 때 쓰는 기본값)도 같은 상수를 본다 —
  저장 기술과 무관한 도메인 계약이라 리포지토리 파일이 아니라 타입 폴더에 둔다. 필드 자체의
  의미는 `src/core/types/persistence/common_activity.py`의
  "schema_version/processing_version" 절.

**raw+common+버전 쓰기는 하나의 트랜잭션으로 묶지 않는다.** Mongo 멀티 도큐먼트 트랜잭션
(`session.with_transaction()`)을 쓰지 않는 이유는 테스트 전략과 충돌하기 때문이다 — 팀 공유
MongoDB는 Atlas M0(`docs/deployment-gcp.md`)라 리플리카셋 자체는 트랜잭션을 지원하지만, 이
저장소의 전체 테스트 스위트가 쓰는 `mongomock`은 멀티 도큐먼트 트랜잭션
(`session.start_transaction()`)을 안정적으로 지원하지 않는다. 트랜잭션을 도입하면 "실제 Mongo
없이 pytest만으로 검증한다"는 이 저장소의 핵심 설계 원칙(`docs/testing.md` "mongomock 기반
fixture" 절)이 깨진다. 대신 원자성이 실제로 필요한 지점만 좁혀서 보장한다 — 원문 버전 전환은
`RawRepository`의 낙관적 동시성 제어(`_claim_version_transition()`)가 맡고, raw→common upsert는
`crawl_runner.py`의 `store_collector_result()`가 순차 실행한다(한 소스가 실패해도 나머지 소스는
계속 처리 — 소스 하나 실패가 전체를 막지 않는다는 원칙). 이 선택의 관측 가능한 결과는 "raw는
저장됐는데 common 쓰기가 실패한 문서"가 남을 수 있다는 것이고, 그런 문서는 다음 수집에서 같은
raw를 다시 정규화해 복구된다.

## 공고 탐색 분류

`main_category`는 대표 대분류 하나, `sub_categories`는 그 안에서 일치하는 중분류 코드 배열이다.
대분류 6개와 중분류 51개의 코드·한글 이름과 규칙은 [탐색 분류 모듈](../src/core/services/collection/taxonomy.py)이 관리한다.
수집 시 원본 목록 구분과 분야, 제목, 경력 조건 등을 사용한다. 학비 보조, 아이디어톤, 채용 행사처럼
제목에서 목적이 분명하면 수집 목록과 다른 대분류에 배정할 수 있다. 일반복지와 청년복지를 구분하며
체험단과 글쓰기 공고에는 독립된 중분류를 부여한다. 기존 `category`와 AI 정제 결과는
그대로 유지한다. 대분류 미확정은 null, 중분류 근거가 없으면 빈 배열로 반환한다.

- `GET /categories`는 공개 목록의 기본 조건으로 집계하며, 공고가 없는 분류도 0건으로 반환한다.
  마감 공고도 포함한다. 중분류가 없거나 여러 개인 공고가 있어 하위 건수 합계는 상위 건수와 다를 수 있다.
- `GET /activities`와 `GET /activities/search`에서 `main_category=CONTEST&sub_categories=CONTEST_IDEA&sub_categories=CONTEST_DESIGN`은
  공모전 중 아이디어 또는 디자인에 해당하는 공고를 찾는다. 다른 필터와는 모두 함께 만족해야 한다.
- 기존 공고는 재수집 또는 분류 보충 전까지 새 필터·집계에서 빠진다.
  `python scripts/backfill_categories.py`로 전체 원장의 분포와 변경 예정 건수를 확인한다.
  `--limit 500`은 앞 500건만 확인한다. `--apply`를 붙이면 바뀐 탐색 분류와 관련 근거만 저장하고 수집 시각을 유지한다.
  동시 변경으로 건너뛴 건은 `conflict`에 집계되며 다시 실행하면 된다.
  전체 원장에는 비공개·병합 공고도 있으므로 공개 건수와 다를 수 있다.

### 중분류 보충과 소스별 분포

집계의 `sources`에는 소스별 전체 건수(`total`), 규칙 일치(`rule`), 이전 AI 판정 재사용(`cached`),
신규 AI 판정(`ai`), 중분류 미확정(`without_sub`)이 나온다. 0인 항목은 생략한다.

기본 AI 호출 수는 0이다. `--ai-limit 3`을 추가하면 대분류가 있고 중분류가 비어 있는 공고에
최대 세 번 호출한다. **미리보기에서도 비용이 발생할 수 있다.** 제목과 요약에서 URL·연락처 패턴을
가리고 앞 1,800자까지 보낸다. [검증 규칙](../src/core/services/refinement/category_fallback.py)은
중분류 하나와 모델 신뢰도 0.85 이상, 원문에 있는 4~180자 인용을 요구한다. 인용에 해당
중분류의 규칙과 일치하는 표현이 있어야 한다. 직접 일치하지 않을 때는
[동의어 및 의미 검증](../src/core/services/refinement/category_meaning.py)을 적용한다.
이 경로는 기존 대분류 안에서 신뢰도 0.90 이상이며 동의어나 주제와 행위 조합이 인용에
있어야 통과한다. 해당 근거 유형을 `_category_ai.match_method`에 `synonym` 또는 `purpose`로 남긴다.
대분류 충돌과 신뢰도 미달은 각각 `meaning_parent`와 `meaning_confidence`로 집계한다.
연속 공백이나 줄바꿈 차이는 원문 구절로 복원한다.
행사 운영 인력 모집은 행사 참여로 인정하지 않는다. 미확정 응답은 원문이나 응답 내용을 남기지 않고
`ai_rejected_` 접두사로 사유별 건수만 집계한다. 이 밖의 사유는 기권, 코드 오류, 신뢰도, 인용 길이,
인용 불일치, 행사 인력 모집, 키워드 불일치다. 중분류 코드에서 대분류를 결정하므로 규칙 단계의
대분류도 바뀔 수 있다. 인용 일치만으로 대상이나 목적의 정확성이 보장되지는 않는다. 원문에서 근거를 다시 찾은 경우 `_category_ai.evidence_source`가 `source_recheck`이며 재사용 시에도 유지한다. 공급자 오류가
나면 추가 호출을 중단하되 규칙 처리는 계속한다. 종료 코드는 1이며 `ai_errors`와 가능한 경우
`ai_error_status`로 확인한다. 이미 저장한 결과를 되돌리지는 않는다.

내부 필드 `_category_ai`는 코드·인용·신뢰도·입력 해시를 저장한다. 재수집 시 규칙이 우선이며
규칙 단계의 대분류와 전송 대상 텍스트가 같을 때만 이전 판정을 현재 기준으로 다시 검증한다. 공개 응답에는 근거를 싣지 않는다.

## 검색 인덱스 — 별도 검색 엔진 없이 MongoDB 네이티브 인덱스로 구현

"색인 문서 스키마 / 인덱서 워커 / 재색인 명령"이라는 구성은 보통 별도
검색 인프라(Elasticsearch, Algolia 등)를 전제로 한 용어다. 이 저장소에는 그런 별도 인프라가
**없다** — 무료 티어만으로 운영한다는 기준(`docs/deployment-gcp.md` "왜 이 조합인가 (GCP
Compute Engine e2-micro + OS cron)", `docs/secrets-and-config.md` "팀 공유 MongoDB: Atlas 무료
클러스터(M0)") 아래, 검색 "인덱스"를
`common_activities` 위의 **MongoDB 네이티브 인덱스**(`$text` 텍스트 인덱스 + 일반 필드 인덱스)로
직접 구현했다. Atlas M0는 `$text` 인덱스와 일반 인덱스를 그대로 지원하므로 추가 비용이 없다.

### 인덱스 목록(텍스트 색인 + 필터 필드) — `src/infra/db.py`의 `_ensure_search_indexes()`

`ensure_indexes()`가 앱 기동/`run_collectors.py` 실행마다 호출하는 기존 흐름에 그대로 얹었다
(별도 부트스트랩 불필요):

| 인덱스 | 필드 | 용도 |
|---|---|---|
| `idx_text_search` | `title`/`organization.name`/`summary` (복합 텍스트 인덱스, weights 10/5/1) | 제목·기관·본문 요약 텍스트 색인 — 필드와 가중치는 표에 다시 적었을 뿐이고 **값의 출처는 `src/core/types/persistence/keyword_search.py`**(아래 설명) |
| `idx_main_category` | `main_category` | 탐색 대분류 |
| `idx_sub_categories` | `sub_categories` | 중분류 배열 |
| `idx_category` | `category` | 카테고리 필터 |
| `idx_regions` | `regions`(배열) | 지역 필터 — 스칼라 값으로 쿼리하면 Mongo가 배열 포함 여부로 자동 해석 |
| `idx_period_status` | `period_status` | 날짜(기간 상태) 필터 |
| `idx_period_range` | `period_start`+`period_end` | 날짜 범위 필터(`deadline_before`/`deadline_after`가 쓴다) |
| `idx_publish_status` | `publish_status` | 검색은 항상 이 필드로 먼저 걸러지므로(아래 "삭제·취소·비노출 변경도 색인에 동일 반영" 절) |

**키워드 검색 대상 필드 목록의 단일 출처는 `src/core/types/persistence/keyword_search.py`다** —
`KEYWORD_SEARCH_FIELD_WEIGHTS`(필드→가중치)와 거기서 파생되는 `KEYWORD_SEARCH_FIELDS`(선언 순서
그대로의 필드 목록) 두 상수가 전부다. 위 `idx_text_search` 인덱스 정의(`src/infra/db.py`)와
아래 정규식 폴백 쿼리(`src/infra/repositories/activity_query_builder.py`의 `build_regex_query()`)가
**둘 다 이 상수를 읽는다** — 양쪽이 각자 필드를 하드코딩하면 "인덱스는 세 필드를 색인하는데 폴백은
두 필드만 본다" 같은 조용한 불일치가 생기기 때문이다(어긋남을 막는 회귀 테스트는
`tests/unit/test_search_indexing.py`). 가중치는 `$text` 관련도 점수(textScore) 계산에만 쓰이고,
관련도 개념이 없는 정규식 폴백은 필드 목록만 쓴다.

텍스트 인덱스는 컬렉션당 하나만 허용되므로 세 필드를 하나의 복합 인덱스로 묶었다.
`default_language="none"`을 쓴 이유: MongoDB의 언어별 스테밍/불용어 목록에 한국어가 없어(지원되지
않는 language 문자열은 인덱스 생성 자체가 에러) "none"으로 스테밍 없이 공백/구두점 기준 토큰화만
쓰게 했다 — 형태소 분석 수준의 한국어 검색은 아니지만 이 규모(수천 건)에서는 충분하다.

### 키워드+필터 검색 — 별도 검색 컴포넌트 없이 `find_many()` 경로 확장

**기간 상태는 읽는 날 기준으로 다시 판정한다**(`src/core/services/activity_period.py`). 마감된 공고는 사이트
목록에서 사라져 다시 수집되지 않으므로 저장된 `period_status`는 "진행 중"으로 남는다. 목록·검색의 필터,
API 응답, 지표가 모두 `period_end`가 지난 공고를 `expired`로 다룬다. 저장값을 고쳐 쓰지 않는 것은 문서가
바뀌면 검색 색인이 그 공고를 다시 처리하기 때문이다.

`ActivityRepository.find_many()`/`find_many_typed()`는 `source`/`category`/`period_status`/
`publish_status` 필터에 더해 `region`(필터)과 `keyword`(텍스트 검색)를 받는다. 필터 조건 조립은
`src/infra/repositories/activity_query_builder.py`의 `build_filter_query()`가 전담한다 — 목록 조회,
키워드 검색, 커서 검색 세 경로가 같은 필터 로직을 공유해 조건이 갈리지 않게 하기 위함이다. 이
모듈은 쿼리 dict만 만들고 DB에 접근하지 않아 쿼리 조립 규칙만 단독으로 테스트할 수 있다.

실제 조회 실행은 `src/infra/repositories/activity_search_repository.py`의
`ActivitySearchRepository`가 맡고, `ActivityRepository`가 거기에 위임한다 — **호출자가 보는
메서드 이름·시그니처는 그대로다.**

`keyword`가 주어지면 `ActivitySearchRepository._find_many_with_keyword()`가
`build_text_query()`로 만든 `$text` 쿼리를 시도한다 — 성공하면 관련도 점수(`textScore`)로 정렬해
반환한다. `$text`가 실패하면(텍스트 인덱스가 아직 없는 실제 Mongo, 또는 이 저장소의 테스트가 전부
쓰는 `mongomock` — 4.3.0 시점 `$text` 연산자 미지원, `docs/testing.md` 참고) `build_regex_query()`
기반 경로로 자동 전환해 **같은 필드 집합**(위 `keyword_search.py` 단일 출처)에 대해 대소문자 무시
부분 일치(`$regex`)로 폴백한다. 이 폴백 때문에 `mongomock`으로도 "키워드 검색이 기대한 문서를
반환하는지"를 실제 Mongo 없이 그대로 검증할 수 있다(`tests/unit/test_search_indexing.py`) —
위 필수 필드 절의 `collMod` validator를 mongomock에서 잡아넘기는 것과 같은 방어적 패턴이다.

```python
# src/infra/repositories/activity_repository.py 발췌 — 진입점은 그대로, 실행만 위임한다
def find_many(
    self,
    *,
    source=None,
    category=None,
    period_status=None,
    region=None,
    keyword=None,
    publish_status=None,
    include_merged=False,
    include_unpublished=False,
    skip=0,
    limit=50,
):
    ...
    # ActivitySearchRepository.find_many()로 위임.
    # keyword가 있으면 그 안에서 _find_many_with_keyword()로, 없으면 기존 경로 그대로.
```

### 삭제·취소·비노출 변경도 색인에 동일 반영 — "인덱서"가 따로 필요 없는 이유

검색은 항상 `find_many()`와 같은 `publish_status` 기본 노출 규칙(PUBLISHED 또는 필드 자체가
없는 레거시 문서만)을 통과한 문서만 대상으로 한다. `ActivityRepository.apply_publish_status()`
(정제 배치 — 구현은 `src/infra/repositories/activity_refinement_writer.py`의
`ActivityRefinementWriter`)/`set_publish_status()`(관리자 수동 지정)/`delete_by_id()`가 `common_activities`에
쓰는 순간, **같은 컬렉션의 인덱스가 곧바로 그 변경을 반영한다** — MongoDB의 인덱스는 별도
동기화 배치 없이 쓰기와 동시에 갱신되는 것이 기본 동작이기 때문이다. 그래서 "색인을 갱신하는
워커"를 따로 만들지 않았다 — 검색 인덱스가 `common_activities`와 별개 저장소/컬렉션이 아니라
그 컬렉션 자체의 속성이므로, 쓰기 경로와 색인 갱신 경로가 애초에 하나다.

### 이 설계가 보장하는 것

- **DB와 검색 인덱스의 공개 문서 수가 항상 일치한다**: 인덱스가 별도 저장소가 아니라 같은 컬렉션이므로
  이 조건은 설계상 항상 참이다(불일치가 발생할 여지 자체가 없음 — 두 "저장소"가 사실 하나).
- **공고 변경 후 색인 갱신 지연이 사실상 0이다**: 쓰기와 색인 갱신이 동기적으로 같은 연산이므로
  실질 지연은 0에 가깝다.
  `tests/unit/test_search_indexing.py`의 `test_index_staleness_is_effectively_zero_*` 테스트가
  "쓰기 직후 바로 조회하면 반영돼 있다"를 회귀 검증한다.

### "색인 실패 시 재처리 큐에 넣는다"가 이 설계에서 해당 사항 없는 이유

이런 조항은 "DB 쓰기"와 "색인 쓰기"가 서로 다른 두 시스템에 대한 두 번의 쓰기이고
그중 하나만 실패할 수 있다는 전제(전형적인 별도 검색 엔진 아키텍처의 실패 모드)를 깔고 있다.
이 저장소는 인덱스가 `common_activities`와 같은 컬렉션의 속성이라 "DB 쓰기는 성공했는데 색인
쓰기만 실패하는" 상황 자체가 구조적으로 존재하지 않는다(하나의 MongoDB 쓰기 연산이 문서와
인덱스를 함께 갱신한다 — 실패하면 문서 자체도 갱신되지 않는다). 따라서 재처리 큐를 별도로
구현하지 않았다 — 존재할 수 없는 실패 모드를 위한 큐를 만드는 대신, 이 판단 근거를 여기에
명시적으로 남긴다. (키워드 검색 쿼리 시점의 `$text` 실패는 "색인 갱신 실패"가 아니라 "이번
조회가 어떤 쿼리 경로를 탈지"의 문제이므로 위 정규식 폴백으로 충분하다 — 데이터가 유실되거나
색인에서 누락되는 게 아니라 매 조회마다 항상 최신 데이터를 정확히 반환한다.)

### 재색인 명령 — `scripts/reindex_search.py`

`ensure_indexes()`가 이미 앱 기동/`run_collectors.py`마다 자동으로 인덱스를 보장하므로 평상시엔
필요 없다. 최초 배포 시 인덱스를 미리 만들어두거나, 운영 중 인덱스가 실수로 삭제된 경우(또는
정의 자체가 바뀌어 재생성이 필요한 경우) 앱/크롤러를 띄우지 않고 인덱스 상태만 즉시
확인·재생성하는 독립 CLI다.

### 의미 검색(임베딩)을 위한 예약 필드

이 저장소의 검색은 전부 위의 MongoDB 네이티브 텍스트 인덱스 기반이고, 의미 검색용 임베딩은
만들지 않는다 — 그 이유와 해소 조건은 [`limitations.md`](./limitations.md)가 소유한다.

스키마 쪽에는 자리만 잡아 뒀다. `CommonActivity.embedding: list[float] | None = None`
(`src/core/types/persistence/common_activity.py`)과 `ActivityRead.embedding`
(`src/api/schemas/activity.py`)은 기본값이 `None`이라 기존 문서·API 응답의 하위호환을 깨지 않으며,
나중에 임베딩 생성을 시작하면 이 필드를 채우는 배치만 추가하면 된다. 벡터 인덱스를 붙일 때도 같은
필드를 가리키면 된다.

## 공개 검색·상세 API — 새 커서 검색 엔드포인트 + 기존 상세 API 재사용

공개 검색 API는 위 검색 인덱스 절의 `ActivityRepository.find_many()`(`region`/`keyword` 필터·검색)
위에 **API 계약**(커서 페이지네이션, 정렬 기준, 오류 표준화)을 얹은 것이다.

### `GET /activities/search` — `GET /activities`와 별개의 엔드포인트

"검색·필터 조회"는 API 표면에 두 갈래로 존재한다 — 관리자용 CRUD인 오프셋 방식 `/activities`
(`page`/`page_size`)와, 공개 소비자(웹 화면·AI Agent)용 커서 방식 `/activities/search`다.

**둘을 하나로 합치지 않는 이유**: 커서 페이지네이션은 아래 "커서 설계" 절의 이유로 공개 조회에
필수인데, `/activities`를 커서로 전환하면 쿼리 파라미터 자체가 바뀌어 이미 코드젠으로 이 계약을
소비 중인 FE SDK(`docs/sdk.md`)가 즉시 깨진다. 두 페이지네이션 방식을 유지보수하는 비용이,
배포된 소비자를 깨는 비용보다 작다고 보고 표면을 둘로 둔다.

### 커서 설계 — `last_seen_at`이 아니라 불변 `_id`를 정렬/커서 키로 고정

`ActivityRepository.find_many_cursor()`(실제 구현은
`src/infra/repositories/activity_search_repository.py`의 `ActivitySearchRepository.find_many_cursor()`,
진입점 시그니처는 그대로)가
`_id`(Mongo ObjectId) 내림차순 정렬 + `_id < cursor` 조건으로 다음 페이지를 가져온다. `_id`를
고른 이유:

- `last_seen_at`은 재수집(하루 2회)마다 갱신되는 값이라 정렬 키로 쓰면 순회 도중 문서의 상대
  순서가 바뀔 수 있다 — 커서 페이지네이션은 정렬 키가 순회 내내 안 바뀐다는 전제에 의존하므로
  부적합하다.
- `_id`는 문서 생성 시 한 번 정해지면 절대 안 바뀌고, ObjectId는 타임스탬프 기반이라 새로
  삽입되는 문서는 항상 기존 문서보다 큰 값을 받는다(단조 증가).

이 성질로부터 "페이지 이동 중 동일 ID 중복·누락이 없다"가 증명된다:

- 이미 반환한 구간(`_id >= 마지막으로 받은 cursor`)에는 순회 도중 새 문서가 끼어들 수 없다
  (새 문서의 `_id`는 항상 더 크므로 아직 반환 안 한 구간에만 나타난다) → **중복 없음**.
- 아직 반환 안 한 구간에 새 문서가 생겨도 자기 `_id` 순서에 맞는 페이지에서 정확히 한 번만
  나타난다 → **누락 없음**.
- 이미 반환된 문서가 순회 도중 삭제돼도 그 문서의 자리만 비고, 절대 키(`_id`) 비교라 다른
  문서의 순서·페이지 경계에는 영향이 없다.

오프셋 페이지네이션(`skip`/`limit`)이 정확히 이 지점에서 깨진다 — `skip`이 "몇 번째부터"라는
**상대** 위치라서, 그 앞에 문서가 삽입/삭제되면 같이 밀려 중복·누락이 생긴다. `/activities`가
계속 오프셋을 쓰는 이유(위 "`GET /activities/search`" 절)와 `/activities/search`가 별도 조회
메서드를 쓰는 이유가 여기서 만난다.

`keyword`가 있어도 정렬은 관련도(textScore)가 아니라 `_id`를 그대로 쓴다 — 검색어별 관련도
점수는 매 요청마다 달라지는 값이라 안정적인 커서 키가 될 수 없기 때문이다(관련도 정렬이 필요한
"첫 페이지만" 보는 용도라면 기존 `find_many(keyword=...)`의 오프셋 경로를 쓴다 — 두 API가 서로
다른 사용 목적을 갖도록 의도적으로 나눴다). `keyword`의 `$text`/정규식 폴백 로직 자체는 위
키워드 검색 절의 것을 그대로 재사용한다(`ActivitySearchRepository._apply_keyword_clause()`가
`_find_many_with_keyword()`와 같은 방어적 패턴을 쓰되 textScore 프로젝션만 뺐고, 쿼리 dict는
양쪽 다 `activity_query_builder.py`의 `build_text_query()`/`build_regex_query()`가 만든다).

### 새 필터 — `deadline_before`/`deadline_after`, `eligibility`

- **`deadline_before`/`deadline_after`**: 정규화가 이미 채워둔 `period_end`(ISO 날짜 문자열
  `YYYY-MM-DD`)를 그대로 재사용한다 — ISO 8601 날짜 형식은 사전순 비교가 곧 날짜순 비교와
  같으므로 별도 파싱 없이 `$lte`/`$gte`로 비교한다 — 이 필터를 위한 별도 필드는 두지 않는다.
  조건 조립은
  `activity_query_builder.py`의 `build_deadline_clause()`.
- **`eligibility`**: 정제 단계가 만든 `eligibility_rule.groups[].conditions[].field`(값:
  `age`/`region`/`education`/`employment`/`income`/`date`, `docs/data-refinement.md` 참고) 중 하나를
  받아, 그 필드 유형의 구조화 조건을 **가진** 공고만 걸러낸다(조회 경로는
  `activity_query_builder.py`의 `ELIGIBILITY_FIELD_PATH =
  "eligibility_rule.groups.conditions.field"` — Mongo가 중첩 배열을 점 표기로 자동 평탄화해
  매칭). **범위를 의도적으로 좁혔다**: "이 사용자가 이 조건을 실제로 만족하는지" 판정(나이/지역
  값 평가)은 별도의 자격조건 판정 엔진이 할 일이고 이 API의 범위 밖이다 — 이 엔드포인트는
  "필터"이지 "판정"이 아니다.

### 상세 API(`GET /activities/{activity_id}`)가 돌려주는 것

`ActivityRead` 하나로 정규화값·출처·갱신 시각·근거가 모두 나간다 — 이 엔드포인트 전용 필드는
따로 두지 않는다:

| 무엇 | 필드 |
|---|---|
| 정규화값 | `title`/`category`/`period_status`/`regions`/`benefits`/`eligibility_rule` 등(정제 필드, `docs/data-refinement.md`) |
| 출처 | `source`/`source_native_id`/`detail_url`/`also_available_on`(위 교차 출처 병합 절) |
| 갱신 시각 | `last_seen_at`/`first_collected_at` |
| 근거 | `organization.evidence`/`application.evidence`/`benefits[].evidence`/`eligibility_rule` 각 조건의 `evidence`(전부 정제 단계가 원문에서 인용한 근거 문장) |

404는 `ActivityNotFoundError`, `GET /activities/search`의 잘못된 `cursor`는
`InvalidCursorError`가 낸다 — 이 엔드포인트를 위한 전용 예외 타입은 따로 두지 않는다. 두 경우
모두 라우터는 예외를 잡지 않고 그대로 전파시키고, 중앙 핸들러가 RFC 9457 Problem Details
(`ProblemDetail`) 바디로 바꾼다. 라우터에서 `HTTPException`을 직접 raise하는 것은 이 저장소의
하드 규칙이 금지한다(`scripts/check_router_schema_separation.py`의 `http_exception` 규칙).
예외별 상태코드·에러코드의 단일 진실은 [`exceptions.md`](./exceptions.md)이고, 그 예외가 응답이
되는 경로는 [`error-handling-and-logging.md`](./error-handling-and-logging.md) §2-1이 소유한다.

### 검증 방식

- **API 계약 테스트**: `tests/api/test_activity_search.py`가 응답 스키마
  (`items`/`next_cursor`, 핵심 필드 존재), 필터별 동작(`query`/`category`/`region`/
  `deadline_before`/`deadline_after`/`eligibility`), 기본 노출 규칙(REVIEW_REQUIRED/HIDDEN/삭제
  제외), 404/400 표준 오류 바디를 전부 검증한다.
- **페이지 이동 중 동일 ID 중복·누락 없음**: 같은 파일의
  `test_cursor_pagination_has_no_duplicate_or_missing_ids_across_pages`(정적 순회) +
  `test_cursor_pagination_survives_inserts_between_page_fetches`/
  `test_cursor_pagination_survives_deletes_between_page_fetches`(순회 도중 삽입/삭제)가 이미
  반환한 id 집합에 중복·누락이 없음을 실제로 재현·검증한다(위 "커서 설계" 절의 근거를 코드로
  증명).

## 드라이버 선택: pymongo(동기) — 왜 motor(비동기)가 아닌가

collector 계층이 전부 동기 코드(httpx 동기 호출)이고, 데모 단계 트래픽 규모에서 async 도입 이득이
크지 않다고 판단해 **pymongo(동기)**로 확정했다. FastAPI는 동기 엔드포인트를 자동으로
threadpool에서 실행하므로 이벤트 루프를 막지 않는다. 트래픽이 늘어 async 전환이 필요해지면
`src/infra/db.py` 한 파일만 motor로 교체하면 된다 — 다른 레이어는 `get_db()` 인터페이스만
알고 있어 교체 영향이 이 파일 안에 갇힌다(`layer-responsibilities.md` 참고).

## 인덱스 생성 시점 · MongoDB가 아직 안 떠 있을 때

앱(`src/api/main.py`)의 `lifespan` 시작 시 `ensure_indexes()`를 1회 호출한다. `scripts/run_collectors.py`도
독립 실행 시 자체적으로 `ensure_indexes()`를 호출한다(API 서버가 먼저 안 떠 있어도 인덱스가 보장됨).

**MongoDB가 아직 기동되지 않은 상태에서 API 서버를 먼저 띄워도 서버 자체는 정상 기동한다** —
`ensure_indexes()` 실패를 `lifespan`이 잡아 경고 로그만 남기고 계속 진행한다(`/health`는 200,
DB가 필요한 `/activities`만 500으로 응답). `pymongo`의 기본 서버 선택 타임아웃(30초)도
`MONGODB_SERVER_SELECTION_TIMEOUT_MS`(기본 5000ms, `.env.example` 참고)로 줄여, DB 요청이 실패할 때
30초씩 멈춘 것처럼 보이지 않고 빠르게 에러를 반환하게 했다. 이 값은 API 경로에만 쓴다. 배치(`get_batch_db()`)는
기다릴 사용자가 없으므로 `MONGODB_BATCH_SERVER_SELECTION_TIMEOUT_MS`(기본 30000ms)를 쓴다 — 5초 제한을
배치에 함께 쓰던 때에는 첫 응답이 조금만 늦어도 그 소스의 회차를 통째로 잃었다. 자세한 예외/로깅 처리는
[`error-handling-and-logging.md`](./error-handling-and-logging.md)를 본다.

## 검색 변경 outbox — search_sync_events

문서 계약은 `src/core/types/persistence/search_sync_event.py`, 접근은
`src/infra/repositories/search_event_repository.py`가 소유한다. `_id=detail_id`인 작업은
`detail_id`, `fingerprint`, `revision`, `kind=event`를 저장한다. fingerprint는 공고 내용 서명과
원문 content_hash의 조합이며 삭제는 `deleted`다. `_id=__revision__`인 카운터 문서는 전역
`revision`만 갖는다. `_id` 기본 인덱스와 `idx_search_revision` 인덱스를 사용한다.

활성화된 원장 쓰기는 공고 변경·카운터 증가·최신 작업 교체를 같은 트랜잭션에서 수행한다.
동일 내용은 새 순번을 만들지 않고, 같은 공고의 여러 변경은 최신 작업으로 합친다. 소비자는
순번 이후 작업을 읽기만 하며 수신 커서와 완료 상태는 PostgreSQL에 둔다. 임의로 카운터/작업
컬렉션을 초기화하면 기존 소비 커서와 불일치하므로 삭제하지 않는다. 실행 정책은
[AI 검색 문서](./ai-search.md)의 크롤링 연동 증분 색인을 따른다.

## 개인 작업공간 컬렉션

`user_workspaces`는 `_id`에 계정 식별자를 저장하고 `revision`, `data`, `updated_at`을 갖는다.

추천 행동은 같은 문서의 `rows`에 저장하고 `fitVersion`으로 동시 쓰기를 검사한다. `savedAt`과 `plannedAt`은 작업공간 목록에 남아 있는 공고의 최초 등록 시각을 담는다.

`recommendation_daily_counts`는 한국 날짜를 `_id`로 쓰고 전체와 `bands` 하위 구간의 `viewed`, `clicked`, `saved`를 한 번의 증가 연산으로 누적한다. 계정 및 공고 식별자는 저장하지 않는다.

기본 `_id` 고유 인덱스로 계정마다 한 문서만 유지한다. `data`는 `savedIds`, `applyPlanIds`,
`conversations`로 구성된다. 읽기와 교체는 항상 인증된 계정의 `_id`로 제한하고, 교체 필터에
revision을 함께 넣어 오래된 전체 데이터가 새 변경을 덮어쓰지 못하게 한다. 공개 검색·임베딩
색인에는 포함하지 않는다. HTTP 계약과 한도는 [계정·인증](./accounts-and-auth.md)이 소유한다.

탈퇴한 작업공간에는 개인 내용 없이 무작위 내부 식별자 `_id`와 `deleted: true`만 남는다.
이 표식은 삭제 전에 시작한 쓰기가 뒤늦게 도착해 개인 데이터를 복구하는 것을 막는다.
닫힌 작업공간의 읽기는 빈 값이며, 최초 삽입과 revision 교체 모두 거절한다.

## 검색 실행 이벤트 — search_trace_events

진단 기록은 요청 하나당 여러 이벤트 문서로 저장한다. `request_id`·`sequence` 고유 복합 인덱스는
동일 이벤트의 중복 저장을 막고 순서를 복원한다. `message_id` 인덱스는 채팅 메시지로 조회할 때
사용한다. `conversation_id`·`message_id`는 클라이언트가 보낸 연결 표식이고 접근 권한이 아니다.
`stage`·`status`·`at`·`elapsed_ms`·`data`에는 단계별 관측값을 담는다. 데이터 계약은
`src/core/types/ai_search.py`의 `SearchTraceEvent`가 소유한다.

`expires_at` TTL 인덱스는 `collection_record_retention_days` 이후 자동 정리한다(기본 30일).
저장 이벤트마다 `$setOnInsert`를 사용하므로 재시도로 보관 기한이 늘어나지 않는다.
한 요청의 이벤트는 요청이 끝날 때 한 번의 묶음 쓰기로 저장하며, 실패로 끝난 요청도 같다. TTL 삭제는 즉시 실행을
보장하지 않는다. 동작과 조회 명령은 [AI 검색](ai-search.md)의 오류 원인 추적 절을 따른다.

## 수집 원문 표시 모델

`CommonActivity.collected_content`는 AI 정제와 독립적인 선택 필드다. 기존 문서는 값이 없을 수 있다.
`description`에는 수집된 본문을, `facts`에는 공개 가능한 원문 조건을 `{key, label, value}`로
담는다. 같은 객체의 `activity_regions`는 활동·근무·공급 장소의 시도 코드 배열이며 전국은
`NATIONWIDE`, 미상·상충은 빈 배열로 응답한다. `activity_mode`는 `ONLINE`, `OFFLINE`,
`HYBRID` 중 하나이며 미상·상충은 `null`로 응답한다. 원장에는 확인된 키만 저장한다.
최상위 `regions`와 거주 자격은 변경하지 않는다. API `ActivityRead`와 저장 DTO는
같은 구조이며, 중첩 DTO 복원은 `activity_dto_mapper.py`가 맡는다. 수집 매핑과 기존 데이터 보충은
[수집 연동 표준](./collector-integration.md)의 절차를 따른다.

## 포스터 인식 저장소

`poster_ocr`는 이미지 바이트의 SHA-256을 `_id`로 쓰고, 처리 중에는 `until`로 3분간
중복 요청을 제한한다. 완료하면 `text`에 인식 결과를 저장한다. 같은 컬렉션의
`budget-YYYY-MM` 문서는 한국 시간 월별 시도 횟수 `used`를 호출 전에 원자적으로 올린다.
실패한 호출도 포함한다. 일반 요청은 같은 갱신에서 `standard_used`도 올린다. 이 키가 없던 월 문서는 기존 `used`로 초기화한다. [우선 배정과 원문 처리](collector-integration.md)는 수집 연동 표준을 따른다.

## 원문 접근 상태

`common_activities.source_check`는 최근 점검 시각 `at`(Unix 초)와 판정 `signal`을 담는다.
`source_unavailable`이 참인 동안 기본 목록과 검색에서 제외하고 상세 조회는 404로 응답한다.
미공개 포함 조회로 원본 기록을 확인할 수 있다. 점검 기록은 검색 문서 버전에서 제외하고
노출 변경은 검색 이벤트와 같은 트랜잭션에 기록한다. 수집 시각이나 직전 판정이 달라졌으면
오래된 점검은 적용하지 않는다. [판정 절차](collector-integration.md)를 참고한다.

## 공개 공고 캐시

`cache_versions`의 `_id=public-activities` 문서가 Redis의 활성 버전을 가리킨다.
캐시 적중 시에도 이 문서 한 건을 읽는다. Redis에 연결할 수 없으면 기존 집계와 목록 쿼리를 수행한다.
새 버전에 `/categories`와 `/activities` 첫 페이지(전체 1·20·100건, 대분류별 20·100건, 공모전·정부 정책·대외활동·채용 추천용 각 25건)를 준비하고
응답 모델과 키 존재 여부를 검증한다. 준비 전에 읽은 버전과 같을 때만 활성 버전을 교체한다.
수동 등록·수정, 삭제, 공개 상태 변경, 병합·해제 시 버전을 바꿔 이전 키를 사용하지 않는다.
이전 데이터는 만료 또는 메모리 한도에 따른 퇴출로 제거된다.

공개 목록 키는 출처·분류·대분류·중분류 집합·기간 상태·시작 위치·페이지 크기를 구분한다.
다른 조합은 첫 요청에서 채운다. 기간 필터 또는 두 번째 이후 페이지는 1시간, 그 외 중분류
필터는 6시간, 나머지 목록과 분류 건수는 24시간 보관한다. 비공개·병합 포함 조회,
검토 목록과 상세는 공유하지 않는다. 갱신은 [Airflow 운영](./airflow-operations.md)을 따른다.

공개 커서 검색은 전체·대분류별 기본 첫 페이지를 사전 생성한다. 검색어 또는 커서가 있으면 15분, 그 외에는 24시간 보관한다.
탐색 카드의 선택 인자 `keyword`는 제목·기관·요약에서 대소문자를 구분하지 않는 부분 일치로 검색한다. 검색어가 있는 페이지는 15분간 보관한다.
검색 키는 검색어와 필터, 페이지 조건 및 한국 날짜를 함께 해시한다.
`/activities/calendar`는 추천용 네 분야별 25건을 모아 둔 공개 캐시에서 목록만 반환한다. 개인화 점수는 포함하지 않는다.

### 홈과 탐색 카드

`/activities/home`은 최근 확인 순 100건과 한국 시간 오늘 처음 수집한 20건, 각각의 전체 건수를
한 번에 반환한다. `/activities/browse`는 기본 20건 단위로 마감 공고를 제외하고 대분류와
중분류를 적용한 뒤 정렬한다. 시각이 같으면 문서 ID 내림차순으로 순서를 고정한다.
`today_only=true`는 오늘 신규만 최초 수집 시각 순으로 반환한다. 홈과 같은 마감 포함 조건은
`include_expired=true`로 지정한다. 카드 조회는 본문을 제외하고 요약을 최대 141자로 제한한다.
홈과 탐색 전체·대분류별 첫 페이지를 기존 캐시와 함께 준비한다. 키에 한국 날짜를 포함하므로
자정이 지나면 전날 결과를 다시 쓰지 않는다.
