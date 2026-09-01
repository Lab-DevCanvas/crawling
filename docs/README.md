# docs/ — 팀 코드·디렉토리 표준 문서 목차

> **이 문서의 역할/범위**: `Project/crawling` 저장소의 모든 표준 문서(디렉토리 구조, 레이어 책임,
> MongoDB 스키마, collector 연동, 에러 처리·로깅, 테스트, 설정/비밀관리, Docker, 마이그레이션)의
> 목차이자, 앞으로 문서를 추가/수정할 때 지켜야 할 작성 원칙을 정의한다. 실제 구현 방법이나 코드
> 예시는 각 개별 문서에 있다 — 이 문서는 "어디에 무엇이 있는지"만 안내한다.
>
> **작성일**: 2026-08-24 · **최종 갱신**: 2026-09-01 · **버전**: 1.5.0

## 왜 이 문서들이 존재하는가

`Project/crawling`은 원래 데이터 수집(crawling) 모듈만 있던 저장소였다가, FastAPI API 서버 +
MongoDB 저장 계층이 같은 저장소(모노레포)에 합쳐지면서 구조가 커졌다. 팀원이나 다른 AI 에이전트가
매번 코드를 처음부터 다시 읽고 패턴을 추측하지 않도록, "어디에 무엇을 어떤 형태로 쓰는지"를 실제
코드 예시와 함께 여기 확정해둔다. **여기 적힌 규칙은 권장안이 아니라 확정된 표준이다** — 다르게
하고 싶으면 코드를 먼저 바꾸지 말고 이 문서부터 논의해서 고친다.

## 목차

| 문서 | 다루는 내용 |
|---|---|
| [`coding-standards.md`](./coding-standards.md) | 네이밍, 에러 처리·로깅·docstring 기본 원칙, 의존성/환경변수 관리 |
| [`directory-structure.md`](./directory-structure.md) | `src/` 기반 전체 디렉토리 트리, 폴더별 역할, 네이밍 규칙 |
| [`layer-responsibilities.md`](./layer-responsibilities.md) | FastAPI 레이어(router/service/repository/schema 등) 책임 분리 |
| [`mongodb-schema.md`](./mongodb-schema.md) | raw 컬렉션 vs 통합 common 컬렉션, 중복 방지 키, 필드 예시 |
| [`collector-integration.md`](./collector-integration.md) | 기존 `BaseCollector` 재사용 방식, 신규 collector 추가 절차, API/cron 연동 |
| [`error-handling-and-logging.md`](./error-handling-and-logging.md) | collector·API 양쪽의 예외 처리 규칙, 로깅 포맷/레벨, 실패 격리 패턴 |
| [`testing.md`](./testing.md) | 테스트 디렉토리 구조, mongomock 기반 최소 테스트 케이스 |
| [`secrets-and-config.md`](./secrets-and-config.md) | `.env` / Infisical 규칙 |
| [`docker.md`](./docker.md) | `Dockerfile` / `docker-compose.yml` 사용법과 범위 |
| [`deployment-gcp.md`](./deployment-gcp.md) | 실제 배포(GCP Compute Engine e2-micro Always Free VM + OS cron), 팀원 접속 정보 |
| [`sdk.md`](./sdk.md) | FE SDK(`sdk/`) 코드젠·npm 배포 자동화, 상시 서버 검증(GitHub Actions) |
| [`migration.md`](./migration.md) | 기존 flat 구조 → `src/` 구조로 옮긴 실제 이력과 남은 다음 단계 |

## 문서 작성 원칙 (신규 문서를 추가할 때도 지킬 것)

1. **모든 문서는 최상단에 "이 문서의 역할/범위"를 명시한다.** 목차만 보지 않고 문서 하나만 열어도
   무엇을 다루는지 바로 알 수 있어야 한다.
2. **모든 문서는 최상단에 작성일·최종 갱신일·버전을 명시한다** (아래 "문서 버전 규칙" 참고). 이
   셋이 없는 `docs/*.md` 파일은 미완성으로 간주한다.
3. **원칙만 적지 않고 실제 코드/예시를 포함한다.** "이렇게 하세요"보다 "이 코드가 실제로 그렇게
   되어 있다"를 보여준다 — 재해석 여지를 줄이는 것이 문서 분량보다 우선이다.
4. **문서는 항목별로 분리한다.** 하나의 거대한 문서에 모든 걸 몰아넣지 않는다 — 필요한 부분만 찾아
   읽을 수 있게 파일을 쪼갠다. 에러 처리나 로깅처럼 "사소해 보이지만 코드 전반에 스며드는" 항목도
   빠뜨리지 않고 별도 문서로 둔다.
5. **코드가 바뀌면 문서도 같은 작업에서 함께 갱신한다** (`docs/coding-standards.md` §6-1과 동일한 원칙).
   문서와 코드가 어긋난 걸 발견하면 사용자에게 알리고 고칠지 확인한다. 내용을 갱신할 때는 "최종
   갱신"일과 버전(아래 규칙)도 함께 올린다.
6. **문서 간에는 상대경로 링크로 연결한다** (`[제목](./파일명.md)`) — 목차(`docs/README.md`)와
   최상위 `README.md` 양쪽에서 항상 도달 가능해야 한다.

## 문서 버전 규칙

- 형식: `MAJOR.MINOR.PATCH` (예: `1.0.0`). 신규 문서는 `1.0.0`으로 시작한다.
- **MAJOR**: 문서가 다루는 범위나 결론이 뒤집히는 변경(예: dedup 키 규칙 자체가 바뀜).
- **MINOR**: 새 절/예시가 추가되거나 내용이 눈에 띄게 보강됨(예: 놓쳤던 항목을 새로 문서화).
- **PATCH**: 오탈자, 링크 수정, 표현 다듬기 등 내용상 결론이 바뀌지 않는 수정.
- 날짜는 `YYYY-MM-DD`. "작성일"은 그 문서가 처음 생긴 날짜로 고정하고 바꾸지 않는다 — 변경 이력은
  "최종 갱신"과 버전 번호로만 추적한다.

## 최상위 진입점

- [`../README.md`](../README.md) — 저장소 최상위 README. "표준 문서" 섹션에서 이 목차로 연결된다.
- [`coding-standards.md`](./coding-standards.md) — 이 저장소 안에 있는 네이밍/에러처리/로깅/docstring
  규칙(§1·§4~§8은 여전히 살아있는 규칙). §2·§3(디렉토리 구조, `BaseCollector`)는 이 `docs/` 문서
  세트로 이전되어 더 구체화됐다 — 어긋나면 이 목차의 다른 문서 쪽이 최신이다.

> **저장소 밖 문서를 인용하지 않는다.** `PROJECT.md` 등 `Project/crawling` 바깥(로컬 전용 작업
> 관리 문서)에 있는 파일은 이 저장소만 clone하는 다른 개발자/에이전트가 볼 수 없다. 이 `docs/`
> 문서 세트와 `docs/coding-standards.md`는 항상 저장소 **안**의 파일만 근거로 삼는다 — 저장소
> 밖 문서가 필요한 배경 설명이면, 그 내용을 요약해 저장소 안으로 복사해온다.
