# MongoDB 스키마 표준 — raw 컬렉션 vs 통합 common 컬렉션

> 버전: 1.1 · 최종 갱신: 2026-09-18
> 역할/범위: MongoDB에 데이터를 어떤 컬렉션 구조로 나눠 저장하는지, 중복을 어떤 키로 막는지,
> 그 위에 어떤 인덱스·검색 경로를 두는지를 정의한다. 이 스키마를 실제로 채우는 코드(정규화 매핑)는
> [`collector-integration.md`](./collector-integration.md), 이 데이터를 읽는 API는
> [`layer-responsibilities.md`](./layer-responsibilities.md)를 본다.

## 두 계층으로 나누는 이유

1. **`raw_<source>` 컬렉션** — 사이트별로 하나씩. 각 collector가 반환한 원본 아이템을 필드 손실
   없이 그대로 저장한다. 사이트마다 필드가 제각각이라도(예: bokjiro의 `selection_criteria` vs
   linkareer의 `benefits`) 그대로 둔다.
2. **`common_activities` 컬렉션** — 전체 소스를 통합 조회/처리하기 위한 정규화된 뷰. 공통 필드
   (이름/시간/내용/출처 — 사용자 원 요청)만 담는다.

**두 컬렉션은 절대 하나로 합치지 않는다**(사용자 명시 제약) — raw는 "원본 보존", common은
"조회/필터링 최적화"라는 서로 다른 목적을 갖기 때문이다.

## 중복 방지 키(dedup key)

| 컬렉션 | 유니크 인덱스 | 이유 |
|---|---|---|
| `common_activities` | `(source, source_native_id)` 복합 유니크 | 여러 소스가 같은 필드명을 쓸 수 있으므로 source로 먼저 구분해야 함 |
| `raw_<source>` | `source_native_id` 단일 유니크 | 컬렉션 자체가 이미 source별로 나뉘어 있어 source를 또 묶을 필요 없음 |

`source_native_id`는 **항상 문자열**로 저장한다 — 사이트마다 원본 ID가 숫자(`activity_id: 12345`)
이거나 문자열이어서, 타입 불일치로 인덱스가 어긋나는 걸 막기 위함.

```python
# src/api/core/db.py — 앱 시작 시 1회 인덱스 생성(있으면 no-op)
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
# src/core/services/normalize.py, src/infra/repositories/raw_repository.py 공통 패턴
import hashlib
fallback_id = hashlib.sha1(f"{item.get('title')}|{item.get('detail_url')}".encode("utf-8")).hexdigest()[:16]
```

## RawRepository / ActivityRepository — 둘 다 `src/infra/repositories/`

`RawRepository`(`src/infra/repositories/raw_repository.py`)가 raw 저장을, `ActivityRepository`
(`src/infra/repositories/activity_repository.py`)가 `common_activities` 저장을 전담한다. 메서드
이름 패턴(`upsert_one`/`upsert_many`/`find_many`)을 서로 맞췄다. `scripts/run_collectors.py`는
`RawRepository(db, source).upsert_many(items)`와 `ActivityRepository(db).upsert_many(normalized)`
로 각각 호출한다.

`ActivityRepository`는 **호출자가 보는 단일 진입점**이고, 파일 자체는 얇다 — 쓰기(upsert)와 단건
조회, 공개 상태 수동 지정만 직접 수행하고 나머지는 책임별 컴포넌트에 위임한다:

| 파일 | 책임 |
|---|---|
| `src/infra/repositories/activity_query_builder.py` | 필터·키워드 쿼리 dict 조립(`build_filter_query()`/`build_deadline_clause()`/`build_text_query()`/`build_regex_query()`/`ELIGIBILITY_FIELD_PATH`). DB 접근 없음 |
| `src/infra/repositories/activity_search_repository.py` | `ActivitySearchRepository` — 목록(`find_many()`)·키워드(`_find_many_with_keyword()`)·커서(`find_many_cursor()`) 조회 실행 |
| `src/infra/repositories/activity_dto_mapper.py` | `to_dto()` — 문서(dict) → `CommonActivity` 변환 |
| `src/infra/repositories/activity_refinement_writer.py` | `ActivityRefinementWriter` — 정제 결과 쓰기(`apply_refinement()`/`apply_category()`/`apply_eligibility_rule()`/`apply_refinement_version()`/`apply_publish_status()`) |
| `src/infra/repositories/activity_merge_repository.py` | `ActivityMergeRepository` — 병합/원복 그래프(`merge_documents()`/`unmerge_document()`) |

**이 분해로 호출자가 보는 계약은 전혀 바뀌지 않았다** — 서비스·라우터·정제 배치는 여전히
`ActivityRepository` 인스턴스 하나만 쓰고, 공개 메서드 이름과 시그니처
(`src/core/ports/activity_repository.py`의 Protocol 포함)는 그대로다. 아래 절들이 `find_many()`나
`merge_documents()` 같은 이름을 쓸 때도 호출 방법은 동일하며, 괄호 안의 파일 경로만 실제 구현이
어디 있는지를 가리킨다.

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

    def upsert_one(self, item: dict) -> str: ...   # 반환값: source_native_id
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

# 하위호환 별칭 — 기존 이름을 그대로 import하는 코드도 계속 동작한다
RAW_ID_FIELDS: dict[str, str | None] = {name: spec.native_id_field for name, spec in SOURCE_REGISTRY.items()}
```

신규 collector를 추가할 때 실제로 등록해야 하는 곳은 여전히 3곳(정규화 함수 본문 작성, DTO 작성,
`_NATIVE_ID_FIELDS`)이지만, 그 세 조각이 `SOURCE_REGISTRY`로 자동 조립되므로 "등록은 했는데 다른
곳에서 안 읽힌다"는 종류의 누락은 구조적으로 사라진다(`collector-integration.md` 체크리스트 참고).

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
    policy_status: str    # "PENDING" | "APPROVED" | "REJECTED"
    enabled: bool          # true면 크롤링 대상 — policy_status가 APPROVED일 때만 true로 전환 가능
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
- **실제 수집 게이팅**: `src/core/services/crawl_runner.py`의 `run_source()`/`run_all()`이 collector 실행
  직전에 `SourceConfigRepository.is_enabled(source)`를 확인한다 — **레코드가 아예 없는 소스는
  안전하게 `True`(기존 동작대로 실행)** 로 취급한다. 이 컬렉션을 새로 도입했다고 해서 아직
  `source_configs`로 등록하지 않은 기존 11개 운영 소스의 수집이 갑자기 멈추면 안 되기 때문이다.
  명시적으로 등록됐는데 `enabled=false`인 소스만 건너뛴다(`run_all()`의 응답 `skipped` 목록에
  나타남).
- 인증은 이번에도 붙이지 않는다(`/crawl-jobs`와 동일한 원칙, 데모/내부용).

## 소스별 raw DTO — `src/core/types/persistence/raw/`

각 소스가 `raw_<source>`에 실제로 어떤 필드를 저장하는지는 `src/core/types/persistence/raw/<source>.py`의
dataclass가 코드/타입으로 명시한다(예: `BokjiroRaw`, `AllforyoungRaw`). collector는 여전히 dict를
반환/저장한다(사이트 필드가 늘거나 빠져도 저장이 깨지지 않아야 하는 raw 보존 원칙) — dataclass는
**읽을 때** 쓰는 타입이다.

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
__init__.py`, `SOURCE_REGISTRY`가 그대로 재노출)이 `RAW_ID_FIELDS`와 키 집합이 항상 일치해야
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
(`src/core/services/crawl_runner.py`의 `run_source()`/`run_all()`)를 공유한다 — 수동 트리거와 cron이 서로
다른 저장 로직을 타서 동작이 갈리는 일이 없다. **이 API에는 아직 인증을 붙이지 않았다**
(`/source-configs`와 동일한 데모/내부용 원칙 — 공개 노출 시 인증 도입이 선행되어야 한다).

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

매칭(중복 판정)은 `src/core/services/dedup.py`의 `find_duplicate_candidates()`가 제목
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

`normalize_item()`(`src/core/services/normalize.py`)에 정규화 함수가 등록된 소스만 raw 저장과 별도로
`common_activities`에도 upsert된다. 등록되지 않은 소스는 raw에만 남고 자동 스킵된다. 현재 11개
소스 전부 등록돼 있다(job인 saramin/jobkorea 포함 — `category="job"`). saramin/jobkorea는
judge_period()를 collector 단계에서 호출하지 않고 `start_date`/`deadline` 원본 문자열만 raw에
저장하므로, `normalize_item()`이 그 값을 받아 기간을 판정한다. `common_activities`에는
`period_basis`를 제외한 4개 필드(`period_status`/`period_start`/`period_end`/`raw_period_text`)만
채운다 — 다른 9개 소스도 이 4개만 복사하므로 소스 전체가 같은 필드 집합을 유지한다
(`period_basis`는 raw 컬렉션에만 남는 판정 근거 메모).

## 소스별 raw DTO와 마찬가지로, common_activities도 `CommonActivity` 타입이 유일 진실이다

`src/core/types/persistence/common_activity.py`의 `CommonActivity` dataclass가 `common_activities` 문서
구조의 유일 진실이다 — `src/api/schemas/activity.py`의 pydantic 모델(`ActivityBase` 등)은 이
dataclass를 참조해 API 요청/응답 검증만 담당하고 필드 목록을 독립적으로 정의하지 않는다. 두 정의가
어긋나지 않는지는 `tests/unit/test_common_activity_dto.py`가 필드명 집합 비교로 자동 검증한다
(raw DTO와 `RAW_DTO_MAP`/`RAW_ID_FIELDS`의 관계를 `test_raw_dto_registry.py`가 검증하는 것과 동일한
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
# 그 필드들의 유일한 설명 지점이다(중복 나열하면 한쪽만 갱신되고 어긋나는 사고가 나서 이번에
# 실제로 발견돼 정리함).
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

## `common_activities` 필드 예시

```jsonc
{
  "_id": "ObjectId(...)",
  "opportunity_id": "linkareer:912345",         // f"{source}:{source_native_id}" — 서버가 항상 재계산
  "title": "2026 대학생 아이디어 공모전",     // 활동/공고 이름 (공통 필드 ①)
  "source": "linkareer",                       // 데이터 출처 (공통 필드 ④)
  "source_native_id": "912345",                // 출처 사이트 원본 ID(문자열 고정)
  "category": "contest",                        // 유일 진실은 src/core/services/categorization.py의 CATEGORY_CHOICES(8종)
  "detail_url": "https://www.linkareer.com/activity/912345",
  "summary": "OO대학교",                        // 내용 요약 (공통 필드 ③)
  "period_status": "ongoing",                    // 시간(기간) 판정 결과 (공통 필드 ②)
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
  "content_hash": "sha256:...",                 // 원본 item 전체의 해시(재수집 시 실제 변경 여부 판별용)
  "version": 2,                                  // 이 native_id에 대해 몇 번째로 다른 내용인지
  "raw_id": "bokjiro:WLF00000123:v2",           // f"{source}:{source_native_id}:v{version}" — 이 버전 자체의 고유 ID
  "first_collected_at": "2026-08-24T10:00:00Z", // 이 native_id를 처음 발견한 시각(버전이 바뀌어도 안 바뀜)
  "last_seen_at": "2026-09-04T09:00:00Z"        // 가장 최근 재수집 시각(내용이 같아도 갱신됨)
}
```

## `raw_<source>_versions` — 원문 버전 이력(교체되기 직전 상태만 보존)

재수집한 내용이 직전과 다르면(`content_hash`가 바뀌면), `RawRepository.upsert_one()`이 **교체되기
직전의 상태**를 `raw_<source>_versions` 컬렉션으로 옮겨 보존한 뒤 `raw_<source>`의 `version`을
1 올린다. 내용이 같으면(하루 2회 재수집해도 대부분은 안 바뀐다) 버전은 그대로 두고
`last_seen_at`만 갱신한다 — 매번 동일한 버전을 이력에 쌓지 않기 위함이다.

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

"기회(Opportunity) 하나 · 그 원문(Source) · 그 버전(Version)"이라는 3계층 모델은 이 저장소의 기존
컬렉션 구조에 이미 대응 관계가 있다 — 이름만 다를 뿐 별도 모델을 새로 만들지 않았다:

| 개념 | 이 저장소의 실제 구현 |
|---|---|
| 기회(공통 필드 + 카테고리별 확장) | `common_activities`의 `CommonActivity`(공통 필드) + `organization`/`application`/`benefits`/`eligibility_rule` 등 정제 필드(카테고리별 확장에 대응, `docs/data-refinement.md`) |
| 원문 관계 | `raw_<source>` 컬렉션 — `source_native_id`로 common 문서와 연결(`opportunity_id = f"{source}:{source_native_id}"`) |
| 버전 | `raw_<source>_versions`(원문 버전 이력, 위 절) + `CommonActivity.refinement_version`(정제 결과 버전) |

그 위에서 다음 두 가지를 확인/보강했다:

- **"원문(raw)→대표 공고(common)→버전 관계를 조회할 수 있다"**: 이미 가능했다 —
  `RawRepository.find_by_native_id()`/`find_versions_by_native_id()`(raw + 버전 이력)와
  `ActivityRepository`의 `(source, source_native_id)` upsert(대표 공고)가 같은 `source_native_id`로
  연결돼 있었다. 다만 raw 쪽에서 common 쪽으로 넘어갈 때 쓸 수 있는 명시적 조회 메서드가 없었다 —
  이번에 `ActivityRepository.find_by_opportunity_id()`/`find_by_opportunity_id_typed()`를
  추가해, raw 문서의 `source`+`source_native_id`로 계산한 `opportunity_id`로 바로 대표 공고를
  조회할 수 있게 했다(`_id`가 아니라 이 안정 식별자를 쓰는 이유는 `opportunity_id` 필드 설명
  참고). 전체 체인을 왕복 검증하는 회귀 테스트는
  `tests/unit/test_raw_to_common_traceability.py`.
- **필수 필드가 DB 제약과 일치한다**: 기존에는 필수 필드 검증이 pydantic(API
  요청/응답 계층)에만 있었고, DB 레벨 제약은 dedup용 유니크 인덱스뿐이었다(필수 필드 자체를
  강제하는 제약은 없었음) — 이번에 `src/api/core/db.py`의 `ensure_indexes()`가
  `common_activities`에 MongoDB **JSON Schema validator**(`collMod`)를 걸어 `opportunity_id`/
  `source`/`source_native_id`/`category`/`period_status`/`first_collected_at`/`last_seen_at`/
  `schema_version`/`processing_version`을 필수로 강제한다(`validationLevel="moderate"` — 이미
  이 필드를 갖춘 문서에 대한 이후 쓰기만 검증하고, 검증기가 생기기 전 레거시 문서는 다시
  upsert되기 전까지 막지 않는다). `mongomock`(테스트)은 `collMod`를 지원하지 않으므로 실패를
  잡아 경고 로그만 남기고 계속 진행한다 — 실제 MongoDB(Atlas 포함)에서만 실제로 적용된다.
- **`updated_at`/`schema_version`/`processing_version`의 필수 저장**: `updated_at`은
  이미 `last_seen_at`이 동일한 의미(매 upsert마다 갱신되는 최근 기록 시각)로 존재해 별도 필드를
  추가하지 않았다(같은 개념을 두 이름으로 중복 저장하지 않는다는 원칙). `schema_version`/
  `processing_version`은 이 저장소에 없던 개념이라 `CommonActivity`에 추가했다(기본값 1) —
  `ActivityRepository.upsert_one()`이 매 upsert(신규/재수집 모두)마다
  `CURRENT_SCHEMA_VERSION`/`CURRENT_PROCESSING_VERSION` 상수로 덮어써 "필수 저장"을 쓰기 경로
  자체가 보장한다. 두 상수는 `src/core/types/persistence/schema_versions.py`가 단일 출처이고,
  읽기 경로(`activity_dto_mapper.to_dto()`가 값 없는 레거시 문서를 복원할 때 쓰는 기본값)도 같은
  상수를 본다 — 저장 기술과 무관한 도메인 계약이라 리포지토리 파일이 아니라 타입 폴더에 둔다.
  필드 자체의 의미는 `src/core/types/persistence/common_activity.py`의
  "schema_version/processing_version" 절.

**보류(코드로 구현하지 않음, 제품/엔지니어링 판단 필요)**: "raw+common+버전 쓰기를 한 트랜잭션으로
묶고, 스키마 검증이 실패하면 부분 저장 없이 전체 작업을 실패 처리한다"를 Mongo 멀티 도큐먼트 트랜잭션
(`session.with_transaction()`)으로 raw+common+버전 3개 쓰기를 한 트랜잭션으로 묶는 것은 이번에
구현하지 않았다. 이유: (1) 팀 공유 MongoDB는 Atlas M0(`docs/deployment-gcp.md`)로 리플리카셋
자체는 트랜잭션을 지원하지만, (2) 이 저장소의 전체 테스트 스위트가 `mongomock`(이 판단
시점 버전 4.3.0)을 쓰는데 `mongomock`은 멀티 도큐먼트 트랜잭션(`session.start_transaction()`)을
안정적으로 지원하지 않아 트랜잭션을 도입하면 현재 371개 테스트 전체가 실제 MongoDB 없이는 검증
불가능해진다(`docs/testing.md` "mongomock 기반 fixture" 절이 명시한 "실제 Mongo 없이 pytest만으로
검증"이라는 이 저장소의 핵심 설계 원칙과 정면으로 충돌). 현재는 `RawRepository`의 낙관적 동시성
제어(`_claim_version_transition()`)로 원문 버전 전환의 원자성만 보장하고, raw→common upsert는
`crawl_runner.py`의 `store_collector_result()`가 순차 실행한다(하나가 실패해도 나머지 소스는
계속 처리 — 소스 하나 실패가 전체를 막지 않는다는 기존 원칙). 실제로 이 트랜잭션 도입이 필요한지
(운영 중 raw는 저장됐는데 common은 실패하는 사례가 실측되는지)는 다음 라운드에서 PM/엔지니어링이
결정한다.

## 검색 인덱스 — 별도 검색 엔진 없이 MongoDB 네이티브 인덱스로 구현

"색인 문서 스키마 / 인덱서 워커 / 재색인 명령"이라는 구성은 보통 별도
검색 인프라(Elasticsearch, Algolia 등)를 전제로 한 용어다. 이 저장소는 그 인프라를 새로 두지
**않았다** — `docs/secrets-and-config.md`/`docs/deployment-gcp.md`의 "0원 유지" 원칙(MongoDB
Atlas M0 무료 티어를 계속 쓰기로 한 것과 같은 판단 기준) 아래, 검색 "인덱스"를
`common_activities` 위의 **MongoDB 네이티브 인덱스**(`$text` 텍스트 인덱스 + 일반 필드 인덱스)로
직접 구현했다. Atlas M0는 `$text` 인덱스와 일반 인덱스를 그대로 지원하므로 추가 비용이 없다.

### 인덱스 목록(텍스트 색인 + 필터 필드) — `src/api/core/db.py`의 `_ensure_search_indexes()`

`ensure_indexes()`가 앱 기동/`run_collectors.py` 실행마다 호출하는 기존 흐름에 그대로 얹었다
(별도 부트스트랩 불필요):

| 인덱스 | 필드 | 용도 |
|---|---|---|
| `idx_text_search` | `title`/`organization.name`/`summary` (복합 텍스트 인덱스, weights 10/5/1) | 제목·기관·본문 요약 텍스트 색인 — 필드와 가중치는 표에 다시 적었을 뿐이고 **값의 출처는 `src/core/types/persistence/keyword_search.py`**(아래 설명) |
| `idx_category` | `category` | 카테고리 필터 |
| `idx_regions` | `regions`(배열) | 지역 필터 — 스칼라 값으로 쿼리하면 Mongo가 배열 포함 여부로 자동 해석 |
| `idx_period_status` | `period_status` | 날짜(기간 상태) 필터 |
| `idx_period_range` | `period_start`+`period_end` | 날짜 범위 필터(`deadline_before`/`deadline_after`가 쓴다) |
| `idx_publish_status` | `publish_status` | 검색은 항상 이 필드로 먼저 걸러지므로(아래 "삭제·취소·비노출 변경도 색인에 동일 반영" 절) |

**키워드 검색 대상 필드 목록의 단일 출처는 `src/core/types/persistence/keyword_search.py`다** —
`KEYWORD_SEARCH_FIELD_WEIGHTS`(필드→가중치)와 거기서 파생되는 `KEYWORD_SEARCH_FIELDS`(선언 순서
그대로의 필드 목록) 두 상수가 전부다. 위 `idx_text_search` 인덱스 정의(`src/api/core/db.py`)와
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
def find_many(self, *, source=None, category=None, period_status=None, region=None,
              keyword=None, publish_status=None, include_merged=False,
              include_unpublished=False, skip=0, limit=50): ...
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
  실질 지연은 0에 가깝다 — 10분이라는 기준을 여유 있게 만족한다.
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

### 보류(코드로 구현하지 않음, 제품/예산 결정 필요): 의미 검색(임베딩) 생성

"의미 검색용 임베딩을 정제된 제목+요약에서 생성한다"는 **아직 구현하지
않았다.** 정제된 제목+요약마다 임베딩 API(예: 이미 정제 파이프라인이 쓰는 Claude API류, 또는
별도 임베딩 전용 API)를 호출하는 것은 신규/변경 문서 건마다 실제 비용이 발생하는 제품·예산
결정이지, 순수 엔지니어링 구현 사항이 아니다(위 필수 필드 절의 Mongo 트랜잭션 도입을 "실측 후 다음
라운드 결정"으로 미룬 것과 같은 종류의 판단). 대신:

- `CommonActivity.embedding: list[float] | None = None`(`src/core/types/persistence/common_activity.py`)과
  `ActivityRead.embedding`(`src/api/schemas/activity.py`)에 예약 필드만 추가했다 — 기본값이
  `None`이라 기존 문서/API 응답과 하위호환이 깨지지 않는다. 나중에 임베딩 생성이 승인되면 이
  필드에 값을 채우는 배치만 추가하면 되고, Atlas Vector Search 등 벡터 인덱스를 붙일 때도 이
  필드를 그대로 가리키면 된다.
- **제품·예산 결정이 필요한 항목(명시)**: (1) 어떤 임베딩 API를 쓸지(Anthropic/OpenAI/오픈소스 자체
  호스팅 등), (2) 호출당 비용, (3) 예상 호출량(신규/변경 문서 건수 × 재정제 시 재생성
  여부) — 이 세 가지가 정해지지 않으면 "0원 유지" 원칙과 충돌하는지조차 판단할 수 없어 구현을
  보류한다.

## 공개 검색·상세 API — 새 커서 검색 엔드포인트 + 기존 상세 API 재사용

위 검색 인덱스 절이 `ActivityRepository.find_many()`에 `region`/`keyword` 필터·검색을 이미 갖춰뒀으므로,
공개 검색 API는 그 위에 **API 계약**(커서 페이지네이션, 정렬 기준, 404 표준화)을 얹는 작업이었다
— 검색 능력 자체는 새로 만들지 않았다.

### `GET /activities/search` — 새 엔드포인트(기존 `GET /activities`는 그대로 둠)

**판단(엔지니어링 트레이드오프, 명시적으로 남김)**: 공개 검색 API에는 커서 페이지네이션이
필요한데, 기존 `GET /activities`는 `page`/`page_size` 오프셋 방식이고 FE SDK(`docs/sdk.md`)가
이미 코드젠으로 이 계약을 소비 중이다. 오프셋 방식을 그대로 커서로 바꾸면 쿼리 파라미터 자체가
바뀌는 breaking change라 SDK 메이저 버전을 올려야 한다. 두 선택지를 저울질했다:

- **A. `/activities`를 커서로 전환** — API 표면이 하나로 유지되지만, 기존 소비자(FE, 이미 배포된
  SDK 버전)가 즉시 깨진다. 되돌릴 수 없는 breaking change.
- **B. `/activities/search`를 새로 추가**(채택) — 기존 계약을 전혀 건드리지 않는다. 대신
  "검색·필터 조회"가 API 표면에 두 갈래(오프셋 `/activities`, 커서 `/activities/search`)로
  남는다.

**B를 골랐다** — 이 엔드포인트 자체가 "웹 화면과 AI Agent가 동일한 공개 데이터에 접근"하는
새로운 소비자를 상정한 것이라, 기존 관리자용 CRUD API(`/activities`)의 계약을 굳이 깨면서
전환할 이유가 약하다고 판단했다. 다만 이건 완전히 일방적인 정답은 아니다 — API 표면이 늘어나는
비용(두 페이지네이션 방식을 유지보수)과 SDK 메이저 버전을 올리는 비용을 저울질하는 제품 판단의
여지가 있어, 팀이 다시 논의하면 A로 갈 수도 있다는 점을 남겨둔다.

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
계속 오프셋을 쓰는 이유(위 판단 근거)와 `/activities/search`가 새 메서드가 필요했던 이유가
여기서 만난다.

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
  같으므로 별도 파싱 없이 `$lte`/`$gte`로 비교한다. 새 필드를 추가하지 않았다. 조건 조립은
  `activity_query_builder.py`의 `build_deadline_clause()`.
- **`eligibility`**: 정제 단계가 만든 `eligibility_rule.groups[].conditions[].field`(값:
  `age`/`region`/`education`/`employment`/`income`/`date`, `docs/data-refinement.md` 참고) 중 하나를
  받아, 그 필드 유형의 구조화 조건을 **가진** 공고만 걸러낸다(조회 경로는
  `activity_query_builder.py`의 `ELIGIBILITY_FIELD_PATH =
  "eligibility_rule.groups.conditions.field"` — Mongo가 중첩 배열을 점 표기로 자동 평탄화해
  매칭). **범위를 의도적으로 좁혔다**: "이 사용자가 이 조건을 실제로 만족하는지" 판정(나이/지역
  값 평가)은 별도의 자격조건 판정 엔진이 할 일이고 이 API의 범위 밖이다 — 이 엔드포인트는
  "필터"이지 "판정"이 아니다.

### 상세 API(`GET /activities/{activity_id}`) — 이미 충족, 새 필드 추가 안 함

"정규화값과 출처·갱신 시각·근거를 반환한다"는 요건은 기존 `ActivityRead`가 이미 만족한다 —
새로 만들지 않았다:

| 요구 | 기존 필드 |
|---|---|
| 정규화값 | `title`/`category`/`period_status`/`regions`/`benefits`/`eligibility_rule` 등(정제 필드, `docs/data-refinement.md`) |
| 출처 | `source`/`source_native_id`/`detail_url`/`also_available_on`(위 교차 출처 병합 절) |
| 갱신 시각 | `last_seen_at`/`first_collected_at` |
| 근거 | `organization.evidence`/`application.evidence`/`benefits[].evidence`/`eligibility_rule` 각 조건의 `evidence`(전부 정제 단계가 원문에서 인용한 근거 문장) |

404 처리도 기존 `ActivityNotFoundError` → `HTTPException(404)` 경로(초기 구현)를
그대로 재사용한다 — 새 예외 타입을 만들지 않았다. `GET /activities/search`의 잘못된 `cursor`도
같은 표준 오류 바디(`ProblemDetail`, `{"detail": "..."}`)로 400을 반환한다
(`ActivityService.InvalidCursorError` → 라우터가 400으로 변환, 기존 도메인 예외 → HTTP 매핑
패턴 그대로).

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
`src/api/core/db.py` 한 파일만 motor로 교체하면 된다 — 다른 레이어는 `get_db()` 인터페이스만
알고 있어 교체 영향이 이 파일 안에 갇힌다(`layer-responsibilities.md` 참고).

## 인덱스 생성 시점 · MongoDB가 아직 안 떠 있을 때

앱(`src/api/main.py`)의 `lifespan` 시작 시 `ensure_indexes()`를 1회 호출한다. `scripts/run_collectors.py`도
독립 실행 시 자체적으로 `ensure_indexes()`를 호출한다(API 서버가 먼저 안 떠 있어도 인덱스가 보장됨).

**MongoDB가 아직 기동되지 않은 상태에서 API 서버를 먼저 띄워도 서버 자체는 정상 기동한다** —
`ensure_indexes()` 실패를 `lifespan`이 잡아 경고 로그만 남기고 계속 진행한다(`/health`는 200,
DB가 필요한 `/activities`만 500으로 응답). `pymongo`의 기본 서버 선택 타임아웃(30초)도
`MONGODB_SERVER_SELECTION_TIMEOUT_MS`(기본 5000ms, `.env.example` 참고)로 줄여, DB 요청이 실패할 때
30초씩 멈춘 것처럼 보이지 않고 빠르게 에러를 반환하게 했다. 자세한 예외/로깅 처리는
[`error-handling-and-logging.md`](./error-handling-and-logging.md)를 본다.
