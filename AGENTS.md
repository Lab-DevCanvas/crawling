# AGENTS.md — 이 저장소에서 작업하는 에이전트를 위한 진입점

> 버전: 2.4 · 최종 갱신: 2026-10-03
> 역할/범위: 이 저장소를 처음 여는 에이전트가 **가장 먼저 읽는 문서**다. 무엇을 하는 저장소인지,
> 어떤 명령으로 개발·검증하는지, 어기면 CI가 막는 규칙이 무엇인지, 작업을 끝내기 전에 무엇을
> 확인해야 하는지를 한곳에 모은다. 규칙의 **본문은 여기 쓰지 않는다** — 이름과 한 줄 요약만 적고
> 상세는 `docs/`로 링크한다(같은 사실을 두 곳에서 관리하지 않기 위함). 계층 폴더 안에서의 판단
> 기준은 각 폴더의 `AGENTS.md`가 갖는다(맨 아래 "계층별 `AGENTS.md`" 참고).

## 이 저장소는 무엇인가

대학생 대상 공모전·정부 정책·대외활동·채용·주택청약 정보를 13개 소스에서 모아 MongoDB에 저장하고, FastAPI로
조회 API를 제공하는 단일 저장소(모노레포)다. 흐름은 **수집 → 저장 → 정제 → 조회 API** 한 방향이다:
`src/collectors/`의 수집기가 사이트/OpenAPI에서 원본을 가져오고(collector 자신은 MongoDB를 모른다),
`src/core/services/collection/crawl_runner.py`가 그 결과를 소스별 `raw_<source>` 컬렉션과 공통 스키마
`common_activities`에 적재하며, `src/core/services/refinement/`의 정제 파이프라인이 AI 호출로 구조화·분류·중복
병합을 채우고, `src/api/`의 FastAPI 서버가 그 결과를 조회/운영 API로 노출한다. 수집 배치는 배포 서버
OS cron이, 정제 배치는 사람이 수동으로 실행한다.

## 명령어

전제: 저장소 루트에서 실행하고, 모듈 경로는 항상 `src.`/`scripts.`/`tests.` 접두사가 붙은
절대 임포트다(상대 임포트 금지).

```bash
# 설치
pip install -r requirements-dev.txt   # 실행/테스트 의존성 + lint·훅 도구(배포 이미지는 requirements.txt)
pre-commit install                    # 커밋할 때마다 로컬 검사 자동 실행

# 실행
uvicorn src.api.main:app --reload          # API 서버 → http://localhost:8000/docs
python scripts/run_collectors.py           # 전체 collector 실행 + MongoDB 적재(cron 진입점)
python scripts/run_refinement.py           # 데이터 정제 배치(ANTHROPIC_API_KEY 필요 — 아래 "지금 못 하는 것")
python scripts/reindex_search.py           # 검색 인덱스 재생성
python -m src.collectors.<category>.<site> # 수집기 하나만 단독 실행(적재 없음, 원본 확인용)

# 검증 — CI(.github/workflows/ci.yml)의 test 잡이 도는 것과 같은 순서·같은 명령
python -m alembic upgrade head   # 관계형 저장소 스키마 적용(DATABASE_URL이 있을 때만)
python -m ruff check .
python -m ruff format --check .
python -m pytest --cov --cov-report=term-missing        # 커버리지 게이트가 정식 관문이다
python -m coverage report --include='src/*' --fail-under=84       # 폴더별로 따로 판정한다
python -m coverage report --include='scripts/*' --fail-under=55   # scripts/는 하한이 낮다(docs/ci-cd.md)
python -m mypy src/ scripts/
python scripts/check_router_schema_separation.py             # 라우터 레이어 규칙(구현된 규칙 전부)
python scripts/check_layer_imports.py                        # 레이어 import 방향
python scripts/check_external_refs.py                        # 저장소 밖 참조
python scripts/check_repo_paths.py                           # 저장소 안 경로 실재 여부
python scripts/check_env_access.py                           # 환경변수 직접 읽기(Settings 우회)
python scripts/check_doc_format.py                           # 문서 헤더·이력 로그 서식
python scripts/gen_api_docs.py && git diff --exit-code docs/api-reference.md  # 생성물 드리프트(CI 마지막 스텝)

# 디버깅용 — 관문이 아니다(위 명령이 전부 도는 것을 대신하지 않는다)
python scripts/check_router_schema_separation.py --rule inline_model  # 규칙 하나만 돌려보기

# 생성물 재생성(손으로 고치지 않는다 — 재생성을 잊으면 테스트·CI가 실패한다)
python scripts/gen_openapi_spec.py      # openapi.json
python scripts/gen_api_docs.py          # docs/api-reference.md
python scripts/gen_source_enum.py       # src/shared/generated/raw_source_enum.py
python scripts/gen_raw_item_schemas.py  # src/shared/generated/raw_item_schemas.py

# FE SDK 코드젠(sdk/ 안에서) — 새 엔드포인트를 추가했으면 매핑 등록 누락을 여기서 확인한다
cd sdk && npm ci && npm run codegen && npx tsc -p tsconfig.json --noEmit
```

## 계층 구조와 의존 방향

의존은 **위에서 아래로만** 간다. 아래 계층이 위 계층을 import하면 `scripts/check_layer_imports.py`가
실패한다. 계층 안에서 무엇을 어느 파일에 두는지는 [`docs/layer-responsibilities.md`](docs/layer-responsibilities.md)가
단일 진실이다.

| 계층 | 위치 | 아는 것 | 모르는 것(= import 금지) |
|---|---|---|---|
| router | `src/api/routers/` | HTTP 경로·파라미터·상태코드 | `pymongo`, `bson`, `src.infra` |
| service | `src/api/services/` | 비즈니스 규칙, `src/core/ports/`의 Protocol | `pymongo`, `bson`, `fastapi`, `src.api.routers` |
| 도메인(core) | `src/core/` | 도메인 타입·로직·추상 인터페이스 | `fastapi`, `pymongo`, `bson`, `src.api`, `src.infra` |
| infra | `src/infra/` | 저장 기술(문서·관계형) 쿼리·연결, Port 구현 | `fastapi`, `src.api` |
| collectors | `src/collectors/` | 수집·파싱(저장은 호출자 몫) | `fastapi`, `pymongo`, `bson`, `src.api`, `src.infra` |
| shared | `src/shared/` | 전 계층이 쓰는 설정·예외·코드젠 산출물 | `fastapi`, `pymongo`, `bson`, `src.api`, `src.core`, `src.infra`, `src.collectors` |

조립(구체 클래스를 실제로 만드는 지점)은 두 곳뿐이다 — API는 `src/api/deps.py`, 배치는 각
`scripts/*.py`. 근거는 [`docs/architecture.md`](docs/architecture.md).

## 하드 규칙 (어기면 CI가 막는다)

| 규칙 | 무엇이 검사하는가 | 상세 |
|---|---|---|
| 라우터 파일에 pydantic 모델을 인라인 정의하지 않는다(요청/응답 모델은 `src/api/schemas/`) | `check_router_schema_separation.py` `inline_model` | [layer-responsibilities](docs/layer-responsibilities.md) |
| 라우터 핸들러가 응답 모델을 직접 조립하지 않는다(변환은 `src/api/presenters/`) | 같은 검사 `response_construction` | [layer-responsibilities](docs/layer-responsibilities.md) |
| `responses=`에 넘기는 에러 문서화 dict를 라우터에 인라인 정의하지 않는다(`src/api/responses/`) | 같은 검사 `responses_doc` | [layer-responsibilities](docs/layer-responsibilities.md) |
| `HTTPException`을 직접 raise하지 않는다 — 도메인 예외를 그대로 전파시키고 중앙 핸들러가 변환한다 | 같은 검사 `http_exception` | [error-handling-and-logging](docs/error-handling-and-logging.md) |
| 타입 없는 반환 금지 — 반환 애너테이션과 `response_model=` 모두 named 모델이어야 한다(204만 예외 없이 `-> None`) | 같은 검사 `typed_response` | [layer-responsibilities](docs/layer-responsibilities.md) |
| 레이어 import 방향을 뒤집지 않는다(도메인 계층은 저장 기술·HTTP를 모른다) | `check_layer_imports.py` | [architecture](docs/architecture.md) |
| 임포트는 항상 `src.`/`scripts.`/`tests.` 접두사가 붙은 절대 임포트다(상대 임포트 금지) | `ruff check .`의 TID252(`ban-relative-imports = "all"`) | [directory-structure](docs/directory-structure.md) |
| "지금/오늘"은 시간대를 명시해 KST로 구한다(`date.today()`/`datetime.now()` 금지) | `ruff check .`의 `DTZ`(DTZ005/DTZ011) | [coding-standards](docs/coding-standards.md) |
| 저장소 밖 자료를 참조하지 않는다(다른 저장소·프로젝트 이름, 저장소 밖 문서·경로, 요구사항 관리 티켓 코드, 저장소 밖 인터뷰 기록, 저장소 밖 설계 산출물) | `check_external_refs.py` | [ci-cd](docs/ci-cd.md) |
| 문서·주석이 인용하는 저장소 안 경로는 실재해야 한다(구조를 옮기면 인용도 같은 작업에서 고친다) | `check_repo_paths.py` | [ci-cd](docs/ci-cd.md) |
| 현재 상태 문서는 버전·갱신일과 역할/범위 두 줄로 시작하고, 이력 로그는 대응 문서 인용 블록·항목 제목 서식·날짜 역순을 지킨다 | `check_doc_format.py` | [docs/README.md](docs/README.md) "로그 파일의 형식" |
| 예외는 `src/shared/errors/`에 정의하고, HTTP 변환은 `src/api/errors/`가 한다 | `check_layer_imports.py`(도메인 계층의 `fastapi` 금지) + 리뷰 | [exceptions](docs/exceptions.md) |
| 설정은 `src/shared/config`의 `Settings` 단일 진입점으로만 읽는다(`os.environ`/`os.getenv` 직접 읽기 금지) | `check_env_access.py` | [secrets-and-config](docs/secrets-and-config.md) |
| `Settings` 필드와 `.env.example` 키는 1:1로 대응한다 | `tests/unit/test_env_example_alignment.py` | [secrets-and-config](docs/secrets-and-config.md) |
| 조립(DI)은 API는 `src/api/deps.py`, 배치는 각 스크립트 — 그 두 곳에서만 구체 클래스를 만든다 | `check_layer_imports.py` + 리뷰 | [architecture](docs/architecture.md) |
| 생성물(`openapi.json`, `docs/api-reference.md`, `src/shared/generated/`)은 손으로 고치지 않고 재생성한다 | 드리프트 검사(CI·pre-commit) + `tests/unit/test_openapi_spec.py` 등 | [ci-cd](docs/ci-cd.md) |
| 모듈 docstring은 파일 성격에 맞는 서식(수집 소스 진입 모듈=6항목 / 실행 진입점=실행법·로직 위치 / 그 밖=역할과 경계)을 따르고, 동작이 바뀌면 같은 작업에서 함께 고친다 | 리뷰 | [coding-standards](docs/coding-standards.md) §6 |

**규칙에는 예외를 만들지 않는다.** 규칙을 지킬 수 없다고 판단되면 예외를 문서에 적는 대신, 코드가
규칙을 지키게 바꾸거나 규칙 자체를 고친다.

검사가 언제 어디서 도는지(CI 워크플로 4개, pre-commit 훅)의 단일 목차는 [`docs/ci-cd.md`](docs/ci-cd.md)다.

## 작업을 끝내기 전 체크리스트

1. 바꾼 코드의 동작·구조를 서술하는 문서가 지금도 맞는가? (모듈 docstring 포함)
2. 구조가 바뀌었다면 [`docs/directory-structure.md`](docs/directory-structure.md)의 트리와 책임표가 맞는가?
3. 엔드포인트·스키마가 바뀌었다면 생성물(`openapi.json`, `docs/api-reference.md`, SDK)을 재생성했는가?
   라우터를 새로 만들었다면 `src/api/main.py`에 `app.include_router(...)`로 등록했는가? — 등록을
   빠뜨리면 엔드포인트가 앱에 없고, 그러면 생성물도 바뀌지 않아 드리프트 검사가 조용히 통과한다.
4. [`docs/limitations.md`](docs/limitations.md)의 제약 중 **해소된 것이 있는가?** 있으면 표에서 지우고
   해당 기능 문서를 갱신한다.
5. 새로 생긴 제약·미결정 사항이 있는가? 있으면 [`docs/limitations.md`](docs/limitations.md)에 추가한다.
6. 바꾼 문서의 버전(`MAJOR.MINOR`)과 최종 갱신일을 올리고 대응 이력 로그에 항목을 남겼는가?
   로그 파일명은 대응 문서의 파일명을 따르되, 이름이 겹치거나 여러 문서를 한 세트로 묶을 때는
   문서군을 가리키는 이름을 쓴다(`logs/AGENTS.md`, `logs/cron.md`) — 규칙은
   [`docs/README.md`](docs/README.md) "로그 파일의 형식"이 소유한다.
7. 저장소 밖 참조나 중복 서술을 새로 만들지 않았는가?

## 문서 규칙

- **현재 상태 문서**(`docs/*.md`, 루트 `README.md`, 이 파일과 계층별 `AGENTS.md`, `cron/README.md`)는
  `> 버전: <MAJOR>.<MINOR> · 최종 갱신: <YYYY-MM-DD>`와 `> 역할/범위: ...` 두 줄로 시작한다.
- 서술이 실질적으로 바뀌면 MINOR, 문서의 목적·구조가 재편되면 MAJOR를 올린다. 오타·표현 정리는 올리지 않는다.
- 본문은 **현재 상태만** 서술한다. 변경 서사·실행 이력은 `logs/<같은 파일명>.md`로 보낸다.
- **이력 로그**(`logs/*.md`)는 누적 문서라 버전·갱신일 두 줄 대신 `> 대응 문서: ...` 인용 블록으로
  시작하고, `## <날짜> — v<버전> <제목>` 항목을 최신순으로 쌓는다.
- **자동 생성 문서**(`docs/api-reference.md`, `sdk/README.md`)는 손으로 고치지 않고 재생성한다.
- 한 사실의 소유 문서는 하나다 — 다른 문서에서는 링크만 건다.
- **`.claude/`는 이 규칙들의 적용 범위 밖이다.** 저장소를 여는 개발 도구가 자기 동작을 설정하는
  파일 묶음이라 이 저장소가 만드는 제품(코드와 그것을 설명하는 문서)이 아니다 — 헤더 규격도,
  이력 로그 대응도, 자동 검사도 적용되지 않는다(`scripts/checks/scope.py`의 `AGENT_LOCAL_PATHS`).
- 전체 원칙과 근거의 단일 진실: [`docs/README.md`](docs/README.md) "문서 작성 원칙".

## 커밋 규칙

- 메시지는 **한국어**로, 무엇을 왜 바꿨는지 한 줄 요약으로 쓴다(예: `레이어 import 방향 검사를 CI와 pre-commit에 연결`).
- 범위가 분명하면 `docs:` / `src:` / `scripts:` / `logs:` / `chore(sdk):` 접두사를 붙인다. 필수는 아니다.
- **논리 단위로 나눈다** — 코드 변경, 그에 따른 문서 갱신, 생성물 재생성을 한 커밋에 뭉치지 않는다.
- 생성물(`openapi.json`, `docs/api-reference.md`, `src/shared/generated/`)은 재생성 결과를 함께 커밋한다.

## 지금 못 하는 것

예산·협의로 막혀 있는 항목(Claude API 키 미발급, 정제 배치 미실행, 임베딩·의미 검색, 인증·권한,
고정 서버 주소)은 [`docs/limitations.md`](docs/limitations.md)가 소유한다. **결함으로 오해해 구현을
제안하기 전에 먼저 읽는다.**

## 문서 지도 — "이걸 알고 싶으면 이 문서"

전체 목차는 [`docs/README.md`](docs/README.md). 각 문서가 소유한 사실은 다음과 같다.

| 알고 싶은 것 | 문서 |
|---|---|
| 네이밍, 파일 성격별 docstring 서식, 의존성·환경변수 기본 원칙 | [coding-standards.md](docs/coding-standards.md) |
| 전체 디렉토리 트리, 폴더별 역할, 파일 네이밍 | [directory-structure.md](docs/directory-structure.md) |
| `src/api/` 안에서 코드를 어느 레이어에 둘지 | [layer-responsibilities.md](docs/layer-responsibilities.md) |
| 왜 Port(추상 인터페이스)로 분리하는지, 조립 지점이 어디인지 | [architecture.md](docs/architecture.md) |
| raw/common 컬렉션 구조, dedup 키, 인덱스, 검색 설계 | [mongodb-schema.md](docs/mongodb-schema.md) |
| AI 데이터 정제 파이프라인 각 단계가 무엇을 채우는지 | [data-refinement.md](docs/data-refinement.md) |
| `BaseCollector` 뼈대, 소스 13종의 수집 방식, 신규 소스 추가 절차 | [collector-integration.md](docs/collector-integration.md) |
| 어디서 예외를 잡고 무엇으로 바꾸는지, 로그 포맷·레벨, RFC 9457 응답 | [error-handling-and-logging.md](docs/error-handling-and-logging.md) |
| 예외 클래스 전체 목록(상태코드·에러코드)과 새 예외 추가 절차 | [exceptions.md](docs/exceptions.md) |
| 테스트를 어디에 어떤 모양으로 두는지, mongomock fixture | [testing.md](docs/testing.md) |
| `.env` 규칙, `Settings` 단일 진입점, 비밀값 주입 | [secrets-and-config.md](docs/secrets-and-config.md) |
| `Dockerfile` / `docker-compose.yml` 범위 | [docker.md](docs/docker.md) |
| 실제 배포(GCP VM + OS cron)와 접속 정보 | [deployment-gcp.md](docs/deployment-gcp.md) |
| 어떤 검사가 언제 도는지(워크플로 4개, pre-commit) | [ci-cd.md](docs/ci-cd.md) |
| FE SDK 사용법, 코드젠·npm 배포, 상시 서버 검증 | [sdk.md](docs/sdk.md) |
| `/dashboard/sources`·`/metrics/summary` 각 필드의 계산 근거 | [operations-api.md](docs/operations-api.md) |
| 지금 못 하는 것과 그 이유 | [limitations.md](docs/limitations.md) |
| 데이터 스키마를 앞으로 어떻게 바꾸는가 | [schema-redesign-plan.md](docs/schema-redesign-plan.md) |
| 엔드포인트·스키마 목록(자동 생성) | [api-reference.md](docs/api-reference.md) |
| cron 스케줄 등록 방법 | [cron/README.md](cron/README.md) |
| 문서가 지금 이 모습이 된 이유(변경 이력) | [logs/](logs/) |

## 계층별 `AGENTS.md`

폴더 안에서의 판단 기준(무엇을 하지 말 것, 새 파일을 어디에 만들 것)은 각 계층이 갖는다.

- [`src/api/AGENTS.md`](src/api/AGENTS.md) — FastAPI 서버 계층
- [`src/core/AGENTS.md`](src/core/AGENTS.md) — 도메인 계층(타입·도메인 서비스·Port)
- [`src/infra/AGENTS.md`](src/infra/AGENTS.md) — 저장소 구현 계층(문서 저장소 + 관계형 저장소)
- [`src/collectors/AGENTS.md`](src/collectors/AGENTS.md) — 수집 계층(신규 수집 소스 추가 절차 포함)
- [`src/shared/AGENTS.md`](src/shared/AGENTS.md) — 전 계층 공용(설정·예외·코드젠 산출물)
