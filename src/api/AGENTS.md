# `src/api/` — FastAPI 서버 계층

> 버전: 1.6 · 최종 갱신: 2026-11-22
> 역할/범위: 이 폴더 안에서 파일을 만들거나 고칠 때의 판단 기준만 담는다. 저장소 전체 규칙·명령어·
> 체크리스트는 루트 [`AGENTS.md`](../../AGENTS.md), 레이어별 책임의 상세 정의는
> [`docs/layer-responsibilities.md`](../../docs/layer-responsibilities.md)가 갖는다.

## 이 폴더의 책임

HTTP로 들어온 요청을 파싱해 비즈니스 규칙을 태우고, 그 결과를 응답 스키마로 바꿔 돌려주는 일만
한다. 요청은 `routers → services → src/core/ports/의 Protocol`로 내려가고, 응답은
`presenters → routers`로 올라온다. 구체 repository를 실제로 만드는 곳은 `deps.py` 하나뿐이고,
서비스는 자기가 무엇에 연결됐는지 모른다. `main.py`는 앱 구성(미들웨어·라우터·예외 핸들러 등록)만
담당하고, 그때 쓰는 기반 설비는 `middleware/`(모든 요청이 지나가는 처리)와 공용 바닥의
`src/shared/observability/logging_setup.py`(기동 시 1회 로깅 구성)에 있다. 로깅 구성이 이 폴더에
없는 이유: 배치 컨테이너도 같은 모양으로 적어야 알림이 들고 온 추적 식별자로 그 기계의 줄을
거를 수 있고, 배치는 `src/api/` 안의 자리를 부르지 않는다.

## 인증·인가는 어디에 사는가

`auth/`가 둘로 나뉜다 — `transport.py`는 "토큰이 요청의 어디에 실려 오는가"만 알고,
`dependencies.py`는 그것을 검증해 호출자와 역할을 확정한다. 정책(세션 수명·역할 판정)은
`src/core/services/account/`가 갖고 구현(서명·저장소)은 `src/infra/`가 갖는다.

| 하려는 일 | 어디에 | 주의 |
|---|---|---|
| 로그인한 사람만 쓰게 한다 | 경로에 `Depends(require_caller)` | 기능 스위치와 **무관하게** 항상 막힌다 |
| 운영자만 쓰게 한다 | 라우터 전체면 `main.py`, 일부 메서드면 그 라우터의 `OPERATOR_ONLY` | 스위치가 꺼져 있으면 통과한다(지금의 의도된 상태) |
| 토큰을 꺼낸다 | **직접 꺼내지 않는다** | `auth/transport.py` 하나만 헤더를 본다 — 검사기가 강제한다 |
| 새 엔드포인트를 더한다 | 위 둘 중 하나로 분류한다 | 분류하지 않으면 `tests/unit/test_operator_switch.py`가 실패한다 |

**새 엔드포인트를 분류하지 않으면 스위치를 켜도 보호되지 않는다.** 그 사실은 누가 그 경로를
호출해 보기 전까지 드러나지 않으므로, 분류 목록을 실제 엔드포인트 집합과 양방향으로 맞춰 보는
테스트가 그것을 막는다. 설계의 근거 전체는
[`docs/accounts-and-auth.md`](../../docs/accounts-and-auth.md)가 소유한다.

## 이 폴더에서 절대 하지 말 것

- 라우터 파일 안에 `class Foo(BaseModel)`을 정의하지 않는다 → `schemas/`.
- 핸들러 안에서 `XxxResponse(...)`를 조립하지 않는다 → `presenters/`의 순수 함수.
- `responses=`에 넘길 dict를 라우터에 인라인으로 쓰지 않는다 → `responses/`의 상수(`responses/common.py`의 `problem_response()`로 만든다).
- `raise HTTPException(...)` 금지. 도메인 예외(`src/shared/errors/`)를 그대로 전파시키고 중앙 핸들러(`errors/handlers.py`)가 변환한다. 라우터에 `try/except`를 두지 않는다.
- 타입 없는 반환 금지. 반환 애너테이션과 `response_model=` 둘 다 named 모델이어야 한다(응답 본문이 없는 204 핸들러만 `-> None` + `response_model` 생략).
- `services/`에서 `fastapi`·`pymongo`·`bson`·`src.infra`·`src.api.routers`를 import하지 않는다. 서비스는 Port만 안다.
- `services/`에서 AI 공급자 SDK(`anthropic`·`openai` 등)를 import하거나 공급자 주소를 적지 않는다. AI가 필요하면 `src/core/ports/`의 Port를 주입받는다 — 어느 공급자인지 몰라야 공급자를 바꿀 때 이 폴더를 고치지 않는다. 구현은 `src/infra/`에 두고 조립은 `deps.py`가 한다([`docs/architecture.md`](../../docs/architecture.md) "정책이 끼는 의존은 계약을 두 겹으로 나눈다").
- `routers/`에서 `pymongo`·`bson`·`src.infra`를 import하지 않는다.
- `os.environ`을 직접 읽지 않는다 → `from src.shared.config import get_settings`.
- 예외 클래스를 서비스 파일 안에서 새로 정의하지 않는다 → `src/shared/errors/<도메인>.py`.
- repository를 이 폴더에 만들지 않는다 → `src/infra/repositories/`(배치 스크립트도 같은 클래스를 쓴다).
- 빈 모듈이나 별칭 하나짜리 `params/` 모듈을 만들지 않는다 — 시그니처에서 빼낼 값이 실제로 있을 때만 만든다.
- 라우터나 서비스에서 `request.headers`로 토큰을 꺼내지 않는다 → `auth/transport.py`. 꺼내는 자리가 둘이 되면 쿠키로 옮길 때 한 곳이 옛 방식으로 남는다.
- 토큰에 역할이나 권한을 싣지 않는다 — 실으면 권한을 뺏어도 만료까지 그대로 남는다. 역할은 매 요청 저장소에서 읽는다.
- `/accounts/{account_id}/...` 같은 경로를 만들지 않는다 → `me`. 식별자를 경로로 받으면 "남의 것을 넣으면 어떻게 되는가"를 모든 경로에서 확인해야 한다.

## 새 엔드포인트를 추가할 때 무엇을 만드는가

만들어야 할 산출물의 전체 목록(필수/조건부)은
[`docs/layer-responsibilities.md`](../../docs/layer-responsibilities.md)가 소유한다 — 여기서 다시
나열하지 않는다. 도메인을 통째로 새로 만들면 "신규 도메인(예: `job`, `government-policy` 전용
API)을 추가할 때" 표를, 이미 있는 라우터에 경로 하나를 덧붙이면 "기존 라우터에 엔드포인트 하나만
추가할 때" 표를 본다. 그 표를 그대로 따르고, 기존 `activity` 묶음을 복제해 이름만 바꾼다(패턴
통일이 목적이므로 다르게 짜지 않는다).

이 폴더에서 특히 놓치기 쉬운 한 줄만 여기서도 짚는다 — **새 라우터는 `main.py`의 import 목록과
`app.include_router(...)`에 반드시 등록한다** — 다만 **그 라우터가 속한 앱**에 등록한다. 이 패키지에는 앱이 둘 있다(운영 `src/api/main.py`, 평가 작업대 `src/api/workbench.py`). 작업대 라우터를 운영 앱에 등록하면 공개 스펙에 작업대 경로가 새어 앱을 가른 이유가 무너진다. 어느 앱에도 등록되지 않은 라우터는 `tests/unit/test_router_registration.py`가 막는다(두 앱을 모두 본다). 등록하지 않으면 엔드포인트가 앱에 아예 없고,
앱에 없으니 `openapi.json`도 그대로라 드리프트 검사가 조용히 통과한다(그 근거와 대처는 위 링크한
표 바로 아래 경고가 소유한다).

## 이 폴더에 적용되는 검사

- `python scripts/check_router_schema_separation.py` — `routers/`의 레이어 규칙 전부.
- `python scripts/check_layer_imports.py` — `src/api/` **전 계층**(`routers/`·`services/`·`presenters/`·`schemas/`·`responses/`·`params/`·`errors/`·`middleware/`)의 금지 import. 대상이 아닌 것은 `main.py`와 `deps.py` 둘뿐이다 — 각각 앱 조립 지점과 의존성 배선 지점이라 구체 구현을 알아야 하고, 그래서 "무엇을 모르는가"로 규정할 대상이 없다(그 이유는 검사기 자신이 적고 있다). `src/` 아래에 규칙도 비대상 등록도 없는 `.py`가 생기면 그 자체가 위반으로 보고되므로, 새 폴더를 만들었다면 그 폴더의 규칙을 정하기 전까지 이 검사가 실패한다.
- `tests/unit/test_openapi_spec.py` — 코드와 `openapi.json`의 드리프트.
- `tests/unit/test_operator_switch.py` — 모든 엔드포인트가 운영자용·로그인 필요·공개 중 하나로 분류돼 있는지(양방향)와 스위치의 켬/끔 동작.
- `python scripts/check_token_transport.py` — 이 폴더에서 요청 헤더를 직접 들여다보는 것. 동작 테스트는 응답이 같으면 통과하므로 "지금 토큰을 어떻게 꺼내는가"를 보지 못한다.
- `python scripts/check_profile_minimization.py` — 요청 모델에 받지 않기로 한 값의 자리가 생기는 것(도메인 타입·관계형 테이블과 함께 본다).
- pre-commit `openapi-drift` / `api-docs-drift` 훅이 `src/api/` 변경 시 자동으로 돈다.

## 관련 문서

- [`docs/layer-responsibilities.md`](../../docs/layer-responsibilities.md) — 레이어별 책임표, 라우터 하드 규칙의 본문
- [`docs/architecture.md`](../../docs/architecture.md) — Port 패턴과 조립 지점
- [`docs/error-handling-and-logging.md`](../../docs/error-handling-and-logging.md) — 예외 → HTTP 응답 매핑, 로깅
- [`docs/exceptions.md`](../../docs/exceptions.md) — 예외 카탈로그
- [`docs/accounts-and-auth.md`](../../docs/accounts-and-auth.md) — 계정·인증·인가 설계의 단일 진실 문서
- [`docs/operations-api.md`](../../docs/operations-api.md) — `/dashboard`·`/metrics` 필드 계산 근거
- [`docs/testing.md`](../../docs/testing.md) — 라우터 테스트 최소 기준
