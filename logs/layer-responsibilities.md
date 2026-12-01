# `docs/layer-responsibilities.md` 변경 이력

> 대응 문서: [`../docs/layer-responsibilities.md`](../docs/layer-responsibilities.md). 이 파일은
> 로그다 — 현재 레이어 분리 규칙은 대응 문서를 본다.

## 2026-11-22 — v1.12 기반 설비에서 로깅 구성을 뺐다

로깅 전역 구성이 `src/shared/observability/logging_setup.py`로 옮겨졌다. 배치 컨테이너도 같은
모양으로 적어야 알림의 추적 식별자로 그 기계의 줄을 거를 수 있고, 배치는 `src/api/` 안의 자리를
부르지 않는다. 기반 설비 행은 미들웨어만 남기고, "여기 두지 않는 것"에 그 사실을 적었다.
## 2026-10-22 — v1.11 HTTP 스트리밍 전송 경계

서비스 결과 변환은 순수 presenter에 유지하고 SSE 수명·취소는 streams 계층으로 분리한다.
해당 계층의 저장 기술·공급자 의존을 금지하고 검사기에 결함 주입 테스트를 추가했다.

## 2026-10-10 — v1.10 신규 도메인 절차에 AI 차원을 연결했다

신규 도메인 산출물 표가 AI 규칙보다 먼저 쓰여서, 그 표를 따라 도메인을 만들면 AI를 쓰는 경우에
무엇이 더 필요한지 알 수 없었다 — 표에서 AI 규칙으로 가는 링크가 하나도 없었다. 계층별
`AGENTS.md`도 `ports/`를 저장·실행 전용으로만 설명하고 있어서, 그 폴더에서 작업하는 사람이
가장 가까운 문서에서 이 구조를 발견할 수 없었다. 세 곳에 길을 놓았다.

## 2026-09-20 — v1.8 기존 라우터에 엔드포인트 하나만 추가할 때의 최소 산출물 표 추가

산출물 표가 "신규 도메인" 기준 하나뿐이라, 이미 있는 라우터에 경로 하나를 덧붙일 때 무엇이 필수인지를
문서가 직접 답하지 못했다. 새 문서를 만들지 않고 이 문서(산출물 표의 소유 문서)에 절을 하나 더 뒀다.

절차를 실제로 밟아 확인한 결과(`GET /activities/ping-experiment`를 붙였다가 원복):

- 반환 애너테이션 없이 dict를 돌려주면 `check_router_schema_separation.py`의 `typed_response`
  규칙이 막는다 → 스키마가 필수다.
- 핸들러 안에서 응답 모델을 조립하면 같은 검사의 `response_construction` 규칙이 막는다 →
  presenter가 필수다.
- 재생성을 빠뜨리면 `tests/unit/test_openapi_spec.py`가 실패한다.
- `sdk/scripts/gen-sdk.mjs`의 `OPERATION_NAMES`에 등록하지 않으면 `npm run codegen`이 그
  operationId를 지목하며 실패한다.
- `deps.py`·`main.py`는 건드릴 필요가 없었다 — 라우터가 이미 등록돼 있고 서비스도 이미 주입된다.

같은 작업에서 `src/infra/repositories/raw_repository.py`가 이 문서의 없는 절 이름("repository
위치")을 인용하던 것을 실제 절 제목으로 고쳤다.

## 2026-09-20 — v1.7 신규 도메인 산출물 표를 단일 진실로 통합하고 `include_router` 등록을 필수 단계로 추가

- "신규 도메인을 추가할 때" 표가 같은 목록을 가진 `src/api/AGENTS.md` 쪽 표보다 좁아, 그쪽에만
  있던 항목(`tests/api/...`·`tests/unit/...` 테스트, `src/shared/errors/<domain>.py`, 코드젠 재실행,
  `sdk/scripts/gen-sdk.mjs` 매핑 등록)을 여기로 합쳤다. `src/api/AGENTS.md`는 이 표로 링크만 한다.
- 어느 체크리스트에도 없던 `src/api/main.py`의 `app.include_router(...)` 등록을 필수 행으로 넣고,
  이 한 줄이 자동 검사로 보증되지 않는 이유(라우터를 앱에 붙이지 않으면 `openapi.json`이 그대로라
  드리프트 검사가 통과한다)를 표 아래 경고로 적었다.
- 도메인 예시가 `job`으로 고정돼 있던 파일명을 `<domain>`/`<리소스>` 자리표시자로 바꿨다.

## 2026-09-19 — v1.6 `/crawl-jobs` 절 번호 인용 정정

- `CrawlJobService` 절이 `/crawl-jobs`를 `collector-integration.md` §6이라 인용하던 것을 실제
  절인 §7로 고쳤다(§6은 큰 collector를 패키지로 나누는 기준이다).

## 2026-09-19 — v1.5 `src/api/core/` 행을 "기반 설비" 행으로 교체

`src/api/core/`가 해체되면서 책임표의 해당 행이 가리키던 경로가 사라졌다. 로깅 전역 구성은
`src/api/logging_setup.py`, 요청 상관관계 ID는 `src/api/middleware/correlation.py`다. 책임 자체는
바뀌지 않았다.

## 2026-09-19 — v1.4 Port 설계 근거 서술 중복 제거, 분해 표 보강

- "레이어 흐름" 절 끝에서 `typing.Protocol`의 구조적 서브타이핑과 mypy 검사 대상 변화를 설명하던
  문단이 `docs/architecture.md`가 소유한 내용을 다시 서술하고 있었다 — 링크로 줄였다. 이 문서는
  "조립은 `deps.py`에서만 한다"는 배치 규칙만 갖는다.
- `docs/mongodb-schema.md`에서 옮겨온 부속 모듈별 메서드 이름을 분해 표에 반영해, 이 표 하나로
  어느 파일이 어떤 공개 동작을 갖는지 알 수 있게 했다.
## 2026-09-18 — v1.3 `CrawlJobService` 예외 서술 제거, DB 연결 위치 갱신

- "예외: `CrawlJobService`는 `Database`를 직접 들고 있다" 절을 현재 사실로 교체 — 이 서비스는
  `CrawlRunnerPort`를 주입받고, MongoDB 핸들은 구현체(`src/infra/crawl_runner.py`)만 안다.
- `core` 행에서 DB 연결(`db.py`)을 뺐다 — 배치 스크립트가 `src.api`를 import하지 않도록
  `src/infra/db.py`로 옮겼기 때문이다. 대신 "infra(비-repository)" 행을 추가해 `db.py`와 배치용
  Port 구현체(`crawl_storage.py`, `raw_document_reader.py`, `crawl_runner.py`)의 위치를 명시했다.

## 2026-09-18 — v1.2 repository를 책임별 부속 모듈로 나누는 규칙 추가

`ActivityRepository`(628줄)가 필터 쿼리 조립·키워드 검색·커서 페이지네이션·DTO 변환·정제 결과
쓰기·병합 그래프·버전 상수 소유를 한 파일에서 모두 하고 있었다. 이 파일을 책임별로 나누면서,
같은 상황이 다른 컬렉션에서 반복될 때 따를 규칙을 문서에 명시했다.

- 책임표에 **repository 부속 모듈**(`<domain>_<책임>.py`) 행을 추가했다. 진입점
  `<domain>_repository.py`는 "한 컬렉션에 대한 유일한 진입점"이라는 점을 함께 명시했다 —
  부속 모듈로 나눠도 서비스·정제 배치가 보는 메서드 이름·시그니처는 바뀌지 않는다(이번 분해에서
  `src/core/ports/activity_repository.py`의 Protocol은 한 줄도 고치지 않았다).
- "repository가 커지면 책임별 부속 모듈로 나눈다" 절을 새로 두고, `common_activities`의 여섯
  파일 구성을 표로 남겼다. 쿼리 조립을 따로 떼는 이유(조회 경로가 늘 때 필터 규칙이 경로마다
  복제되면 "목록에서는 숨겨지는 문서가 검색에서는 보이는" 불일치가 생긴다)와, 문서 구조 계약
  상수는 부속 모듈이 아니라 `src/core/types/persistence/`에 두는 이유(인덱스 정의처럼 infra
  밖에서도 같은 값을 읽어야 한다)도 함께 적었다.

## 2026-09-18 — v1.2 타입 없는 dict 응답 제거, `typed_response` 규칙을 CI로 강제

"엔드포인트는 타입 없는 `dict`를 반환하지 않는다"는 하드 규칙에 마지막으로 남아 있던 예외
(`GET /raw/{source}/{native_id}`의 `-> dict`)를 없앴다. "소스마다 필드가 달라 타입을 줄 수 없다"는
사정을 문서에 예외로 적는 대신, 타입을 실제로 만들어 코드가 규칙을 지키게 했다 — 예외를 하나
허용하면 그 순간부터 규칙이 아니기 때문이다.

- 소스별 응답 모델은 `src/core/types/persistence/raw/<source>.py`의 dataclass를 단일 진실로 삼아
  `scripts/gen_raw_item_schemas.py`가 `src/shared/generated/raw_item_schemas.py`로 생성한다
  (손으로 11벌 복제하면 반드시 어긋난다 — `RawSource` Enum 코드젠과 같은 방식이고, 드리프트
  테스트 `tests/unit/test_generated_raw_item_schemas.py`가 재생성 누락을 잡는다).
- 그 모델들을 `source` 필드 discriminator로 묶은 판별 유니온 `RawItemResponse`를
  `src/api/schemas/raw.py`가 재수출하고, 라우터는 그 named 모델만 참조한다. dict → 모델 변환은
  presenter(`to_raw_item_response()`)가 `TypeAdapter`로 한다.
- `GET /raw/{source}` 목록의 `items`도 같은 유니온으로 바꿨다. 버전 이력
  (`GET /raw/{source}/{native_id}/versions`)만 저장 문서를 그대로 싣는다 — 저장 메타데이터와 옛
  필드까지 보존하는 것이 raw 이력의 존재 이유라 모델로 좁히면 보존 대상이 응답에서 빠진다.
- 응답 JSON은 바뀌지 않았다. 항목은 `asdict(dataclass)` 결과라 키 구성이 그대로이고, dataclass에
  없는 필드는 애초에 응답에 없었다. `tests/api/test_raw.py` 계약 테스트가 그대로 통과한다.
- `scripts/checks/router_rules.py`에 `typed_response` 규칙(반환 애너테이션 필수, `dict`/`Any` 금지,
  `response_model=` 필수, 본문 없는 `-> None` 204는 예외)을 추가하고 위반 0을 확인한 뒤
  `DEFAULT_RULES`에 넣어 CI·pre-commit에서 항상 돌게 했다.

## 2026-09-18 — v1.1 응답 분리 패턴을 라우터 전체로 확산, 규칙을 CI로 강제

`activities.py`에만 적용돼 있던 presenter/responses/params 분리를 나머지 라우터 5개
(`crawl_jobs`, `source_configs`, `raw`, `dashboard`, `metrics`)에 그대로 적용했다. 각 라우터가
갖고 있던 `_to_read_model()`·`_NOT_FOUND_RESPONSE` 같은 모듈 내부 정의는
`src/api/presenters/<도메인>_presenter.py`와 `src/api/responses/<라우터>.py`로 옮겼고, 에러 응답
문서화는 전부 기존 `responses/common.py`의 `problem_response()`를 재사용한다. 이 과정에서
`source_configs`/`dashboard`가 쓰던 `# type: ignore` 4곳이 presenter의 명시적 변환으로 사라졌다.

`params/`는 확산 대상에서 조건부다 — 설명·제약이 길어 시그니처에서 빼낼 값이 있는 라우터에만
둔다는 기준을 문서에 명시했다(`raw.py`의 `Query(default=1, ge=1)`은 옮겨도 읽기가 나아지지 않아
그대로 뒀다). 빈 모듈이나 별칭 하나짜리 모듈은 만들지 않는다.

위반이 0이 된 뒤 `scripts/checks/router_rules.py`의 `DEFAULT_RULES`에 `response_construction`과
`responses_doc`을 추가해, 이 규칙이 CI·pre-commit에서 항상 검사되도록 했다(그 전까지는 구현만
돼 있고 꺼져 있었다). 신규 도메인을 추가할 때 만들 파일 목록도 "필수/조건부"를 구분한 표로
바꿨다. 라우터별 presenter에는 `tests/unit/test_<도메인>_presenter.py` 단위 테스트가 짝으로
붙는다(22건 추가). openapi.json의 경로·파라미터·응답 스키마 구조는 바뀌지 않았다 — 티켓 코드를
저장소 내부 근거로 바꿔 쓴 description 문자열 5곳만 달라졌다.

## 2026-09-18 — "라우터에 pydantic 모델 인라인 정의 금지"를 하드 규칙으로 명문화

`activities.py`/`raw.py`/`crawl_jobs.py`/`source_configs.py` 4개 라우터는 처음부터 요청/응답
pydantic 모델을 각각 `src/api/schemas/<domain>.py`에 두는 패턴을 지켜왔지만, 이 패턴은 문서에
"관찰된 패턴"으로만 적혀 있었지 강제되지는 않았다. 그 사이 두 라우터가 여기서 벗어났다:

- `dashboard.py`가 `SourceDashboardSummary`/`DashboardSourcesResponse`를 라우터 파일 안에
  인라인으로 정의하고 있었다.
- `metrics.py`는 아예 pydantic 모델 없이 `-> dict`로 엔드포인트를 선언해, OpenAPI 스펙/생성된
  FE SDK 타입에 `/metrics/summary` 응답 구조가 전혀 드러나지 않고 있었다.

두 라우터 모두 `src/api/schemas/dashboard.py`, `src/api/schemas/metrics.py`(신규, `MetricsSummaryResponse`)로
모델을 옮기고 `response_model`/반환 타입을 정확히 선언하도록 고쳤다. 재발을 막기 위해
`docs/layer-responsibilities.md`에 "하드 규칙" 절을 추가하고, 이를 자동으로 강제하는
`scripts/check_router_schema_separation.py`(ast 기반 정적 분석)를 CI `test` 잡에 추가 스텝으로
배선했다 — 라우터 파일에 `BaseModel` 서브클래스가 인라인으로 정의되면 CI가 즉시 실패한다.

## 2026-09-18 — router 행 갱신: `AppError` 중앙 핸들러 도입에 따른 표현 수정

`docs/error-handling-and-logging.md`(같은 날짜 로그 참고)의 `AppError` 계층 + 중앙 예외 핸들러
도입으로, 라우터가 더 이상 `try/except DomainError: raise HTTPException(...)`을 직접 쓰지 않게
됐다 — 레이어별 책임표의 router 행에서 "`HTTPException`"이라는 표현이 실제 코드와 어긋나 함께
갱신했다(도메인 예외를 그대로 전파시키고 중앙 핸들러가 변환한다는 내용으로 수정). 레이어 분리
원칙 자체(서비스/리포지토리는 `fastapi` 모름)는 변경 없음 — `AppError`는 순수 파이썬 `Exception`
서브클래스라 이 원칙과 충돌하지 않는다.

## 2026-09-18 — repository 경로를 `src/infra/repositories/`로 이동하고 service가 Protocol에 의존하게 변경

`src/common/dto/`·`repositories/`·`refinement/`·`generated/`를 재배치하는 대규모 아키텍처 리팩터(`logs/migration.md` 같은 날짜 절 참고)의
일환으로: (1) repository 경로 표기를 전부 새 위치(`src/infra/repositories/`)로 갱신, (2)
새 "port" 레이어 행을 책임표에 추가, (3) service 행에 "repository는 core/ports/의 Protocol
타입으로만 안다"는 제약을 명시, (4) `deps.py` 코드 예시에 서비스 쪽 Port 타입 힌트를 추가하고
"구체 클래스는 deps.py만 안다"는 설명을 덧붙였다. 설계 근거(왜 인터페이스로 분리하는가)는 새
`docs/architecture.md`로 분리했다 — 이 문서는 계속 "어느 레이어에 무엇을 두는가"만 다룬다.
레이어 분리 원칙 자체나 실제 런타임 동작은 전혀 바뀌지 않았다(타입 힌트 레벨 변경).

## 2026-09-18 — presenter / responses / params 레이어 추가, `activities.py`부터 적용

`src/api/routers/activities.py`(224줄)는 라우트 선언 외에 응답 모양을 다루는 코드가 섞여 길어져
있었다: Mongo 문서 → `ActivityRead` 변환(`_to_read_model()`, `opportunity_id` 누락 보정 포함)과
목록/검색 응답 래퍼 조립, `responses=`용 에러 응답 문서화 dict 4개, 여러 줄짜리 설명을 가진 인라인
`Query(...)` 선언. 도메인 객체 → HTTP 응답 DTO 변환을 라우터에서 떼어내는 방향으로 세 레이어로 나눴다:

- `src/api/presenters/activity_presenter.py` — `to_activity_read()`/`to_activity_list_response()`/
  `to_activity_search_response()`(순수 함수, `tests/unit/test_activity_presenter.py`로 단위 테스트).
- `src/api/responses/common.py`(`ResponsesDoc` 타입 별칭 + `problem_response()` 빌더) +
  `src/api/responses/activities.py`(`NOT_FOUND_RESPONSE` 등 상수).
- `src/api/params/activities.py` — 쿼리 파라미터 `Annotated[<타입>, Query(...)]` 별칭. 의존성 클래스
  (`Depends()`로 받는 dataclass) 방식도 검토했지만, 핸들러가 다시 필드를 하나씩 풀어 서비스에 넘겨야 해
  줄 수가 줄지 않고 파라미터 목록이 시그니처에서 보이지 않게 돼 `Annotated` 별칭을 택했다.

구조 변경 단계에서 생성된 openapi.json은 기존과 완전히 같았다(경로 순서·파라미터 이름/순서/기본값/
제약 포함). 같은 작업에서 옮기거나 다시 쓴 docstring·쿼리 파라미터 설명의 요구사항 코드/인터뷰 참조를
지웠기 때문에 `/activities*`의 `description` 문자열만 바뀌었다. `raw.py`/`crawl_jobs.py`/
`source_configs.py`는 아직 옮기지 않았다(본문 "규칙" 절 참고). 이 규칙은 아직 CI로 검사하지 않는다.
`docs/error-handling-and-logging.md`와 `docs/sdk.md`의 예시 코드/참조도 새 위치(`NOT_FOUND_RESPONSE`,
`to_activity_read()`)로 함께 고쳤다.

## 2026-09-18 — 경로 표기 갱신 (잔여 `src/common/` 해체)

`src/common/crawl_runner.py` → `src/core/services/crawl_runner.py`, `src/common/normalize.py` →
`src/core/services/normalize.py`, `src/common/source_registry.py` → `src/collectors/registry.py`
이동(상세 이력은 `logs/migration.md` 같은 날짜 절)에 맞춰 이 문서의 경로 참조를 갱신했다 — 서술하는
동작 자체는 바뀌지 않았다.

## 2026-09-18 — core 레이어 행에서 설정(`config.py`) 책임 제거

설정 계층이 `src/shared/config/`로 옮겨지면서 레이어 책임표의 **core** 행을 고쳤다 —
`src/api/core/*.py`는 DB 연결·로깅·요청 상관관계 ID만 담당하고, 환경변수 읽기는 "모르는 것" 쪽으로
옮겼다. 배경은 [`secrets-and-config.md`](./secrets-and-config.md) 같은 날짜 항목 참고.

## 2026-09-18 — v1.0 헤더 규격 적용과 중앙 핸들러 경로 갱신

`docs/README.md` 규칙 4가 버전이 있는 헤더 규격으로 바뀌어(`logs/README.md` 같은 날짜 절) 이
문서에도 버전 `1.0`을 부여했다. 책임표의 중앙 핸들러 경로도 `src/api/errors.py`에서
`src/api/errors/handlers.py`로 갱신했다(`logs/exceptions.md` 참고) — 레이어 책임 서술 자체는
바뀌지 않았다.

