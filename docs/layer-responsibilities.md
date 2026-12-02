# FastAPI 레이어 책임 분리 표준

> 버전: 1.12 · 최종 갱신: 2026-11-22
> 역할/범위: `src/api/` 안에서 코드를 어느 레이어(router/service/repository/schema/
> presenter/streams/responses/params/core)에 둘지, 각 레이어가 무엇을 알고 몰라도 되는지를 정의한다. 폴더 자체의 위치는
> [`directory-structure.md`](./directory-structure.md), 예외/로깅 규칙은
> [`error-handling-and-logging.md`](./error-handling-and-logging.md)를 본다. service가
> repository의 **구체 클래스가 아니라 추상 인터페이스**에 의존하도록 하는 `core/ports/` 패턴의
> 설계 근거는 [`architecture.md`](./architecture.md)를 본다(이 문서는 "어느 레이어에 무엇을
> 두는가"만 다루고, "왜 인터페이스로 분리하는가"는 그쪽이 단일 진실이다).

## 레이어 흐름

```text
HTTP 요청
  → router      (경로/쿼리파라미터 파싱, 상태코드 결정 — 파라미터 선언은 params, 에러 응답 문서화는 responses에서 import)
  → service     (비즈니스 규칙, 여러 repository 조합)
  → repository  (MongoDB 쿼리)
  → MongoDB
  ← service가 돌려준 문서(dict)
  ← presenter   (문서 → 응답 스키마 모델 변환)
  ← router      (presenter 결과를 그대로 반환)
```

의존 방향은 항상 위에서 아래로만 간다 — repository가 service를 알거나, service가 router(FastAPI
객체)를 아는 역방향 의존은 만들지 않는다. `src/api/deps.py`가 `Depends()` 체인으로 이 순서를
조립한다:

```python
# src/api/deps.py — 여기(조립 지점)만 구체 클래스(src/infra/repositories/*)를 안다
def get_activity_repository(db: Database = Depends(get_db)) -> ActivityRepository:
    return ActivityRepository(db)


def get_activity_service(
    repository: ActivityRepository = Depends(get_activity_repository),
) -> ActivityService:
    return ActivityService(repository)


# src/api/services/activity_service.py — 서비스 자신은 Port(추상 인터페이스)만 안다
class ActivityService:
    def __init__(self, repository: ActivityRepositoryPort):
        self._repository = repository
```

`deps.py`는 API 경로에서 구체 클래스를 import/생성하는 **유일한 지점**이다(배치 경로는 각 스크립트가 같은 일을 한다) — 서비스는 Port만 보고, 무엇을
주입할지는 여기서만 정해진다. 왜 이렇게 나누는지, 그리고 상속 없이도 타입 체크가 통과하는
이유(`typing.Protocol`의 구조적 서브타이핑)는 [`architecture.md`](./architecture.md)가 소유한다.

## 하드 규칙: 라우터 파일에 pydantic 모델을 인라인으로 정의하지 않는다

`src/api/routers/*.py`의 모든 요청/응답 pydantic `BaseModel`은 예외 없이 `src/api/schemas/<domain>.py`에
둔다 — 라우터 파일 안에서 `class Foo(BaseModel): ...`처럼 새로 정의하는 것은 금지다. 마찬가지로
엔드포인트 함수가 타입이 없는 `dict`를 그대로 반환하는 것도 금지다 — `response_model`과 반환 타입
애너테이션 모두 `src/api/schemas/`의 named 모델이어야 한다(응답 본문이 없는 204 핸들러만 `-> None`으로
두고 `response_model`을 생략한다). **현재 `src/api/routers/`의 모든 핸들러가 이 규칙을 지킨다** —
이 규칙은 `scripts/check_router_schema_separation.py`(CI `test` 잡과 pre-commit에 배선됨)의
`inline_model`·`typed_response` 규칙이 `ast`로 파싱해 자동으로 검사한다. 라우터 파일에 `BaseModel`
서브클래스 정의가 있거나, 핸들러가 `dict`/`Any`를 반환하거나 반환 애너테이션·`response_model=`을
빠뜨리면 CI가 실패한다.

이 규칙에는 예외를 두지 않는다. "소스마다 응답 필드가 달라서 타입을 못 준다"는 사정이 있던
`GET /raw/{source}/{native_id}`도 예외로 남기지 않고 타입을 만들어 규칙 쪽에 맞췄다 —
`source` 필드를 discriminator로 쓰는 판별 유니온(`RawItemResponse`)이고, 유니온 멤버인 소스별
pydantic 모델은 `src/core/types/persistence/raw/<source>.py`의 dataclass를 단일 진실로 삼아
`python scripts/gen_raw_item_schemas.py`가 `src/shared/generated/raw_item_schemas.py`로 생성한다
(손으로 11벌을 복제하면 dataclass와 반드시 어긋나기 때문 — 재생성을 깜빡하면
`tests/unit/test_generated_raw_item_schemas.py`가 실패한다). 그 결과 `openapi.json`에는 빈 object가
아니라 소스별 필드가 그대로 노출되고, FE SDK도 `source` 값으로 타입을 좁혀 쓸 수 있다. 규칙을
지킬 수 없다고 판단되면 예외를 추가하는 대신 규칙 자체를 고친다.

## 규칙: 라우터는 응답 객체를 직접 만들지 않고, 응답 문서화 dict를 인라인으로 정의하지 않는다

라우터 파일에는 라우트 데코레이터(경로·메서드·`response_model`·`status_code`·`responses=`)와 얇은
핸들러(파라미터 파싱 → 서비스 호출 → presenter에 결과 전달 → 반환), 엔드포인트 동작을 설명하는
docstring만 둔다. 응답 모양을 다루는 나머지는 전용 모듈로 뺀다:

- 서비스가 돌려준 문서를 응답 스키마 모델로 바꾸는 코드(`_id` → `id` 변환, 누락 필드 보정, 목록/검색
  래퍼 조립)는 `src/api/presenters/`의 함수를 호출한다 — 핸들러 안에서 `XxxListResponse(...)`를 직접
  조립하지 않는다.
- `responses=`에 넘기는 에러 응답 문서화 dict는 `src/api/responses/<router>.py`에 상수로 두고
  import한다(`src/api/responses/common.py`의 `problem_response()`로 만든다).
- 설명·제약이 긴 쿼리 파라미터는 `src/api/params/<router>.py`에 `Annotated[<타입>, Query(...)]` 별칭으로
  정의하고, 핸들러 시그니처에는 `name: Alias = <기본값>`만 쓴다(FastAPI가 `Annotated` 안 `Query()`의
  기본값을 금지하므로 기본값은 시그니처에 남는다). 파라미터 이름·설명·기본값·제약이 그대로라 생성되는
  openapi.json은 인라인 `Query(...)`와 같다.

`src/api/routers/`의 라우터 전부(`activities`, `crawl_jobs`, `source_configs`, `raw`, `dashboard`,
`metrics`)가 이 구조를 따른다 — 라우터 파일 안에 `_to_read_model()`이나 `_NOT_FOUND_RESPONSE` 같은
모듈 내부 정의를 두지 않는다. 이 규칙은 `scripts/check_router_schema_separation.py`의
`response_construction`·`responses_doc` 규칙이 CI와 pre-commit에서 자동으로 검사한다(검사 현황은
[`ci-cd.md`](./ci-cd.md)가 단일 출처다).

`params/<router>.py`는 설명·제약이 길어 시그니처에서 빼낼 값이 있는 라우터에만 둔다 — 지금은
`activities.py` 하나다(`raw.py`의 `Query(default=1, ge=1)`처럼 설명 없는 짧은 제약은 옮겨도 읽기가
나아지지 않으므로 시그니처에 그대로 둔다). 빈 모듈이나 별칭 하나짜리 모듈은 만들지 않는다.

## 레이어별 책임표

| 레이어 | 위치 | 아는 것 | 모르는 것(= import 금지) | 실제 예시 |
|---|---|---|---|---|
| **router** | `src/api/routers/*.py` | HTTP 경로, 쿼리/바디 파싱, 상태코드. 도메인 예외(`AppError` 서브클래스)는 잡지 않고 그대로 전파시킨다 — 중앙 핸들러(`src/api/errors/handlers.py`, `docs/error-handling-and-logging.md` §2-1)가 변환한다 | MongoDB 쿼리 문법 | `activities.py`의 `list_activities()` |
| **service** | `src/api/services/*.py` | 비즈니스 규칙(페이지 크기 상한 등), 도메인 예외 정의. repository는 **`src/core/ports/*.py`의 Protocol 타입**으로만 안다(구체 MongoDB 클래스는 모른다 — `architecture.md` 참고) | `fastapi`(HTTPException/Request/Response 등), pymongo 쿼리 문법, `src/infra/repositories/*`의 구체 클래스 | `ActivityService.__init__(self, repository: ActivityRepositoryPort)`가 `MAX_PAGE_SIZE`를 강제 |
| **port** | `src/core/ports/*.py` | service·도메인 모듈이 실제로 호출하는 메서드(저장소와 AI 등 교체 가능한 의존)의 시그니처(추상, `typing.Protocol`) | 구체 구현(MongoDB 등), 비즈니스 규칙 | `ActivityRepositoryPort.find_many()` |
| **repository** | `src/infra/repositories/<domain>_repository.py` | MongoDB 쿼리(find/upsert/delete), 인덱스 전제. 한 컬렉션에 대한 **유일한 진입점**이고, 해당 `core/ports/`의 Protocol을 구조적으로 만족한다(명시적 상속 없이 덕 타이핑으로) | 비즈니스 규칙, HTTP | `ActivityRepository.upsert_one()`의 dedup 쿼리 |
| **repository 부속 모듈** | `src/infra/repositories/<domain>_<책임>.py` | 그 컬렉션 접근의 한 가지 책임만(쿼리 조립 / 조회 실행 / DTO 변환 / 정제 쓰기 / 병합 그래프). 호출자는 진입점 repository만 알고 이 모듈들은 모른다 | 다른 부속 모듈의 내부 사정, 비즈니스 규칙, HTTP | `activity_query_builder.build_filter_query()`, `activity_dto_mapper.to_dto()` |
| **schema** | `src/api/schemas/*.py` | 요청/응답 pydantic 모델, 필드 검증 | DB 저장 형식(별개로 정의 — `mongodb-schema.md`) | `ActivityRead`, `ActivityCreate` |
| **streams** | `src/api/streams/` | 서비스 진행 이벤트·결과의 HTTP 스트리밍과 연결 종료 시 취소 | 저장 기술·공급자 SDK·검색 정책 구현 | `ai_search.py` |
| **presenter** | `src/api/presenters/<domain>_presenter.py` | 서비스가 돌려준 문서(dict) → 응답 스키마 모델 변환(순수 함수) | 서비스·repository 호출, 비즈니스 규칙, `fastapi` | `to_activity_read()`, `to_activity_list_response()` |
| **responses** | `src/api/responses/<router>.py`, `common.py` | 라우터 `responses=`에 넘기는 에러 응답 문서화 상수(`ProblemDetail` + 설명) | 실제 예외 변환(중앙 핸들러 `src/api/errors/handlers.py` 몫) | `NOT_FOUND_RESPONSE`, `problem_response()` |
| **params** | `src/api/params/<router>.py` | 쿼리 파라미터의 `Annotated[<타입>, Query(설명/제약)]` 별칭 | 파라미터 이름·기본값(핸들러 시그니처 몫), 비즈니스 규칙 | `SourceQuery`, `PageSizeQuery` |
| **기반 설비** | `src/api/middleware/*.py` | API 서버 프로세스의 기반 설비 — 요청 상관관계 ID 미들웨어(`middleware/correlation.py`) | 특정 도메인(activity 등)의 비즈니스 로직, 환경변수 읽기(설정 계층은 `src/shared/config` — [`secrets-and-config.md`](./secrets-and-config.md)), DB 연결(배치 스크립트와 공유해야 하므로 `src/infra/db.py`), 로깅 전역 구성(배치 컨테이너도 같은 모양을 써야 하므로 `src/shared/observability/logging_setup.py`) | `CorrelationIdMiddleware` |
| **infra(비-repository)** | `src/infra/*.py` | DB 연결(`db.py`)과 배치용 Port 구현체(`crawl_storage.py`, `raw_document_reader.py`, `crawl_runner.py`) — API 서버와 배치 CLI가 함께 쓴다 | HTTP, 비즈니스 규칙 | `get_db()`, `MongoCrawlStorage.store_raw_items()` |

## 레이어 분리를 지키는 이유(실용적 기준)

- **테스트 용이성**: service/repository는 FastAPI 앱을 띄우지 않고도 단위 테스트 가능해야 한다.
  `fastapi`를 import하지 않는 것이 그 강제 장치다.
- **DB 교체 내성**: MongoDB 쿼리가 repository에만 있으므로, 드라이버를 바꾸거나(예: pymongo →
  motor) 쿼리를 최적화해도 router/service는 건드리지 않는다(`mongodb-schema.md` "드라이버 선택"
  절 참고).
- **라우터 비대화 방지**: 라우터에 `if/else` 비즈니스 로직이 쌓이기 시작하면 service로 옮긴다 —
  라우터 함수 하나가 파싱 3~5줄 + 서비스 호출 1줄 + 예외 변환 2~3줄을 넘어가면 신호로 본다.

## repository는 전부 `src/infra/repositories/`에 둔다(`src/api/repositories/`는 없음)

`ActivityRepository`와 `RawRepository`는 둘 다 `src/infra/repositories/`에 있다 — FastAPI 요청
처리 중에만 쓰이는 게 아니라 `scripts/run_collectors.py`(API 서버와 무관하게 단독 실행)도 같은
클래스로 upsert하기 때문이다. `src/api/`는 "FastAPI 서버 계층"으로 범위가 고정돼 있으므로
(`directory-structure.md` 참고) scripts가 `src.api`를 import하면 계층 경계가 흐려진다.

repository는 예외 없이 전부 `src/infra/repositories/`에 둔다 — `scripts/run_collectors.py`가
모든 도메인을 적재하는 단일 진입점이라, "API 요청 처리 중에만 쓰인다"는 조건을 만족하는
repository가 실질적으로 없기 때문이다. API 서버 전용으로만 쓰이는 조회(예: 집계/검색 전용 뷰)가
실제로 생기면 그때 `src/api/repositories/`를 다시 둘지 논의한다.

## repository가 커지면 책임별 부속 모듈로 나눈다(진입점 하나는 그대로)

한 컬렉션에 대한 접근이 쿼리 조립·조회 실행·DTO 변환·정제 쓰기·병합 같은 여러 책임으로 불어나면,
파일을 책임별로 나누되 **호출자가 보는 진입점은 `<domain>_repository.py` 하나로 유지한다**.
진입점은 자기 몫의 쓰기·단건 조회만 직접 하고 나머지는 부속 모듈에 위임한다 — 서비스·정제 배치가
쓰는 메서드 이름과 시그니처(`src/core/ports/`의 Protocol 포함)가 바뀌지 않으므로, 분해는 순수한
내부 재배치가 된다.

`common_activities`가 그 예다:

| 파일 | 책임 |
|---|---|
| `activity_repository.py` | 진입점 — upsert, 단건 조회/삭제, 공개 상태 수동 지정, typed 조회 래퍼, 위임 |
| `activity_query_builder.py` | 필터·키워드 쿼리 dict 조립(`build_filter_query()`/`build_deadline_clause()`/`build_text_query()`/`build_regex_query()`/`ELIGIBILITY_FIELD_PATH`) — DB에 접근하지 않는 순수 함수라 Mongo 없이 검증 가능 |
| `activity_search_repository.py` | `ActivitySearchRepository` — 목록(`find_many()`)·키워드(`_find_many_with_keyword()`)·커서(`find_many_cursor()`) 조회 실행(`$text` 실패 시 정규식 폴백) |
| `activity_dto_mapper.py` | `to_dto()` — 문서 → `CommonActivity` 변환(중첩 dataclass 복원) |
| `activity_refinement_writer.py` | `ActivityRefinementWriter` — 정제 결과 쓰기(`apply_refinement()`/`apply_category()`/`apply_eligibility_rule()`/`apply_refinement_version()`/`apply_publish_status()`) |
| `activity_merge_repository.py` | `ActivityMergeRepository` — 병합/원복 그래프(`merge_documents()`/`unmerge_document()`, 연쇄 병합·사이클 방어) |

부속 모듈로 나뉘어도 서비스·라우터·정제 배치가 보는 계약은 `ActivityRepository` 하나이고, 공개
메서드 이름과 시그니처(`src/core/ports/activity_repository.py`의 Protocol 포함)는 그대로다.

쿼리 조립을 별도 파일로 떼는 이유는 조회 경로가 늘어날수록(오프셋 목록, 키워드 검색, 커서 검색)
같은 필터 규칙이 경로마다 복제되기 쉬운데, 그 복제가 "목록에서는 숨겨지는 문서가 검색에서는
보이는" 종류의 불일치로 이어지기 때문이다. 문서 구조 계약에 해당하는 상수(스키마 버전, 키워드
검색 대상 필드)는 부속 모듈이 아니라 `src/core/types/persistence/`에 둔다 — 저장 기술과 무관하고,
인덱스 정의(`src/infra/db.py`)처럼 infra 밖에서도 같은 값을 읽어야 하기 때문이다.

## 새 컬렉션을 만들 때는 인덱스 필요성을 그 자리에서 검토한다

새 repository가 새 MongoDB 컬렉션을 처음 만드는 시점(예: `CrawlJobRepository`의 `crawl_jobs`)에는,
"이 컬렉션을 무엇으로 조회할 것인가"를 먼저 따져 필요한 인덱스를 `__init__`에서 바로 갖춘다
(`RawRepository._ensure_indexes()`, `CrawlJobRepository._ensure_indexes()` 참고 — `ActivityRepository`는
`src/infra/db.py`의 중앙 `ensure_indexes()`에 등록하는 방식). 지금 당장 조회량이 적어도, 나중에
"인덱스가 원래 없었다"는 걸 알아채기 어렵다(에러도 테스트 실패도 없이 그냥 느려질 뿐) — 컬렉션을
만드는 시점이 가장 놓치기 쉬우면서 동시에 고치기 가장 쉬운 시점이다.

## 신규 도메인(예: `job`, `government-policy` 전용 API)을 추가할 때

같은 패턴을 반복한다 — 새 도메인 하나는 아래 파일 묶음으로 이뤄진다. **이 표가 신규 API 도메인
산출물 목록의 단일 진실이다** — `src/api/AGENTS.md`는 여기로 링크만 하고 같은 목록을 다시 적지
않는다. 이미 있는 라우터에 엔드포인트 하나만 붙이는 경우는 바로 아래 "기존 라우터에 엔드포인트
하나만 추가할 때"가 갖는다. 아래에서 `<domain>`은 단수형 도메인명(`job`), `<리소스>`는 복수형 리소스명(`jobs`)이다.

| 산출물 | 필수 여부 |
|---|---|
| `src/api/schemas/<domain>.py` — 요청/응답 pydantic 모델 | 필수 |
| `src/core/ports/<domain>_repository.py` + `src/infra/repositories/<domain>_repository.py` | 필수 |
| `src/api/services/<domain>_service.py` — Port를 주입받는다 | 필수 |
| `src/api/presenters/<domain>_presenter.py` — 문서 → 응답 모델 변환(순수 함수) | 필수(응답 모델을 만드는 코드는 예외 없이 여기) |
| `src/api/routers/<리소스>.py` — 데코레이터 + 얇은 핸들러 + docstring | 필수 |
| 그 라우터를 쓰는 앱에 `app.include_router(<리소스>.router)` 한 줄 추가(+ 같은 파일의 라우터 import 목록에 모듈 추가). 앱은 둘이다 — 공개 API는 `src/api/main.py`, 작업대는 `src/api/workbench.py` | 필수 — 아래 설명 참고 |
| `src/api/deps.py`에 provider 함수 추가 | 필수 |
| `tests/api/test_<리소스>.py`(happy-path 1 + 실패 1) + `tests/unit/test_<domain>_presenter.py` | 필수(presenter는 순수 함수라 앱 없이 검증한다) |
| `python scripts/gen_openapi_spec.py` + `python scripts/gen_api_docs.py` 재생성물 커밋 | 필수 |
| `sdk/scripts/gen-sdk.mjs`의 오퍼레이션 매핑에 새 엔드포인트 등록([`sdk.md`](./sdk.md)) | 필수 |
| `src/api/responses/<리소스>.py` | 200 외 상태코드를 문서화하는 엔드포인트가 하나라도 있으면 |
| `src/api/params/<리소스>.py` | 설명·제약이 길어 시그니처에서 빼낼 쿼리 파라미터가 있으면 |
| `src/shared/errors/<domain>.py`에 예외 추가 | 새 실패 상황이 생기면 |
| `src/core/ports/<domain>_ai.py`에 작업 Port + 능력 Port, 구현은 `src/infra/ai_<공급자>.py` | 그 도메인이 AI를 쓰면 — 절차와 이유는 [`architecture.md`](./architecture.md) "정책이 끼는 의존은 계약을 두 겹으로 나눈다"가 갖는다 |

**`app.include_router()` 등록 누락은 `tests/unit/test_router_registration.py`가 잡는다.**
그 시험이 `src/api/routers/`를 훑어, 조립된 두 앱(`main.py`·`workbench.py`)의 경로가 어느
라우터에서 왔는지와 견준다 — 라우터 파일만 만들고 등록하지 않으면 거기서 걸린다.

그 자리가 **왜 시험이어야 했는가**: 등록을 빠뜨리면 그 엔드포인트는 앱에 존재하지 않고, 앱에
없으므로 `openapi.json`도 그대로다. `tests/unit/test_openapi_spec.py`의 드리프트 검사와
`scripts/gen_api_docs.py` 재생성이 **아무 차이 없이 통과하고**, 라우터 규칙 검사
(`scripts/check_router_schema_separation.py`)도 라우터 파일 자체만 보므로 등록 누락을 모른다.
한동안 이 한 줄을 이 체크리스트로만 보증했는데, 체크리스트는 지치고 지친 체크리스트는 규칙이
아니다 — 그래서 기계가 보는 자리로 옮겼다.

`tests/api/test_<리소스>.py`도 그 경로를 호출하므로 등록 누락이면 404로 함께 깨진다. 둘을
모두 두는 이유: 전자는 **빠뜨린 라우터 자체**를 이름으로 알려 주고, 후자는 등록된 경로가
실제로 응답하는지를 본다.

AI를 쓰는 도메인이면 위 표의 마지막 줄이 함께 필요하다 — 벤더 SDK를 도메인에 두면 `scripts/check_layer_imports.py`가 CI에서 막는다.

기존 `activity` 관련 파일을 그대로 복제해 이름만 바꾸는 것이 가장 빠르고 실수가 적다(패턴 통일이
목적이므로 창의적으로 다르게 짜지 않는다). 라우터가 이 분리를 어기면
`scripts/check_router_schema_separation.py`가 CI에서 잡는다.

## 기존 라우터에 엔드포인트 하나만 추가할 때

위 표는 도메인을 통째로 새로 만들 때의 목록이라, 이미 있는 라우터에 경로 하나를 덧붙이는 경우에는
대부분이 이미 존재한다. 그때의 최소 산출물은 아래와 같다 — 조립(`deps.py`)과 등록
(`main.py`)이 빠지는 것이 신규 도메인과의 차이다.

| 산출물 | 필수 여부 |
|---|---|
| `src/api/schemas/<domain>.py`에 요청/응답 모델 | 필수 — 기존 모델을 그대로 쓸 수 있으면 추가하지 않는다. 반환 애너테이션과 `response_model=`이 모두 named 모델이어야 하고(204만 `-> None`), 아니면 `typed_response` 규칙이 막는다 |
| `src/api/presenters/<domain>_presenter.py`에 변환 함수 | 응답 본문이 있으면 필수 — 핸들러 안에서 응답 모델을 조립하면 `response_construction` 규칙이 막는다. 기존 변환 함수로 충분하면 추가하지 않는다 |
| `src/api/services/<domain>_service.py`에 메서드 | 필수 — 라우터는 repository를 모른다(`check_layer_imports.py`) |
| `src/core/ports/<domain>_repository.py` + `src/infra/repositories/<domain>_repository.py`에 메서드 | 새로운 조회·쓰기가 필요하면. Port와 구현을 같은 작업에서 함께 넓힌다 |
| `src/api/responses/<리소스>.py`에 문서화 상수 | 200 외 상태코드를 문서화하면 필수 — 라우터에 인라인 dict를 쓰면 `responses_doc` 규칙이 막는다([`exceptions.md`](./exceptions.md) §3의 8단계와 같은 단계다) |
| `src/api/params/<리소스>.py`에 파라미터 별칭 | 설명·제약이 길어 시그니처에서 빼낼 쿼리 파라미터가 생기면 |
| `src/shared/errors/<domain>.py`에 예외 | 새 실패 상황이 생기면([`exceptions.md`](./exceptions.md) §3) |
| `tests/api/test_<리소스>.py`에 happy-path 1 + 실패 1 | 필수 |
| `python scripts/gen_openapi_spec.py` + `python scripts/gen_api_docs.py` 재생성물 커밋 | 필수 — 빠뜨리면 `tests/unit/test_openapi_spec.py`가 실패한다 |
| `sdk/scripts/gen-sdk.mjs`의 `OPERATION_NAMES`에 새 operationId 등록 | 필수 — 등록하지 않으면 `cd sdk && npm run codegen`이 그 operationId를 지목하며 실패한다 |
| `src/api/deps.py` provider, `src/api/main.py`의 `include_router` | 불필요 — 그 라우터는 이미 등록돼 있고 핸들러가 쓰는 서비스도 이미 주입된다. 그 엔드포인트만 쓰는 **새 의존성**이 필요할 때만 `deps.py`에 provider를 더한다 |

경로를 어디에 쓰는지도 함께 본다 — 고정 경로(`/search` 같은)는 반드시 `/{<id>}` 경로보다 **위에**
등록한다. FastAPI가 등록 순서대로 매칭하므로 아래에 두면 고정 경로가 id로 먹힌다(이 규칙은 검사가
아니라 라우터 파일 docstring과 이 문장이 보증한다).

## 실행 대상이 요청 시점에 정해지는 서비스 — `CrawlJobService`

`/crawl-jobs`(수동 크롤링 트리거 API, `docs/collector-integration.md` §7 참고)의
`CrawlJobService`(`src/api/services/crawl_job_service.py`)는 실행할 소스가 요청 시점에야
정해지고(단일 소스 또는 "all"), 수집 로직이 소스별 저장소를 그때그때 만들어야 한다. 그래서
repository 하나를 주입받는 대신 `CrawlRunnerPort`(`src/core/ports/crawl_runner.py`)를 주입받는다
— MongoDB 핸들을 들고 소스별 저장소를 만드는 일은 구현체인 `src/infra/crawl_runner.py`의
`MongoCrawlRunner`(내부적으로 `MongoCrawlStorage` 사용)가 맡는다. 작업 상태 자체의 CRUD는 여전히
`CrawlJobRepository`에 위임한다. 실행 대상이 요청 시점까지 정해지지 않는 오케스트레이션 성격의
서비스는 이 패턴(동작 단위 Port + infra 어댑터)을 따른다.
