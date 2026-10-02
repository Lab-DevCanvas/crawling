# TACO InfoCroll — crawling / API 서버

> 버전: 1.6 · 최종 갱신: 2026-09-20
> 역할/범위: 대학생 대상 공모전·정부 정책·대외활동·채용 정보를 여러 사이트에서 모아 MongoDB에
> 저장하고, FastAPI로 조회 API를 제공하는 단일 저장소(모노레포)의 최상위 진입점이다. 데이터
> 수집(collector) 계층, API 서버 계층, MongoDB 저장 계층이 한 저장소 안에 함께 있다.

## 무엇을 수집하나

| 분류 | 소스 | 방식 | 상태 |
|---|---|---|---|
| 정부 정책 | 복지로 | OpenAPI(data.go.kr) | ✅ 구현 완료 |
| 정부 정책 | 온통청년 | OpenAPI | ✅ 구현 완료 |
| 공모전 | 링커리어 | 크롤링 | ✅ 구현 완료 |
| 공모전 | 올콘 | 크롤링 | ✅ 구현 완료 |
| 공모전 | 캠퍼스픽 | 크롤링 | ✅ 구현 완료 |
| 공모전 | 공공데이터포털 | 크롤링 | ✅ 구현 완료 |
| 채용 정보 | 사람인 / 잡코리아 | 크롤링 | ✅ 구현 완료(`SaraminCollector`/`JobkoreaCollector`, `common_activities`에도 통합됨) |
| 대외활동(공모전 제외) | 링커리어(대외활동/교육/동아리) | 크롤링 | ✅ 구현 완료(`LinkareerActivityCollector`) |
| 대외활동(공모전 제외) | 캠퍼스픽(에브리커리어) | 크롤링 | ✅ 구현 완료(`CampuspickActivityCollector`) |
| 대외활동(공모전 제외) | 요즘것들 | 크롤링 | ✅ 구현 완료(`AllforyoungCollector`) |

총 11개 collector가 `scripts/run_collectors.py`에 통합되어 있다(정부정책 2 + 공모전 4 + 대외활동 3 +
채용 2). 각 소스가 실제로 반환하는 필드 구조는 소스 파일 docstring의 "출력 데이터 구조 예시"를
참고한다(예: `src/collectors/government_policy/bokjiro/bokjiro.py`).

## 빠른 시작

```bash
cd <저장소 루트>
pip install -r requirements-dev.txt   # 실행/테스트 의존성 + lint 도구(배포용은 requirements.txt)
pre-commit install                    # 커밋 전 자동 검사 등록(docs/ci-cd.md 참고)
cp .env.example .env   # 실제 키 값 채워넣기 — MONGODB_URI는 운영 담당자에게 받은 Atlas 접속 문자열

# API 서버(로컬)
uvicorn src.api.main:app --reload
# → http://localhost:8000/docs (Swagger UI)
# → http://localhost:8000/activities , http://localhost:8000/raw/{source} , http://localhost:8000/crawl-jobs
# → http://localhost:8000/source-configs (운영자용 소스 등록·승인·활성화 관리, docs/mongodb-schema.md 참고)

# 또는 Docker로 API + MongoDB 한 번에(오프라인/네트워크 제한 환경용 로컬 mongo, docs/docker.md 참고)
docker compose up --build

# collector 전체 실행 + MongoDB 적재 (배포 서버 OS cron이 KST 12시/18시 호출, cron/README.md 참고)
python scripts/run_collectors.py

# 2단계 데이터 정제 배치(AI 구조화 추출·카테고리화·자격구조화·중복병합·버전관리·품질게이트,
# docs/data-refinement.md 참고). 사람이 필요할 때 수동 실행한다.
# ANTHROPIC_API_KEY가 있어야 실제로 돌며, 지금은 그 키가 없다 — docs/limitations.md 참고.
python scripts/run_refinement.py

# 테스트(mongomock, 실제 MongoDB 불필요)
pytest -q

# lint + 정적 타입 검사(설정은 pyproject.toml) — push/PR마다 CI도 자동 실행(docs/ci-cd.md 참고)
ruff check .
mypy src/

# API 스펙/문서 재생성(라우터·스키마를 고친 뒤 커밋 전에 실행 — docs/testing.md "API 문서 자동 동기화" 참고)
python scripts/gen_openapi_spec.py   # openapi.json 재생성
python scripts/gen_api_docs.py       # docs/api-reference.md 재생성
```

MongoDB는 팀 공유 Atlas 무료 클러스터를 기본값으로 쓴다 — 접속 문자열(계정 비밀번호 포함)은 git에
올리지 않으므로 운영 담당자에게 받는다(`docs/secrets-and-config.md` "팀 공유 MongoDB" 절 참고).

## 표준 문서 (새 코드를 짜기 전에 먼저 읽는다)

**에이전트가 먼저 읽을 문서는 [`AGENTS.md`](AGENTS.md)다** — 명령어, 계층 의존 방향, 어기면 CI가
막는 하드 규칙, 작업을 끝내기 전 체크리스트를 한곳에 모은 진입점이다. 계층 폴더 안에서의 판단
기준은 각 폴더의 `AGENTS.md`(`src/api/`, `src/core/`, `src/infra/`, `src/collectors/`, `src/shared/`)에 있다.

전체 목차는 [`docs/README.md`](docs/README.md). 자주 찾는 문서만 아래 정리:

| 문서 | 내용 |
|---|---|
| [코드 작성 규격](docs/coding-standards.md) | 네이밍, docstring, 의존성/환경변수 관리 기본 원칙 |
| [디렉토리 구조](docs/directory-structure.md) | `src/` 전체 트리, 폴더별 역할, 네이밍 규칙 |
| [레이어 책임](docs/layer-responsibilities.md) | FastAPI router/service/repository/schema 분리 |
| [아키텍처(`core/ports/`)](docs/architecture.md) | 서비스가 구체 repository 대신 추상 인터페이스에 의존하는 이유와 규칙 |
| [MongoDB 스키마](docs/mongodb-schema.md) | raw 컬렉션 vs 통합 common 컬렉션, 중복 방지 키 |
| [데이터 정제(2단계)](docs/data-refinement.md) | AI 구조화 추출·카테고리화·자격구조화·중복병합·버전관리·품질게이트(`src/core/services/`) |
| [Collector 연동](docs/collector-integration.md) | `BaseCollector` 재사용, 신규 collector 추가 절차 |
| [에러 처리 · 로깅](docs/error-handling-and-logging.md) | collector/API 계층별 예외·로그 규칙, RFC 9457 에러 응답 포맷 |
| [예외 카탈로그](docs/exceptions.md) | 예외 클래스 전체 목록(상태코드·에러코드), `src/shared/errors/` 배치 규칙 |
| [테스트](docs/testing.md) | `tests/` 구조, mongomock 기반 최소 테스트 케이스, OpenAPI 드리프트 테스트 |
| [설정/비밀관리](docs/secrets-and-config.md) | `.env`와 배포 비밀값 주입 규칙, `Settings` 단일 진입점 |
| [Docker](docs/docker.md) | `Dockerfile` / `docker-compose.yml` 사용법 |
| [운영 조회 API](docs/operations-api.md) | `GET /dashboard/sources`(소스별 운영 상태), `GET /metrics/summary`(서비스 지표 스냅샷)의 필드별 계산 근거 |
| [현재 제약](docs/limitations.md) | 지금 못 하는 것과 그 이유 — 실행 조건이 없어 막힌 것(Claude API 키, 정제 배치 미실행, 임베딩, 무인증, 유동 IP)과 아직 코드가 없는 것(collector `fetch_all()` 등) |
| [API 레퍼런스(자동 생성)](docs/api-reference.md) | `openapi.json`으로부터 생성된 엔드포인트/스키마 목록 — 손으로 고치지 않음 |
| [실배포(GCP e2-micro + OS cron)](docs/deployment-gcp.md) | 팀원이 접속할 실제 서버 배포 방법, 팀원 접속 정보 |
| [CI/CD · 자동 검사](docs/ci-cd.md) | GitHub Actions 워크플로 4개, pre-commit 설치법, lint/타입/커버리지/정적 검사 |
| [FE SDK · 상시 검증](docs/sdk.md) | [`@kang_the_conquoror/crawling-sdk`](https://www.npmjs.com/package/@kang_the_conquoror/crawling-sdk) 설치·사용법, `sdk/` 코드젠·npm 자동 배포, GitHub Actions 서버 검증 스케줄러 |
| [cron 스케줄링](cron/README.md) | 배포 서버(GCP VM)의 OS cron 등록 방법 |

**여기 적힌 규칙은 권장안이 아니라 확정된 표준이다** — 다르게 하고 싶으면 코드부터 바꾸지 않고
문서를 먼저 고친다(`docs/README.md` "문서 작성 원칙" 참고). 각 문서는 "현재 상태"만 담고,
과거 변경 이력은 [`logs/`](logs/)에 문서별로 대응 파일명으로 보관한다.

## 저장소 구조 한눈에

```text
src/collectors/          # 데이터 수집(사이트별 크롤러/OpenAPI 클라이언트) — BaseCollector 상속,
                          # registry.py의 SOURCE_REGISTRY가 소스 등록 단일 지점
src/api/                 # FastAPI 서버 (routers → services → ports(추상) → MongoDB)
src/core/types/persistence/  # MongoDB 문서 구조를 그대로 반영하는 dataclass(유일 진실)
src/core/services/       # 수집 오케스트레이션(crawl_runner)·공통 스키마 정규화(normalize) +
                          # 2단계 데이터 정제 파이프라인(AI 구조화 추출·카테고리화·자격구조화·
                          # 중복병합·버전관리·품질게이트, docs/data-refinement.md 참고)
src/core/ports/          # repository 추상 인터페이스(typing.Protocol) — docs/architecture.md 참고
src/infra/repositories/  # core/ports/의 Protocol을 구현하는 MongoDB 구체 클래스
src/shared/generated/    # 코드젠 산출물(RawSource Enum 등, 손으로 안 고침)
scripts/                 # 실행 스크립트(collector 일괄 실행, 정제 배치 실행, 생성물 재생성, 정적 검사)
cron/                    # 배포 서버 OS cron 스케줄링(확정)
sdk/                     # openapi.json에서 코드젠되는 TypeScript FE SDK
tests/                   # pytest (unit + api, mongomock 사용)
docs/                    # 표준 문서 세트 — 새 코드 작성 전 필독, 항상 "현재 상태"만 서술
logs/                    # docs/*.md 각 문서와 1:1 대응하는 변경 이력(날짜순)
```

전체 트리와 폴더별 상세 설명은 [`docs/directory-structure.md`](docs/directory-structure.md)에 있다.

## 기여하기 (신규 collector / API 엔드포인트 추가)

1. 신규 collector: [`docs/collector-integration.md`](docs/collector-integration.md)의 "신규
   collector 추가 체크리스트"를 그대로 따른다.
2. 신규 API 도메인: [`docs/layer-responsibilities.md`](docs/layer-responsibilities.md)의 "신규
   도메인을 추가할 때" 표가 필요한 산출물 목록(필수/조건부)을 소유한다 — 기존 `activity` 관련
   파일을 그대로 복제해 이름만 바꾼다.
3. `common_activities`에 필드 추가: [`docs/mongodb-schema.md`](docs/mongodb-schema.md)의
   "`common_activities`에 필드를 하나 추가하는 절차"를 그대로 따른다.
4. 코드를 추가·수정했으면 관련 `docs/*.md`도 같은 작업에서 함께 갱신한다(코드와 문서가 어긋나면
   다음에 이 저장소를 여는 사람이 잘못된 전제로 작업하게 된다).
