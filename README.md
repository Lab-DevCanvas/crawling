# TACO InfoCroll — crawling / API 서버

> 버전: 1.16 · 최종 갱신: 2026-12-11
> 역할/범위: 대학생 대상 공모전·정부 정책·대외활동·채용 정보를 모아 저장하고, 조회·검색 API로
> 내보내고, 그 과정을 **스스로 돌리고 감시하는** 단일 저장소(모노레포)의 최상위 진입점이다.
> 수집·저장·API만 있는 저장소가 아니다 — 아래 지도가 실제로 들어 있는 부분 시스템 전부를
> 가리킨다. 이 문서만 읽고도 무엇이 어디에 있는지 알 수 있어야 한다.

> **지금 무엇이 막혀 있는지**는 [`docs/limitations.md`](docs/limitations.md)가 소유한다 — 자동 검사가 멈춰 있는 동안도 그 문서가 말한다.

## 이 저장소에 무엇이 들어 있나

여덟 덩어리다. **각 줄의 문서가 그 덩어리의 단일 출처**이고, 이 표는 길잡이다.

| 덩어리 | 무엇을 하는가 | 코드 | 문서 |
|---|---|---|---|
| **수집(collector)** | 공고를 사이트·OpenAPI에서 모아 MongoDB에 넣는다 | `src/collectors/` | [collector 통합](docs/collector-integration.md) · [수집 정책](docs/source-crawl-policy.md) |
| **정제(refinement)** | 모은 원본을 구조화·분류·중복병합·버전관리한다 | `pipelines/` | [데이터 정제](docs/data-refinement.md) |
| **조회 API** | FastAPI로 항목·원본·작업 이력을 내보낸다 | `src/api/` | [API 참조](docs/api-reference.md) · [운영 API](docs/operations-api.md) |
| **RAG / AI 검색** | 상황을 말하면 공고를 찾아 근거와 함께 돌려준다. **조합(변형)을 갈아끼울 수 있는 설계** — 자르는 방식·맞추는 방식·판정하는 주체를 따로 바꾼다 | `src/api/services/ai_search_service.py`, `deploy/rag-gcp/` | [RAG 안내](docs/rag-overview.md) · [AI 검색 계약](docs/ai-search.md) · [변형 가이드](docs/rag-variants-guide.md) |
| **오케스트레이션(Airflow)** | 수집·색인·요약을 **자산(asset)으로 엮어** 스스로 돌린다. DAG 열한 개 중 깨어 있는 것만 돈다 | `dags/`, `scripts/orchestration/` | [Airflow 운영](docs/airflow-operations.md) · [설계안](docs/airflow-orchestration-plan.md) |
| **마케팅 발행(n8n)** | 그날의 공고로 글을 만들어 **바깥 플랫폼에 올린다.** Airflow가 깨우고 **n8n이 회차와 재시도를 맡는다** | `scripts/marketing/`, `marketing/`, `deploy/n8n/` | [마케팅 자동화](docs/marketing-automation.md) |
| **평가 작업대** | 팀원이 평가 질문을 쓰고 정답을 매긴다(별도 앱·별도 포트) | `src/api/presenters/workbench_page.py` | [작업대 사용법](docs/workbench-guide.md) |
| **관문(CI/CD·hook)** | 어기면 **머지가 막히는** 규칙들. 정적 검사 스크립트 스물한 개 중 열아홉 개가 CI와 pre-commit **양쪽**에 걸려 있다 | `.github/workflows/`, `scripts/check_*.py`, `.pre-commit-config.yaml` | [CI/CD · 자동 검사](docs/ci-cd.md) |

덩어리 사이의 **의존 방향**(어느 계층이 어느 계층을 부를 수 있는지)은 규칙이고 CI가 지킨다 —
`scripts/checks/layer_imports.py`의 `LAYER_RULES`가 단일 출처다. 그 규칙과 끝내기 전 체크리스트는
[`AGENTS.md`](AGENTS.md)에 있다.

**지금 무엇이 켜져 있고 무엇이 키만 기다리는지**는 [제약](docs/limitations.md)이 소유한다.

문서와 주석이 **자체 낱말**을 쓴다(회차·원장·관문·지문·쪽지…). 뜻은
[용어집](docs/glossary.md)에 모여 있다 — 처음 읽을 때 한 번 보면 역추적할 일이 없다.

## 무엇부터 보면 되나

| 하려는 일 | 가는 곳 |
|---|---|
| **평가 질문을 쓰고 정답을 매긴다**(팀원) | **[작업대 사용 설명서](docs/workbench-guide.md)** → `https://integrated-info.kro.kr/workbench/` |
| 코드를 고친다(사람·에이전트) | [`AGENTS.md`](AGENTS.md) — 실행 명령, 하드 규칙, 끝내기 전 체크리스트 |
| 수집을 돌리거나 멈춘다 | [Airflow 운영](docs/airflow-operations.md) |
| 배포하거나 서버를 본다 | [배포](docs/deployment-gcp.md) |
| 지금 안 되는 것이 무엇인지 안다 | [제약](docs/limitations.md) |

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
| 주택청약(분양·임대) | 청약홈 | 크롤링 | ✅ 구현 완료(`ApplyhomeCollector`) |
| 주택청약(분양·임대) | LH 청약플러스 | 크롤링 | ✅ 구현 완료(`LhApplyCollector`) |

총 13개 collector가 `scripts/run_collectors.py`에 통합되어 있다(정부정책 2 + 공모전 4 + 대외활동 3 +
채용 2 + 주택청약 2). 각 소스가 실제로 반환하는 필드 구조는 소스 파일 docstring의 "출력 데이터 구조 예시"를
참고한다(예: `src/collectors/government_policy/bokjiro/bokjiro.py`).

## 빠른 시작

```bash
cd <저장소 루트>
pip install -r requirements-dev.txt   # 실행/테스트 의존성 + lint 도구(배포용은 requirements.txt)
pre-commit install                    # 커밋 전 자동 검사 등록(docs/ci-cd.md 참고)
# 비밀값 — 아래 "비밀값은 Infisical에 있다" 절에서 두 방법 중 하나를 고른다
cp .env.example .env                  # 방법 B를 쓸 때만. 값은 직접 채운다

# API 서버(로컬) — 이 저장소에는 앱이 **둘** 있다
uvicorn src.api.main:app --reload
# → http://localhost:8000/docs (Swagger UI)

# 평가 작업대(로컬, 별도 앱·별도 포트). 운영에서는 별도 컨테이너로 돈다
uvicorn src.api.workbench:app --port 8002
# → http://localhost:8002/workbench
# 주의: 작업대의 데이터 보기 탭은 운영 API의 공개 경로를 부른다 — 위 8000번 앱도 함께 띄워야
# 항목 목록·원본·버전 이력이 보인다(운영에서는 앞단이 둘을 같은 주소 아래로 모은다).
# → http://localhost:8000/activities , http://localhost:8000/raw/{source} , http://localhost:8000/crawl-jobs
# → http://localhost:8000/source-configs (운영자용 소스 등록·승인·활성화 관리, docs/mongodb-schema.md 참고)

# 또는 Docker로 API + MongoDB 한 번에(오프라인/네트워크 제한 환경용 로컬 mongo, docs/docker.md 참고)
docker compose up --build

# collector 전체 실행 + MongoDB 적재 (운영에서는 오케스트레이터가 소스마다 컨테이너로 돌린다, docs/airflow-operations.md)
python scripts/run_collectors.py

# 2단계 데이터 정제 배치(AI 구조화 추출·카테고리화·자격구조화·중복병합·버전관리·품질게이트,
# docs/data-refinement.md 참고). 사람이 필요할 때 수동 실행한다.
# ANTHROPIC_API_KEY가 있어야 실제로 돌며, 지금은 그 키가 없다 — docs/limitations.md 참고.
python scripts/run_refinement.py

# **이것 하나만 쳐 보면 된다** — 자동 검사가 돌리는 것을 로컬에서 같게 돌린다.
# 명령 목록을 들고 있지 않고 .github/workflows/ci.yml을 읽어 그대로 돌리므로, 관문이
# 늘어나면 여기도 자동으로 늘어난다(docs/ci-cd.md 참고).
python scripts/verify_local.py

# 낱낱이 돌리고 싶을 때 — 위 명령이 이 전부를 포함한다.
# 테스트(mongomock, 실제 MongoDB 불필요)
pytest -q

# lint + 정적 타입 검사(설정은 pyproject.toml) — push/PR마다 CI도 자동 실행(docs/ci-cd.md 참고)
ruff check .
mypy src/

# API 스펙/문서 재생성(라우터·스키마를 고친 뒤 커밋 전에 실행 — docs/testing.md "API 문서 자동 동기화" 참고)
python scripts/gen_openapi_spec.py   # openapi.json 재생성
python scripts/gen_api_docs.py       # docs/api-reference.md 재생성
```

## 비밀값은 Infisical에 있다

접속 문자열과 API 키는 **Infisical 한 곳**에 산다. 저장소에도, 이 문서에도, 사람끼리 주고받는
메시지에도 값이 돌아다니지 않는다. 규칙과 그 이유는 [설정/비밀관리](docs/secrets-and-config.md)가
소유한다 — 아래는 그 문서가 정한 것을 실행하는 방법만 적는다.

**방법 A — Infisical에서 받아 쓴다(권장).** `.env` 파일을 만들지 않는다.

```bash
infisical login                      # 처음 한 번
infisical run --env=dev -- uvicorn src.api.main:app --reload
infisical run --env=dev -- python scripts/run_collectors.py
```

접근 권한은 팀 조직에 초대받으면 생긴다. 초대를 못 받았으면 운영 담당자에게 요청한다.

**방법 B — `.env`에 직접 둔다.** Infisical 접근이 없을 때, 또는 값을 손으로 바꿔 가며 시험할 때.
`cp .env.example .env` 후 값을 채운다. `.env`는 git에 올라가지 않는다.

> **환경변수가 `.env`보다 이긴다.** 방법 A로 주입한 값은 `.env`에 같은 키가 있어도 그쪽이
> 쓰인다 — "로컬 `.env`를 고쳤는데 왜 안 바뀌나" 하는 혼동이 생기는 자리다.

**어느 쪽도 쓰지 않아도 저장소는 돈다.** 비밀값이 없으면 그것을 요구하는 기능만 꺼진 채
나머지가 동작한다(수집 소스 일부, 정제 배치, 관계형 저장소 쓰기). 테스트는 비밀값 없이 전부 돈다.

**배포는 사람 손을 타지 않는다.** 배포 워크플로가 Infisical에서 값을 받아 서버에 넣는다. 값을
바꾸려면 Infisical에서 고치고 재배포하면 된다 — 서버에 직접 들어가 파일을 고치지 않는다. 키를
새로 추가할 때의 절차와, 넣는 것을 잊었을 때 CI가 어떻게 잡는지는
[설정/비밀관리](docs/secrets-and-config.md)와 [CI·배포](docs/ci-cd.md)에 있다.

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
| [평가 설계](docs/evaluation-design.md) | 파이프라인 넷을 숫자로 재는 법 — 지표 선언, 정답집, 관문 |
| [작업대 사용 설명서](docs/workbench-guide.md) | **팀원이 읽는 글** — 들어가서 무엇을 어떤 순서로 누르는가, 왜 자기 질문을 자기가 못 올리는가 |
| [평가 환경](docs/evaluation-platform.md) | 그 화면이 왜 그렇게 지어졌는가 — 앱을 가른 이유, 인증 없는 선택의 대가, 정답집이 사는 자리 |
| [테스트](docs/testing.md) | `tests/` 구조, mongomock 기반 최소 테스트 케이스, OpenAPI 드리프트 테스트 |
| [설정/비밀관리](docs/secrets-and-config.md) | **비밀값이 어디에 사는가(Infisical)**, `.env`와의 관계와 우선순위, 배포 주입 경로, `Settings` 단일 진입점, 새 키 추가 절차 |
| [Docker](docs/docker.md) | `Dockerfile` / `docker-compose.yml` 사용법 |
| [운영 조회 API](docs/operations-api.md) | `GET /dashboard/sources`(소스별 운영 상태), `GET /metrics/summary`(서비스 지표 스냅샷)의 필드별 계산 근거 |
| [마케팅 자동화](docs/marketing-automation.md) | 그날의 공고로 글을 만들어 **바깥 플랫폼에 올리는** 회차 — 켜는 순서, 브레이크, 플랫폼을 더하는 절차, 3am에 어디를 보는가 |
| [현재 제약](docs/limitations.md) | 지금 못 하는 것과 그 이유 — 실행 조건이 없어 막힌 것(Claude API 키, 정제 배치 미실행, 임베딩, 브라우저 로그인에 남은 값, 인증서 기관)과 아직 코드가 없는 것(collector `fetch_all()` 등) |
| [API 레퍼런스(자동 생성)](docs/api-reference.md) | `openapi.json`으로부터 생성된 엔드포인트/스키마 목록 — 손으로 고치지 않음 |
| [실배포(GCP)](docs/deployment-gcp.md) | 팀원이 접속할 실제 서버 배포 방법, 접속 주소(이름 붙은 HTTPS 주소와 포트를 든 주소), 인증서와 자동 갱신, 오케스트레이터 기계 |
| [CI/CD · 자동 검사](docs/ci-cd.md) | GitHub Actions 워크플로 6개(하나는 **손으로만** 돈다), pre-commit 설치법, lint/타입/커버리지/정적 검사 |
| [FE SDK · 상시 검증](docs/sdk.md) | [`@kang_the_conquoror/crawling-sdk`](https://www.npmjs.com/package/@kang_the_conquoror/crawling-sdk) 설치·사용법, `sdk/` 코드젠·npm 자동 배포, GitHub Actions 서버 검증 스케줄러 |
| [cron 스케줄링](cron/README.md) | 오케스트레이터에서 cron으로 되돌릴 때 쓰는 절차. 평소에는 쓰지 않는다 |
| [Airflow 운영](docs/airflow-operations.md) | 오케스트레이터로 옮긴 파이프라인의 **구조·사용법·되돌리기**. DAG 열한 개가 무엇을 깨우는지, **어느 DAG가 깨어 있는지**, 소스 하나만 다시 돌리는 방법, 조합을 갈아끼우는 방법, 전환 때 짝으로 움직여야 하는 것 |
| [Airflow 설계안](docs/airflow-orchestration-plan.md) | **왜** 그렇게 설계했는지 — 경계·메모리 배분·검증 관문·단계별 순서·위험 |
| [구성 선택지](docs/orchestration-options.md) | 어느 기계 구성으로 운영할지 비교(회의 자료) |

**여기 적힌 규칙은 권장안이 아니라 확정된 표준이다** — 다르게 하고 싶으면 코드부터 바꾸지 않고
문서를 먼저 고친다(`docs/README.md` "문서 작성 원칙" 참고). 각 문서는 "현재 상태"만 담고,
과거 변경 이력은 [`logs/`](logs/)에 문서별로 대응 파일명으로 보관한다.

## 저장소 구조 한눈에

```text
src/collectors/          # 데이터 수집(사이트별 크롤러/OpenAPI 클라이언트) — BaseCollector 상속,
                          # registry.py의 SOURCE_REGISTRY가 소스 등록 단일 지점
src/api/                 # FastAPI 서버 (routers → services → ports(추상) → MongoDB)
                          # 앱이 **둘**이다: 운영 API(main.py)와 평가 작업대(workbench.py).
                          # 작업대는 별도 컨테이너로 돌고 공개 스펙에 나타나지 않는다
src/core/types/persistence/  # MongoDB 문서 구조를 그대로 반영하는 dataclass(유일 진실)
src/core/services/       # 수집 오케스트레이션(crawl_runner)·공통 스키마 정규화(normalize) +
                          # 2단계 데이터 정제 파이프라인(AI 구조화 추출·카테고리화·자격구조화·
                          # 중복병합·버전관리·품질게이트, docs/data-refinement.md 참고)
src/core/ports/          # 교체 가능한 의존의 추상 인터페이스(typing.Protocol) — docs/architecture.md 참고
src/infra/repositories/  # core/ports/의 Protocol을 구현하는 MongoDB 구체 클래스
src/shared/generated/    # 코드젠 산출물(RawSource Enum 등, 손으로 안 고침)
scripts/                 # 실행 스크립트(collector 일괄 실행, 정제 배치 실행, 생성물 재생성, 정적 검사)
scripts/marketing/       # 바깥 플랫폼에 글을 올리는 회차의 진입점과, 그 회차가 아예 돌지
                          # 못한 침묵을 보는 검사(docs/marketing-automation.md 참고)
scripts/orchestration/   # DAG가 부르는 실행 모듈(컨테이너 실행·원격 색인·알림·변형 비교) —
                          # 표준 라이브러리만 쓴다(오케스트레이터 환경에 이 저장소 의존성이 없다)
dags/                    # Airflow DAG 열한 개 + 값의 유일 진입점(_config.py)·자산 이름(_assets.py).
                          # **배선만 둔다** — 로직은 scripts/orchestration/에, 실제 일은 컨테이너 안에서.
                          # 전용 기계에 등록돼 있고, 어느 DAG가 깨어 있는지는
                          # docs/airflow-operations.md "깨어 있는 DAG"가 소유한다
pipelines/               # 사람이 손으로 고치는 선언 — 검색 조합(variants.toml)과 평가 질문 집합.
                          # API가 읽는 시점은 docs/directory-structure.md가 소유한다
                          # (그래서 배포 판정 경로에 들어 있다)
marketing/               # 마케팅 회차가 읽는 선언 — 플랫폼별 상한, 그날 무엇을 쓸 것인가,
                          # 글 틀, 분야별 꼬리말. 사람이 가장 자주 바꾸는 것이 문구여서 코드와 갈랐다
deploy/n8n/              # n8n이 발행 회차를 돌리는 워크플로와 그 강제 명령(회차의 실제
                          # 명령을 이 폴더가 소유한다)
cron/                    # cron으로 되돌릴 때 쓰는 수집 루프와 절차(평소에는 쓰지 않는다)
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
