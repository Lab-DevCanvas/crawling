# `src/shared/` — 전 계층 공용 최하위 계층

> 버전: 1.1 · 최종 갱신: 2026-11-22
> 역할/범위: 이 폴더 안에서 파일을 만들거나 고칠 때의 판단 기준만 담는다. 저장소 전체 규칙·명령어·
> 체크리스트는 루트 [`AGENTS.md`](../../AGENTS.md)가 갖는다.

## 이 폴더의 책임

어느 계층이 import해도 계층 방향이 뒤집히지 않는 cross-cutting 코드만 둔다. 넷뿐이다 —
`config/`는 환경변수를 읽는 유일한 진입점(`Settings` + `get_settings()`), `errors/`는 전 계층이
공유하는 예외 계층(순수 파이썬이라 API 서버 없이 실행되는 모듈도 쓴다), `observability/`는 로그의
모양·레벨을 고르는 자리와 추적 식별자, `generated/`는 여러 계층이 함께 참조하는 코드젠 산출물이다.
의존 방향은 `api`/`core`/`infra`/`collectors` → `shared` 한 방향이므로, 이 폴더는 **다른 계층을
import하지 않는다.**

`observability/`가 여기 있는 이유: 로그 모양을 고르는 자리를 `src/api/` 안에 두면 **배치
컨테이너가 그것을 부를 수 없다.** 실제로 그 동안 배치 컨테이너의 줄에는 추적 식별자도 없고
JSON도 아니어서, 알림이 들고 온 글자로 그 기계의 로그를 거를 수 없었다.

## 이 폴더에서 절대 하지 말 것

- 다른 계층(`src.api`, `src.core`, `src.infra`, `src.collectors`)을 import하지 않는다. 예외 메시지에 도메인 데이터가 필요하면 호출부가 생성자 인자로 넘긴다.
- `fastapi`를 import하지 않는다 — 예외 하나 때문에 배치·수집 모듈이 웹 프레임워크에 묶인다.
- 예외를 HTTP 응답으로 바꾸는 코드를 여기 두지 않는다 → `src/api/errors/`.
- `errors/__init__.py`에서 re-export하지 않는다 — 예외를 가져오는 경로는 항상 `from src.shared.errors.<도메인> import <예외>` 하나다.
- 한 상황에 계층별로 다른 예외를 만들지 않는다 — 같은 상황이면 같은 예외를 던진다.
- `generated/` 안의 파일을 손으로 고치지 않는다. 생성 스크립트를 고치고 재생성한다.
- `Settings`에 특정 계층에만 필요한 상수나 비즈니스 규칙을 넣지 않는다. 외부 규격상 고정된 값도 넣지 않는다(그건 `src/collectors/constants.py`).
- `Settings` 필드를 추가하면서 `.env.example` 키를 빠뜨리지 않는다(둘은 1:1이다).

## 새 파일을 어디에 만드는가

| 만들려는 것 | 위치 | 함께 해야 할 것 |
|---|---|---|
| 새 환경변수 | `config/settings.py`의 `Settings` 필드 | `.env.example`에 키 추가(값 없이). 실행 정책값이면 [`docs/collector-integration.md`](../../docs/collector-integration.md) §2-1 표도 갱신 |
| 새 도메인의 예외 | `errors/<도메인>.py` | `base.py`의 상태코드별 서브클래스를 상속, [`docs/exceptions.md`](../../docs/exceptions.md) 표에 행 추가 |
| 새 상태코드 계열 | `errors/base.py`에 구체 서브클래스 | `src/api/errors/handlers.py`가 `AppError` 하나로 받으므로 핸들러 변경은 불필요 |
| 새 코드젠 산출물 | `generated/<name>.py` + `scripts/gen_<name>.py` | `.pre-commit-config.yaml`에 드리프트 훅, `tests/unit/`에 재생성 일치 테스트 |
| 로그·추적에 관한 공용 설비 | `observability/<name>.py` | 부르는 자리는 **각 프로세스의 진입점**이다(두 앱의 기동 수명과 각 배치 스크립트의 `main()`). 한 쪽만 부르면 그 쪽 로그만 거를 수 있고, 그 사실은 그 줄을 찾을 때가 되어서야 드러난다 |

## 이 폴더에 적용되는 검사

- `tests/unit/test_env_example_alignment.py` — `Settings` 필드와 `.env.example` 키의 1:1 정렬.
- `tests/unit/test_generated_source_enum.py` / `test_generated_raw_item_schemas.py` — 생성물 재생성 누락.
- pre-commit `source-enum-drift` / `raw-item-schemas-drift` 훅.
- 커버리지 집계에서 `src/shared/generated/*`는 제외된다(생성물이라 직접 테스트하지 않는다).

## 관련 문서

- [`docs/secrets-and-config.md`](../../docs/secrets-and-config.md) — `.env` 규칙, `Settings` 단일 진입점, 비밀값 주입
- [`docs/exceptions.md`](../../docs/exceptions.md) — 예외 카탈로그와 배치 규칙
- [`docs/error-handling-and-logging.md`](../../docs/error-handling-and-logging.md) — 예외를 어디서 잡고 무엇으로 바꾸는지
- [`docs/coding-standards.md`](../../docs/coding-standards.md) §8 — 환경변수 기본 원칙
