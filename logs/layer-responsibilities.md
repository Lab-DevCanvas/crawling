# `docs/layer-responsibilities.md` 변경 이력

> 대응 문서: [`../docs/layer-responsibilities.md`](../docs/layer-responsibilities.md). 이 파일은
> 로그다 — 현재 레이어 분리 규칙은 대응 문서를 본다.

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

## 2026-09-18 — repository 경로를 `src/common/repositories/` → `src/infra/repositories/`로 이동,
## service가 구체 클래스 대신 `core/ports/` Protocol에 의존하도록 변경

`src/common/dto/`·`repositories/`·`refinement/`·`generated/`를 GraphNode(sibling 프로젝트) 팀
컨벤션에 맞춰 재배치하는 대규모 아키텍처 리팩터(`logs/migration.md` 같은 날짜 절 참고)의
일환으로: (1) repository 경로 표기를 전부 새 위치(`src/infra/repositories/`)로 갱신, (2)
새 "port" 레이어 행을 책임표에 추가, (3) service 행에 "repository는 core/ports/의 Protocol
타입으로만 안다"는 제약을 명시, (4) `deps.py` 코드 예시에 서비스 쪽 Port 타입 힌트를 추가하고
"구체 클래스는 deps.py만 안다"는 설명을 덧붙였다. 설계 근거(왜 인터페이스로 분리하는가)는 새
`docs/architecture.md`로 분리했다 — 이 문서는 계속 "어느 레이어에 무엇을 두는가"만 다룬다.
레이어 분리 원칙 자체나 실제 런타임 동작은 전혀 바뀌지 않았다(타입 힌트 레벨 변경).

## 2026-09-18 — 경로 표기 갱신 (잔여 `src/common/` 해체)

`src/common/crawl_runner.py` → `src/core/services/crawl_runner.py`, `src/common/normalize.py` →
`src/core/services/normalize.py`, `src/common/source_registry.py` → `src/collectors/registry.py`
이동(상세 이력은 `logs/migration.md` 같은 날짜 절)에 맞춰 이 문서의 경로 참조를 갱신했다 — 서술하는
동작 자체는 바뀌지 않았다.
