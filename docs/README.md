# docs/ — 팀 코드·디렉토리 표준 문서 목차

> 버전: 1.7 · 최종 갱신: 2026-09-20
> 역할/범위: 이 저장소의 모든 표준 문서(디렉토리 구조, 레이어 책임, MongoDB 스키마, collector 연동,
> 데이터 정제, 예외·에러 처리·로깅, 테스트, 설정/비밀관리, Docker, 배포, CI/CD, SDK, 운영 API,
> 현재 제약)의 목차이자, 앞으로 문서를 추가/수정할 때 지켜야 할 작성 원칙을 정의한다. 실제 구현 방법이나 코드 예시는 각 개별 문서에
> 있다 — 이 문서는 "어디에 무엇이 있는지"만 안내한다.

## 왜 이 문서들이 존재하는가

이 저장소에는 데이터 수집(collector) 계층, FastAPI API 서버, MongoDB 저장 계층이 하나의
모노레포로 함께 들어 있다. 팀원이나 다른 AI 에이전트가 매번 코드를 처음부터 다시 읽고 패턴을
추측하지 않도록, "어디에 무엇을 어떤 형태로 쓰는지"를 실제 코드 예시와 함께 여기 확정해둔다. **여기 적힌 규칙은 권장안이 아니라 확정된 표준이다** — 다르게
하고 싶으면 코드를 먼저 바꾸지 말고 이 문서부터 논의해서 고친다.

## 목차

| 문서 | 다루는 내용 |
|---|---|
| [`coding-standards.md`](./coding-standards.md) | 네이밍, 에러 처리·로깅·docstring 기본 원칙, 의존성/환경변수 관리 |
| [`directory-structure.md`](./directory-structure.md) | `src/` 기반 전체 디렉토리 트리, 폴더별 역할, 네이밍 규칙 |
| [`layer-responsibilities.md`](./layer-responsibilities.md) | FastAPI 레이어(router/service/repository/schema/presenter 등) 책임 분리 |
| [`architecture.md`](./architecture.md) | `core/ports/` 의존성 역전 패턴(서비스가 repository 구체 클래스 대신 추상 인터페이스에 의존)와 저장소 전체 레이어 구성 |
| [`mongodb-schema.md`](./mongodb-schema.md) | raw 컬렉션 vs 통합 common 컬렉션, 중복 방지 키, 필드 예시 |
| [`data-refinement.md`](./data-refinement.md) | AI 데이터 정제 파이프라인 — 텍스트 추출·구조화 추출·값 정규화·카테고리 재분류·자격조건 구조화·교차 출처 중복 병합, AI 호출 공통 래퍼(프롬프트 인젝션 방어 포함) |
| [`collector-integration.md`](./collector-integration.md) | 기존 `BaseCollector` 재사용 방식, 신규 collector 추가 절차, API/cron 연동 |
| [`error-handling-and-logging.md`](./error-handling-and-logging.md) | collector·API 양쪽의 예외 처리 규칙, 로깅 포맷/레벨, 실패 격리 패턴, RFC 9457 에러 응답 포맷 |
| [`exceptions.md`](./exceptions.md) | 예외 클래스 전체 카탈로그(상태코드·에러코드), `src/shared/errors/` 배치 규칙, 새 예외 추가 절차 |
| [`testing.md`](./testing.md) | 테스트 디렉토리 구조, mongomock 기반 최소 테스트 케이스 |
| [`secrets-and-config.md`](./secrets-and-config.md) | `.env` / Infisical 규칙 |
| [`docker.md`](./docker.md) | `Dockerfile` / `docker-compose.yml` 사용법과 범위 |
| [`deployment-gcp.md`](./deployment-gcp.md) | 실제 배포(GCP Compute Engine e2-micro Always Free VM + OS cron), 팀원 접속 정보 |
| [`ci-cd.md`](./ci-cd.md) | GitHub Actions 워크플로 4개, 커밋 전 로컬 검사(pre-commit), lint/타입/커버리지/정적 검사 도구 |
| [`sdk.md`](./sdk.md) | FE SDK 설치·사용법, `sdk/` 코드젠·npm 배포 자동화, 상시 서버 검증(GitHub Actions) |
| [`operations-api.md`](./operations-api.md) | 운영 조회 API 두 개(`GET /dashboard/sources`, `GET /metrics/summary`) — 왜 필요한가와 각 필드의 계산 근거 |
| [`limitations.md`](./limitations.md) | 지금 못 하는 것과 그 이유 — 실행 조건이 없어 막힌 것(API 키·정제 배치·임베딩·인증·서버 주소)과 아직 구현하지 않은 것(collector `fetch_all()` 등), 코드에서 확인하는 법 |
| [`api-reference.md`](./api-reference.md) | `openapi.json`으로부터 자동 생성된 엔드포인트/스키마 목록 — 손으로 고치지 않음 |

과거 변경 이력(무엇을 언제 왜 바꿨는지)은 이 목차에 없다 — 아래 "이력은 `logs/`에 있다" 참고.

## 문서 작성 원칙 (신규 문서를 추가할 때도 지킬 것)

1. **모든 문서는 최상단에 "이 문서의 역할/범위"를 명시한다.** 목차만 보지 않고 문서 하나만 열어도
   무엇을 다루는지 바로 알 수 있어야 한다.
2. **모든 문서는 "현재 상태"만 결정론적으로 서술한다.** 언제 읽어도 같은 결론에 도달해야 한다 —
   "예전엔 A였다가 B로 바뀌었다" 같은 시간에 따른 변경 서사, 실행 이력, 날짜별 의사결정 과정은
   문서 본문에 넣지 않는다. 다른 개발자(또는 에이전트)가 문서를 열었을 때 과거 맥락과 섞이지 않고
   지금 사실만 바로 파악하는 것이 목적이다. "왜 이 설계를 선택했는가"라는 현재 설계의 근거는
   현재형으로 남기되(예: "GCP e2-micro를 쓰는 이유는 무료 티어이면서 OS cron을 그대로 쓸 수 있는
   실제 서버이기 때문"), 기각된 과거 대안이나 뒤집힌 시행착오는 언급하지 않는다.
3. **변경 이력은 `logs/<같은 파일명>.md`에 남긴다.** 코드/설계를 바꿔 문서 내용이 달라지면, 문서
   본문은 새 현재 상태로 덮어쓰고 "무엇이 왜 바뀌었는지"는 저장소 루트의 `logs/` 아래 그 문서와
   같은 파일명으로 날짜순으로 追記한다 — 아래 "이력은 `logs/`에 있다" 참고.
4. **모든 문서는 최상단을 아래 두 줄로 시작한다.**
   ```text
   > 버전: <MAJOR>.<MINOR> · 최종 갱신: <YYYY-MM-DD>
   > 역할/범위: <이 문서가 다루는 것>
   ```
   버전은 문서별로 독립적인 `MAJOR.MINOR`다 — 처음 부여하는 문서는 `1.0`으로 시작한다. 서술
   내용이 실질적으로 바뀌면 MINOR를, 문서의 목적이나 구조가 재편되면 MAJOR를 올린다. 오타·표현
   정리는 올리지 않는다.
   **갱신 트리거**: 날짜와 버전은 본문의 "현재 상태" 서술 자체가 실질적으로 바뀔 때만 올린다 —
   대상 코드를 재검토했지만 서술이 결과적으로 그대로였다면(예: 순수 리팩터, 코드 재배치) 날짜를
   올리지 않는다. 오타 수정이나 인라인 날짜 제거처럼 사실관계가 안 바뀐 표현 정리도 마찬가지다.
   **적용 범위**: 이 헤더 규칙은 사람이 손으로 관리하는 문서에 적용된다. 스크립트가 실행할
   때마다 전체를 통째로 재생성하는 문서(`api-reference.md`, `sdk/README.md`)는 항상 그 자체로
   최신 상태라 버전·날짜를 손으로 관리할 대상이 없으므로 이 규칙의 대상이 아니며, 대신 "이
   문서는 자동 생성됩니다, 손으로 고치지 않는다" 같은 생성 안내 문구로 시작한다. 일부 섹션만
   자동 생성되고 나머지는 사람이 손으로 관리하는 문서는 사람이 손댄 부분이 있으므로 이 규칙의
   대상이고, 헤더를 수동으로 관리한다.
5. **원칙만 적지 않고 실제 코드/예시를 포함한다.** "이렇게 하세요"보다 "이 코드가 실제로 그렇게
   되어 있다"를 보여준다 — 재해석 여지를 줄이는 것이 문서 분량보다 우선이다.
6. **문서는 항목별로 분리한다.** 하나의 거대한 문서에 모든 걸 몰아넣지 않는다 — 필요한 부분만 찾아
   읽을 수 있게 파일을 쪼갠다. 에러 처리나 로깅처럼 "사소해 보이지만 코드 전반에 스며드는" 항목도
   빠뜨리지 않고 별도 문서로 둔다.
7. **코드가 바뀌면 문서도 같은 작업에서 함께 갱신한다** (`docs/coding-standards.md` §6-1과 동일한
   원칙). 문서와 코드가 어긋난 걸 발견하면 사용자에게 알리고 고칠지 확인한다. 내용을 갱신할 때는
   헤더의 버전·날짜를 올리고, 규칙 3에 따라 `logs/<파일명>.md`에 `## <날짜> — v<버전> <제목>`
   절로 남긴다.
8. **문서 간에는 상대경로 링크로 연결한다** (`[제목](./파일명.md)`) — 목차(`docs/README.md`)와
   최상위 `README.md` 양쪽에서 항상 도달 가능해야 한다.

## 이력은 `logs/`에 있다

저장소 루트의 [`../logs/`](../logs/)는 `docs/*.md` 각 문서의 변경 이력을 문서와 1:1 대응하는
파일명으로 보관한다(예: `docs/deployment-gcp.md`의 이력은 `logs/deployment-gcp.md`) — "이
문서가 왜 지금 이 모습인지", "예전엔 어떤 대안을 시도했다가 왜 뒤집었는지"가 궁금하면 거기를
본다. `docs/*.md` 본문에는 이 내용을 넣지 않는다(위 규칙 2·3).

이 1:1 대응을 갖지 않는 로그는 셋뿐이다 — 특정 문서가 아니라 프로젝트 전반에 걸친 이력을
담는 [`logs/migration.md`](../logs/migration.md)(디렉토리 구조 재배치)와
[`logs/opportunity-collector.md`](../logs/opportunity-collector.md)(기능 범위 판단), 그리고
`docs/` 밖의 진입점 문서 세트를 대응 문서로 갖는 [`logs/AGENTS.md`](../logs/AGENTS.md)(루트
`AGENTS.md`와 계층별 `AGENTS.md` 5개를 한 세트로 묶어 이력을 남긴다). 대응 문서가
없는 로그는 이 셋 외에 만들지 않는다. 반대 방향으로는, 스크립트가 통째로 재생성하는 문서
(`api-reference.md`)는 사람이 고치지 않으므로 대응 로그를 두지 않는다.

## 최상위 진입점

- [`../AGENTS.md`](../AGENTS.md) — 에이전트가 가장 먼저 읽는 진입점. 명령어, 계층 의존 방향, 어기면
  CI가 막는 하드 규칙, 작업을 끝내기 전 체크리스트를 모으고 상세는 이 목차의 문서들로 링크한다.
  계층 폴더 안에서의 판단 기준은 각 폴더의 `AGENTS.md`(`src/api/`, `src/core/`, `src/infra/`,
  `src/collectors/`, `src/shared/`)가 갖는다.
- [`../README.md`](../README.md) — 저장소 최상위 README. "표준 문서" 섹션에서 이 목차로 연결된다.
- [`coding-standards.md`](./coding-standards.md) — 계층을 가리지 않는 공통 규칙(네이밍, docstring,
  의존성, 환경변수). 주제별로 더 깊은 규칙은 그 문서 §2~5 표가 전담 문서로 안내한다.

> **저장소 밖 문서를 인용하지 않는다.** 이 저장소 바깥(로컬 전용 작업 관리 문서, 외부 협업
> 도구 페이지 등)에 있는 파일은 저장소만 clone하는 다른 개발자/에이전트가 볼 수 없다. 이 `docs/`
> 문서 세트와 `docs/coding-standards.md`는 항상 저장소 **안**의 파일만 근거로 삼는다 — 저장소
> 밖 문서가 필요한 배경 설명이면, 그 내용을 요약해 저장소 안으로 옮겨 적는다. 이 규칙은
> `scripts/check_external_refs.py`가 CI에서 자동으로 강제한다.
