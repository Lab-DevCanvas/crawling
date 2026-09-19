# `src/api/` — FastAPI 서버 계층

> 버전: 1.1 · 최종 갱신: 2026-09-19
> 역할/범위: 이 폴더 안에서 파일을 만들거나 고칠 때의 판단 기준만 담는다. 저장소 전체 규칙·명령어·
> 체크리스트는 루트 [`AGENTS.md`](../../AGENTS.md), 레이어별 책임의 상세 정의는
> [`docs/layer-responsibilities.md`](../../docs/layer-responsibilities.md)가 갖는다.

## 이 폴더의 책임

HTTP로 들어온 요청을 파싱해 비즈니스 규칙을 태우고, 그 결과를 응답 스키마로 바꿔 돌려주는 일만
한다. 요청은 `routers → services → src/core/ports/의 Protocol`로 내려가고, 응답은
`presenters → routers`로 올라온다. 구체 repository를 실제로 만드는 곳은 `deps.py` 하나뿐이고,
서비스는 자기가 무엇에 연결됐는지 모른다. `main.py`는 앱 구성(미들웨어·라우터·예외 핸들러 등록)만
담당하고, 그때 쓰는 기반 설비는 `logging_setup.py`(기동 시 1회 로깅 구성)와 `middleware/`(모든
요청이 지나가는 처리)에 있다.

## 이 폴더에서 절대 하지 말 것

- 라우터 파일 안에 `class Foo(BaseModel)`을 정의하지 않는다 → `schemas/`.
- 핸들러 안에서 `XxxResponse(...)`를 조립하지 않는다 → `presenters/`의 순수 함수.
- `responses=`에 넘길 dict를 라우터에 인라인으로 쓰지 않는다 → `responses/`의 상수(`responses/common.py`의 `problem_response()`로 만든다).
- `raise HTTPException(...)` 금지. 도메인 예외(`src/shared/errors/`)를 그대로 전파시키고 중앙 핸들러(`errors/handlers.py`)가 변환한다. 라우터에 `try/except`를 두지 않는다.
- 타입 없는 반환 금지. 반환 애너테이션과 `response_model=` 둘 다 named 모델이어야 한다(응답 본문이 없는 204 핸들러만 `-> None` + `response_model` 생략).
- `services/`에서 `fastapi`·`pymongo`·`bson`·`src.infra`·`src.api.routers`를 import하지 않는다. 서비스는 Port만 안다.
- `routers/`에서 `pymongo`·`bson`·`src.infra`를 import하지 않는다.
- `os.environ`을 직접 읽지 않는다 → `from src.shared.config import get_settings`.
- 예외 클래스를 서비스 파일 안에서 새로 정의하지 않는다 → `src/shared/errors/<도메인>.py`.
- repository를 이 폴더에 만들지 않는다 → `src/infra/repositories/`(배치 스크립트도 같은 클래스를 쓴다).
- 빈 모듈이나 별칭 하나짜리 `params/` 모듈을 만들지 않는다 — 시그니처에서 빼낼 값이 실제로 있을 때만 만든다.

## 새 엔드포인트를 추가할 때 무엇을 만드는가

기존 `activity` 묶음을 복제해 이름만 바꾸는 것이 표준이다(패턴 통일이 목적이므로 다르게 짜지 않는다).

| 파일 | 필수 여부 |
|---|---|
| `schemas/<domain>.py` — 요청/응답 pydantic 모델 | 필수 |
| `src/core/ports/<domain>_repository.py` + `src/infra/repositories/<domain>_repository.py` | 필수 |
| `services/<domain>_service.py` — Port를 주입받는다 | 필수 |
| `presenters/<domain>_presenter.py` — 문서 → 응답 모델 변환(순수 함수) | 필수 |
| `routers/<리소스 복수형>.py` — 데코레이터 + 얇은 핸들러 + docstring | 필수 |
| `deps.py`에 provider 함수 추가 | 필수 |
| `responses/<라우터명>.py` | 200 외 상태코드를 문서화하는 엔드포인트가 하나라도 있으면 |
| `params/<라우터명>.py` | 설명·제약이 길어 시그니처에서 빼낼 쿼리 파라미터가 있으면 |
| `src/shared/errors/<도메인>.py`에 예외 추가 | 새 실패 상황이 생기면 |
| `tests/api/test_<리소스>.py`(happy-path 1 + 실패 1) + `tests/unit/test_<domain>_presenter.py` | 필수 |

그리고 **반드시** `python scripts/gen_openapi_spec.py`와 `python scripts/gen_api_docs.py`를 돌려
생성물을 함께 커밋한다. 새 엔드포인트는 `sdk/scripts/gen-sdk.mjs`의 매핑 등록도 필요하다
([`docs/sdk.md`](../../docs/sdk.md)).

## 이 폴더에 적용되는 검사

- `python scripts/check_router_schema_separation.py` — `routers/`의 레이어 규칙 전부.
- `python scripts/check_layer_imports.py` — `routers/`·`services/`·`presenters/`·`schemas/`의 금지 import.
- `tests/unit/test_openapi_spec.py` — 코드와 `openapi.json`의 드리프트.
- pre-commit `openapi-drift` / `api-docs-drift` 훅이 `src/api/` 변경 시 자동으로 돈다.

## 관련 문서

- [`docs/layer-responsibilities.md`](../../docs/layer-responsibilities.md) — 레이어별 책임표, 라우터 하드 규칙의 본문
- [`docs/architecture.md`](../../docs/architecture.md) — Port 패턴과 조립 지점
- [`docs/error-handling-and-logging.md`](../../docs/error-handling-and-logging.md) — 예외 → HTTP 응답 매핑, 로깅
- [`docs/exceptions.md`](../../docs/exceptions.md) — 예외 카탈로그
- [`docs/operations-api.md`](../../docs/operations-api.md) — `/dashboard`·`/metrics` 필드 계산 근거
- [`docs/testing.md`](../../docs/testing.md) — 라우터 테스트 최소 기준
