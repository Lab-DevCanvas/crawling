# AGENTS.md — 이 저장소에서 작업하는 에이전트를 위한 진입점

> 버전: 3.16 · 최종 갱신: 2026-12-25
> 역할/범위: 이 저장소를 처음 여는 에이전트가 **가장 먼저 읽는 문서**다. 무엇을 하는 저장소인지,
> 어떤 명령으로 개발·검증하는지, 어기면 CI가 막는 규칙이 무엇인지, 작업을 끝내기 전에 무엇을
> 확인해야 하는지를 한곳에 모은다. 규칙의 **본문은 여기 쓰지 않는다** — 이름과 한 줄 요약만 적고
> 상세는 `docs/`로 링크한다(같은 사실을 두 곳에서 관리하지 않기 위함). 계층 폴더 안에서의 판단
> 기준은 각 폴더의 `AGENTS.md`가 갖는다(맨 아래 "계층별 `AGENTS.md`" 참고).

> **지금 무엇이 막혀 있는지**는 [`docs/limitations.md`](docs/limitations.md)가 소유한다 — 작업을 시작하기 전에 그 문서를 읽는다.

## 이 저장소는 무엇인가

대학생 대상 공모전·정부 정책·대외활동·채용·주택청약 정보를 13개 소스에서 모아 MongoDB에 저장하고, FastAPI로
조회·검색 API를 제공하고, 그 과정을 스스로 돌리고 감시하는 단일 저장소(모노레포)다.

**저장소에 들어 있는 덩어리 전부와 각자의 소유 문서는 [README의 지도](README.md#이-저장소에-무엇이-들어-있나)가
소유한다** — 여덟 덩어리이고, 아래 데이터 흐름은 그중 네 개(수집·저장·정제·조회)만 설명한다. 나머지
넷(RAG/AI 검색, 오케스트레이션, 마케팅 발행, 평가 작업대)을 데이터 흐름만 읽고 지나치면, 저장소의
절반을 보지 못한 채로 고치게 된다. 지도를 두 벌로 두지 않으려고 여기에는 다시 적지 않는다.

데이터 흐름은 **수집 → 저장 → 정제 → 조회 API** 한 방향이다:
`src/collectors/`의 수집기가 사이트/OpenAPI에서 원본을 가져오고(collector 자신은 MongoDB를 모른다),
`src/core/services/collection/crawl_runner.py`가 그 결과를 소스별 `raw_<source>` 컬렉션과 공통 스키마
`common_activities`에 적재하며, `src/core/services/refinement/`의 정제 파이프라인이 AI 호출로 구조화·분류·중복
병합을 채우고, `src/api/`의 FastAPI 서버가 그 결과를 조회/운영 API로 노출한다. 수집 배치는
오케스트레이터(Airflow)가, 정제 배치는 사람이 수동으로 실행한다.

**이 저장소에는 ASGI 앱이 둘 있다.** 운영 API(`src/api/main.py`)와 **평가 작업대**
(`src/api/workbench.py`). 작업대는 같은 이미지를 다른 실행 명령으로 띄운 **별도 컨테이너**이고,
인증이 없으며, 운영 API의 공개 스펙(`openapi.json`)에 한 경로도 나타나지 않는다. 라우터를
새로 만들면 **그것이 속한 앱**에 등록한다 — 어느 쪽에도 등록하지 않으면
`tests/unit/test_router_registration.py`가 막는다(두 앱을 모두 본다).

**검색 답변의 정답집은 저장소 파일이 아니라 데이터베이스에 있다**
(`evaluation_questions`·`evaluation_candidates`·`evaluation_judgements`). 사람이 작업대에서 만들고,
평가 진입점은 Port로 읽는다. `pipelines/golden/`에 남은 것은 **정제** 기대값뿐이다. 쓰는 법은
[`docs/workbench-guide.md`](docs/workbench-guide.md), 설계는
[`docs/evaluation-platform.md`](docs/evaluation-platform.md)가 소유한다.

**수집과 색인은 Airflow로 옮겨졌다.** 색인은 **수집 회차 자산**(`dags/_assets.py`의
`COLLECTION_ROUND`)에 매달려 수집이 끝나면 이어서 돈다 — 상시 워커는 배포가 내린다(둘이 같은
큐를 보면 저장소 잠금이 뒤쪽을 거절한다). **어느 DAG가 깨어 있는지의 목록은
[`docs/airflow-operations.md`](docs/airflow-operations.md) "깨어 있는 DAG"가 소유한다** — 여기
적지 않는다(같은 사실을 두 곳이 들고 있던 동안 이 문서가 전환 전의 모양을 말했다).
**운영 컨테이너에서 `airflow dags test`·`tasks test`를 돌리지 않는다** — 그렇게 수집이 이틀 멈췄다.
운영 방법과 규칙은 [`docs/airflow-operations.md`](docs/airflow-operations.md)가,
설계 근거는 [`docs/airflow-orchestration-plan.md`](docs/airflow-orchestration-plan.md)가 소유한다.

## 명령어

전제: 저장소 루트에서 실행하고, 모듈 경로는 항상 `src.`/`scripts.`/`tests.` 접두사가 붙은
절대 임포트다(상대 임포트 금지).

```bash
# 설치
pip install -r requirements-dev.txt   # 실행/테스트 의존성 + lint·훅 도구(배포 이미지는 requirements.txt)
pre-commit install                    # 커밋할 때마다 로컬 검사 자동 실행

# 실행
uvicorn src.api.main:app --reload          # 운영 API → http://localhost:8000/docs
uvicorn src.api.workbench:app --port 8002  # 평가 작업대 → http://localhost:8002/workbench
                                           #   데이터 보기 탭은 운영 API의 공개 경로를 부른다 —
                                           #   위 8000번 앱도 함께 띄워야 그 세 탭이 보인다
python scripts/run_collectors.py           # 전체 collector 실행 + MongoDB 적재(cron 진입점)
python scripts/run_refinement.py           # 데이터 정제 배치(ANTHROPIC_API_KEY 필요 — 아래 "지금 못 하는 것")
python scripts/reindex_search.py           # 검색 인덱스 재생성
python scripts/dump_golden_set.py          # 정답집(질문·후보·판정)을 JSON으로 내려받기(읽기 전용)
python scripts/build_golden_set.py --dry-run  # 골든셋 생성 파이프라인(질문·후보·라벨). --questions-only는 호출 0
python scripts/gather_rag_evidence.py --variant baseline  # 정답집 질문을 실제 검색에 돌려 RAG 증거를 만든다
                                           #   질문마다 공급자를 부르므로 비용이다 — `--limit`으로 줄여 본다
python scripts/migrate_golden_set.py       # 파일에 있던 질문을 DB로 옮기기(한 번·멱등·이미 끝났다)
python -m src.collectors.<category>.<site> # 수집기 하나만 단독 실행(적재 없음, 원본 확인용)

# 검증 — CI(.github/workflows/ci.yml)의 test 잡이 도는 것과 같은 순서·같은 명령
python -m alembic upgrade head   # 관계형 저장소 스키마 적용(DATABASE_URL이 있을 때만)
# 아래를 낱낱이 돌리는 대신 이것 하나로 **자동 검사와 같게** 돌릴 수 있다. 이 스크립트는
# 명령을 베껴 들고 있지 않고 `.github/workflows/ci.yml`을 읽는다 — 관문이 늘어나면 여기도
# 자동으로 늘어난다. 베낀 목록은 갈라지고, 이 저장소에서 실제로 아홉 개가 빠진 적이 있다.
python scripts/verify_local.py

python -m ruff check .
python -m ruff format --check .
python -m pytest --cov --cov-report=term-missing        # 커버리지 게이트가 정식 관문이다
python -m coverage report --include='src/*' --fail-under=88       # 폴더별로 따로 판정한다
python -m coverage report --include='scripts/*' --fail-under=88   # 폴더별 하한(docs/ci-cd.md)
python -m mypy src/ scripts/ dags/
python scripts/check_router_schema_separation.py             # 라우터 레이어 규칙(구현된 규칙 전부)
python scripts/check_layer_imports.py                        # 레이어 import 방향
python scripts/check_external_refs.py                        # 저장소 밖 참조
python scripts/check_declared_deps.py                        # 선언되지 않은 묶음
python scripts/check_doc_freshness.py                        # 문서 신선도
python scripts/check_limitations_pointer.py                  # 막힘 문서 길
python scripts/check_repo_paths.py                           # 저장소 안 경로 실재 여부
python scripts/check_env_access.py                           # 환경변수 직접 읽기(Settings 우회)
python scripts/check_token_transport.py                      # 토큰 추출 단일 지점
python scripts/check_profile_minimization.py                 # 프로필 최소수집
python scripts/check_product_events.py                       # 제품 분석 이벤트 선언
python scripts/check_duplicate_schedule.py                   # 수집 예약 중복(cron과 DAG)
python scripts/check_collection_parity.py                    # 수집 경로 동일성(셸과 DAG)
python scripts/check_index_parity.py                         # 색인 경로 동일성(값·신원·울타리)
python scripts/check_registration.py                         # 등록 누락(문서·CI·배포 판정)
python scripts/check_doc_format.py                           # 문서 헤더·이력 로그 서식
python scripts/check_error_codes.py                          # 예외가 기계가 읽을 code를 들고 있는가
python scripts/check_retry_policy.py                         # 작업 재시도·상한이 정책 표와 같은가
python scripts/check_console_encoding.py                     # 콘솔 출력 인코딩 고정
python scripts/check_server_address.py                       # 서버 주소 표기 일치
python scripts/check_workflow_secrets.py                     # 워크플로 비밀값 취급
python scripts/check_infisical_parity.py                     # 비밀값 저장소와 설정 키 일치(CI 전용 — 자격증명이 필요하다)
python scripts/gen_deployment_overview.py --check                             # 배포 구조 문서 드리프트
python scripts/gen_variants_reference.py --check                              # 조합 명세 드리프트
python scripts/gen_observability_policy.py --check                            # 관측·감사 정책 드리프트
python scripts/gen_api_docs.py && git diff --exit-code docs/api-reference.md  # 생성물 드리프트(CI 마지막 스텝)

# 디버깅용 — 관문이 아니다(위 명령이 전부 도는 것을 대신하지 않는다)
python scripts/check_router_schema_separation.py --rule inline_model  # 규칙 하나만 돌려보기

# 생성물 재생성(손으로 고치지 않는다 — 재생성을 잊으면 테스트·CI가 실패한다)
python scripts/gen_openapi_spec.py      # openapi.json
python scripts/gen_api_docs.py          # docs/api-reference.md
python scripts/gen_deployment_overview.py  # docs/deployment-overview.md (deploy/topology.toml + 컨테이너 목록)
python scripts/gen_variants_reference.py   # docs/rag-variants-reference.md (조합·질문 묶음 선언)
python scripts/gen_observability_policy.py # docs/observability-policy.md (deploy/observability.toml)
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
| 도메인(core) | `src/core/` | 도메인 타입·로직·추상 인터페이스 | `fastapi`, `pymongo`, `bson`, `src.api`, `src.infra`, AI 공급자 SDK(`anthropic`·`openai` 등) |
| infra | `src/infra/` | 저장 기술(문서·관계형) 쿼리·연결, AI 공급자 SDK·엔드포인트, Port 구현 | `fastapi`, `src.api` |
| collectors | `src/collectors/` | 수집·파싱(저장은 호출자 몫) | `fastapi`, `pymongo`, `bson`, `src.api`, `src.infra` |
| shared | `src/shared/` | 전 계층이 쓰는 설정·예외·코드젠 산출물 | `fastapi`, `pymongo`, `bson`, `src.api`, `src.core`, `src.infra`, `src.collectors` |

조립(구체 클래스를 실제로 만드는 지점)은 두 곳뿐이다 — API는 `src/api/deps.py`, 배치는 각
`scripts/*.py`. 근거는 [`docs/architecture.md`](docs/architecture.md).

**`dags/`는 이 표 밖에 있다.** 오케스트레이터는 이 저장소와 환경을 공유할 수 없어
(`requirements-airflow.txt`) `src.*`를 불러올 수 없다. 그래서 `dags/`에는 배선만 두고 실제 일은
컨테이너 안에서 한다 — 그 배선이 부르는 실행 모듈은 `scripts/orchestration/`에 있고 표준
라이브러리만 쓴다. 쓰는 방법은 [`docs/airflow-operations.md`](docs/airflow-operations.md),
근거는 [`docs/airflow-orchestration-plan.md`](docs/airflow-orchestration-plan.md) 7절이 소유한다.

## 하드 규칙 (어기면 CI가 막는다)

| 규칙 | 무엇이 검사하는가 | 상세 |
|---|---|---|
| 라우터 파일에 pydantic 모델을 인라인 정의하지 않는다(요청/응답 모델은 `src/api/schemas/`) | `check_router_schema_separation.py` `inline_model` | [layer-responsibilities](docs/layer-responsibilities.md) |
| 라우터 핸들러가 응답 모델을 직접 조립하지 않는다(변환은 `src/api/presenters/`) | 같은 검사 `response_construction` | [layer-responsibilities](docs/layer-responsibilities.md) |
| `responses=`에 넘기는 에러 문서화 dict를 라우터에 인라인 정의하지 않는다(`src/api/responses/`) | 같은 검사 `responses_doc` | [layer-responsibilities](docs/layer-responsibilities.md) |
| `HTTPException`을 직접 raise하지 않는다 — 도메인 예외를 그대로 전파시키고 중앙 핸들러가 변환한다 | 같은 검사 `http_exception` | [error-handling-and-logging](docs/error-handling-and-logging.md) |
| 타입 없는 반환 금지 — 반환 애너테이션과 `response_model=` 모두 named 모델이어야 한다(204만 예외 없이 `-> None`) | 같은 검사 `typed_response` | [layer-responsibilities](docs/layer-responsibilities.md) |
| 레이어 import 방향을 뒤집지 않는다(도메인 계층은 저장 기술·HTTP·어느 AI 공급자인지를 모른다) | `check_layer_imports.py` | [architecture](docs/architecture.md) |
| 도메인 계층은 벤더 SDK를 import하지 않는다(구현은 `src/infra/`에 둔다) | `check_layer_imports.py`(`AI_PROVIDER_SDKS`, `STORAGE_DRIVERS`) | [architecture](docs/architecture.md) |
| 엔드포인트 주소·인증을 도메인에 두지 않고, 주소의 기본값은 `Settings`가 갖는다 | 리뷰 — 검사기는 SDK import만 막는다 | [architecture](docs/architecture.md) |
| 임포트는 항상 `src.`/`scripts.`/`tests.` 접두사가 붙은 절대 임포트다(상대 임포트 금지) | `ruff check .`의 TID252(`ban-relative-imports = "all"`) | [directory-structure](docs/directory-structure.md) |
| 함수 하나의 갈림길은 15개까지다. 넘으면 상한을 올리거나 `noqa`를 달지 말고 단계로 나눈다 | `ruff check .`의 `C901` | [coding-standards](docs/coding-standards.md) |
| "지금/오늘"은 시간대를 명시해 KST로 구한다(`date.today()`/`datetime.now()` 금지) | `ruff check .`의 `DTZ`(DTZ005/DTZ011) | [coding-standards](docs/coding-standards.md) |
| 저장소 밖 자료를 참조하지 않는다(다른 저장소·프로젝트 이름, 저장소 밖 문서·경로, 요구사항 관리 티켓 코드, 저장소 밖 인터뷰 기록, 저장소 밖 설계 산출물) | `check_external_refs.py` | [ci-cd](docs/ci-cd.md) |
| 직접 들여오는 바깥 묶음은 모두 requirements에 선언한다(딸려 들어온 덕에 도는 묶음은, 끌어오던 쪽이 떼는 날 한꺼번에 깨진다) | `check_declared_deps.py` | [ci-cd](docs/ci-cd.md) |
| 현재 상태 문서를 고치면 판 머리말과 짝이 되는 `logs/` 이력을 함께 올린다 | `check_doc_freshness.py` | [ci-cd](docs/ci-cd.md) |
| 입구 문서(`README.md`·`AGENTS.md`·`docs/ci-cd.md`)는 `limitations.md`로 가는 길을 둔다(소유자만 알면 입구만 읽은 사람이 잘못된 전제로 일한다) | `check_limitations_pointer.py` | [ci-cd](docs/ci-cd.md) |
| 문서·주석이 인용하는 저장소 안 경로는 실재해야 한다(구조를 옮기면 인용도 같은 작업에서 고친다) | `check_repo_paths.py` | [ci-cd](docs/ci-cd.md) |
| 배포 스크립트의 **원격 명령 안에는 리터럴 `
`도 큰따옴표도 쓰지 않는다** — 그 명령은 큰따옴표 한 덩어리라, 셸이 오류로 잡지 않은 채 **뒤의 줄들이 통째로 사라진다** | `tests/unit/test_deploy_rehearsal.py`의 두 시험 | [배포](docs/deployment-gcp.md) |
| 새 라우터는 **그것이 속한 앱**에 등록한다(운영 `src/api/main.py` 또는 작업대 `src/api/workbench.py`). 작업대 라우터가 운영 앱에 실리면 공개 스펙이 오염된다 | `tests/unit/test_router_registration.py`(두 앱을 모두 본다) | [평가 환경](docs/evaluation-platform.md) |
| 검증 명령 목록은 **CI와 같은 순서**로 적는다 | `tests/unit/test_agents_md_gate_list.py` | [ci-cd](docs/ci-cd.md) |
| 기계가 낸 후보는 그 자체로 정답이 되지 않는다 — 평가가 읽는 정답집은 **사람의 판정만** 입력으로 받는다(후보가 정답이 되면 평가가 자기 출력을 자기 정답으로 채점한다) | `tests/unit/test_golden_set_repository.py`의 `test_candidates_are_not_an_input` | [evaluation-design](docs/evaluation-design.md) |
| 현재 상태 문서는 버전·갱신일과 역할/범위 두 줄로 시작하고, 이력 로그는 대응 문서 인용 블록·항목 제목 서식·날짜 역순을 지킨다 | `check_doc_format.py` | [docs/README.md](docs/README.md) "로그 파일의 형식" |
| `src/`의 모든 예외가 `AppError` 계층 안에 있고, 상태를 `status_code`가 아닌 `http_status`로 적으며, 두 예외가 같은 `code`를 쓰지 않는다 | `check_error_codes.py` | [docs/auto-repair-loop-plan.md](docs/auto-repair-loop-plan.md) "분류" |
| 오케스트레이터 작업의 재시도·간격·작업 상한이 정책 표와 같고, 재시도가 있으면 간격이 적혀 있고, 컨테이너를 띄우는 작업에는 작업 상한이 있다 | `check_retry_policy.py` | [docs/error-handling-and-logging.md](docs/error-handling-and-logging.md) "오케스트레이터 작업의 재시도" |
| 예외는 `src/shared/errors/`에 정의하고, HTTP 변환은 `src/api/errors/`가 한다 | `check_layer_imports.py`(도메인 계층의 `fastapi` 금지) + 리뷰 | [exceptions](docs/exceptions.md) |
| 설정은 `src/shared/config`의 `Settings` 단일 진입점으로만 읽는다(`os.environ`/`os.getenv` 직접 읽기 금지). `.env`는 **실행할 때만** 올린다 — `load_dotenv()`를 모듈 바닥에 두면 불러오기만 해도 프로세스 환경이 바뀌므로, `scripts/env_file.py`의 `load_env_file()`을 `main()` 안에서 부른다. **환경이 갈린 곳에서는 그 환경의 "한 곳"이 진입점이다** — 오케스트레이터는 `dags/_config.py`, 회차 연기 이미지는 그 두 진입점(그 환경에는 `Settings`를 불러올 의존성이 없다) | `check_env_access.py`(범위와 제외 사유의 단일 출처는 `scripts/checks/env_access.py`) | [secrets-and-config](docs/secrets-and-config.md) |
| 한국어를 출력하는 진입점은 `force_utf8_output()`을 부른다 — 부르지 않으면 윈도우 콘솔에서 그 출력이 죽어 **하던 일은 끝났는데 종료 코드만 1이 되는** 관문이 된다 | `check_console_encoding.py` | [ci-cd](docs/ci-cd.md) |
| 같은 일을 깨우는 자리가 **둘 다 켜져 있지 않다** — 활성 crontab 항목이 있으면 수집 DAG가, 배포 스크립트가 상시 색인 워커를 띄우면 색인 DAG가 멈춘 상태로 태어나야 한다 | `check_duplicate_schedule.py` | [airflow-operations](docs/airflow-operations.md) "전환" |
| 지금 쓰는 셸 수집 경로와 DAG 배선이 **같은 명령을 띄운다**(모양·값 두 축) — 전환 뒤 "결과가 전과 같다"를 말할 근거다 | `check_collection_parity.py` | [airflow-orchestration-plan](docs/airflow-orchestration-plan.md) 9.2 |
| 배포가 세운 묶음과 색인 배선이 **같은 묶음에 같은 신원으로** 닿는다(값·신원·울타리 세 축) — 경로만 맞고 신원이 틀려 색인 회차가 전부 거절된 일이 있다 | `check_index_parity.py` | [airflow-orchestration-plan](docs/airflow-orchestration-plan.md) 9.2 |
| `dags/`와 그것이 불러오는 `scripts/orchestration/`은 **저장소 코드(`src/`)와 저장 기술을 불러오지 않는다** — 오케스트레이터 환경에는 그 의존성이 없어 DAG가 뜨지 않는다 | `tests/unit/test_dag_thinness.py` | [airflow-orchestration-plan](docs/airflow-orchestration-plan.md) 7절 |
| **새로 더한 구조물은 등록되어야 하는 자리에 전부 등록한다** — 새 최상위 폴더는 디렉터리 문서에, 런타임 선언 폴더는 배포 판정 경로에, 새 검사기(관문)는 CI·pre-commit·이 문서에 — 보고만 하는 스크립트는 `GATE_EXEMPT`에 사유와 함께, 새 DAG는 파싱 확인에. 빠뜨려도 **아무것도 실패하지 않으므로** 기계가 본다 | `check_registration.py`(부류와 예외 사유의 단일 출처는 `scripts/checks/registration.py`) | 아래 "구조물을 더할 때" |
| `Settings` 필드와 `.env.example` 키는 1:1로 대응한다 | `tests/unit/test_env_example_alignment.py` | [secrets-and-config](docs/secrets-and-config.md) |
| 조립(DI)은 의존성 배선 한 곳(`src/api/deps.py`)과 **앱마다의 조립 지점**(운영 `src/api/main.py`, 평가 작업대 `src/api/workbench.py`), 배치는 각 스크립트 — 그 자리에서만 구체 클래스를 만든다. 그 목록의 단일 출처는 `scripts/checks/layer_imports.py`의 `UNRULED_FILES`이고 사유가 항목마다 붙어 있다 | `check_layer_imports.py` + 리뷰 | [architecture](docs/architecture.md) |
| 생성물(`openapi.json`, `docs/api-reference.md`, `docs/deployment-overview.md`, `docs/rag-variants-reference.md`, `docs/observability-policy.md`, `src/shared/generated/`)은 손으로 고치지 않고 재생성한다 | 드리프트 검사(CI·pre-commit) + `tests/unit/test_openapi_spec.py` 등 | [ci-cd](docs/ci-cd.md) |
| 모듈 docstring은 파일 성격에 맞는 서식(수집 소스 진입 모듈=6항목 / 실행 진입점=실행법·로직 위치 / 그 밖=역할과 경계)을 따르고, 동작이 바뀌면 같은 작업에서 함께 고친다 | 리뷰 | [coding-standards](docs/coding-standards.md) §6 |

**규칙에는 예외를 만들지 않는다.** 규칙을 지킬 수 없다고 판단되면 예외를 문서에 적는 대신, 코드가
규칙을 지키게 바꾸거나 규칙 자체를 고친다.

검사가 언제 어디서 도는지(워크플로 7개, pre-commit 훅)의 단일 목차는 [`docs/ci-cd.md`](docs/ci-cd.md)다.

## 구조물을 더할 때 — 등록하지 않으면 그 자리는 검사 밖이다

이 저장소에서 반복된 결함의 **공통 원인은 하나**다: 새 구조물을 더할 때 등록할 자리가 여러 곳이고
그 등록을 사람이 기억해야 했다. 빠뜨려도 아무것도 실패하지 않아 오래 남았다.

| 더하는 것 | 등록할 자리 |
|---|---|
| **새 최상위 폴더** | [`docs/directory-structure.md`](docs/directory-structure.md)의 트리와 책임표(그 문서가 단일 진실을 자임한다) |
| **런타임에 읽는 선언 폴더** | `scripts/should_deploy.sh`의 배포 판정 경로 + `.dockerignore`에서 제외하지 않기 |
| **새 검사기** | 관문이면 `.github/workflows/ci.yml` · `.pre-commit-config.yaml` · 이 문서의 명령 목록(세 자리 전부). 관문이 아니라 보고만 하는 스크립트는 `scripts/checks/registration.py`의 `GATE_EXEMPT`에 사유와 함께 등록한다 |
| **새 DAG** | `tests/dags/test_dag_parsing.py`(올라가는지 보는 유일한 자리) + 개수를 적은 안내 문서 |
| **새 진입점 스크립트**(`scripts/*.py`·`*.sh`) | [`docs/directory-structure.md`](docs/directory-structure.md)의 **트리**(책임표만으로는 부족하다 — 트리를 읽는 사람에게는 없는 스크립트가 된다) |
| **마케팅 선언의 분야 이름**(`prefers`·꼬리말) | 이름의 단일 출처는 `src/core/services/refinement/categorization.py`의 `CATEGORY_CHOICES`(+ 재분류가 닿지 않은 `LEGACY_CATEGORIES`). 꼬리말은 분야 전부와 `default`를 덮어야 한다 |
| **오케스트레이션이 넘기는 새 인자** | 그 인자를 받는 진입점의 `add_argument`(받지 않으면 그 DAG의 모든 회차가 인자 오류로 끝난다) |
| **검색 축의 새 구현**(자르는 방식·낱말 일치·관련성 판정·질문 해석) | 등록표(`src/api/deps.py`의 조립표 또는 `src/core/services/chunking.py`) + 조합 선언(`pipelines/variants.toml`) + 자르는 방식이면 **청크 ID 골든**. 절차와 그 각각을 무엇이 검증하는지는 [`docs/rag-variants-plan.md`](docs/rag-variants-plan.md) §7이 소유하고, 그 일을 **실제로 하는 순서**는 [`docs/rag-variants-guide.md`](docs/rag-variants-guide.md)가 소유한다 — 등록하면 적합성 시험이 **저절로** 그 구현을 보고, 빠뜨리면 조립·기동이 거절한다 |

**이 표를 사람이 따르지 않아도 된다** — `check_registration.py`와 두 테스트
(`tests/unit/test_entrypoint_flags.py`, `tests/unit/test_dag_count_in_docs.py`)가 전부 기계로
확인한다. 등록하지 않으면 빨간불이고, 등록하지 않는 것이 맞다면 **이유를 함께** 등록한다
(`STRUCTURE_EXEMPT`·`GATE_EXEMPT`) — 이유 없는 예외는 영구히 남아 그 자리를 다시 검사 밖으로
만든다.

## 교체 가능한 외부 의존을 더할 때

AI 공급자, 저장 기술, 외부 API처럼 **같은 일을 다른 것으로도 할 수 있는** 의존은 아래 순서로
넣는다. 한 곳이라도 건너뛰면 그 의존이 도메인에 박히고, 바꿀 때 도메인을 고쳐야 한다.

1. **계약을 먼저 쓴다** — `src/core/ports/`에 Port를 둔다. 도메인은 이것만 본다.
2. **구현은 `src/infra/`에 둔다** — 벤더 SDK를 import하는 곳, 엔드포인트와 인증을 만드는 곳은
   여기뿐이다. 주소 같은 값은 코드가 아니라 `Settings`에서 받는다.
3. **조립은 `src/api/deps.py`·앱마다의 조립 지점·각 배치 스크립트에서만 한다** — 도메인이 구현을 직접 만들면
   어느 공급자가 도는지 코드만 보고는 알 수 없다.
4. **빠뜨리면 그 자리에서 실패하게 한다** — "안 넘기면 알아서 기본값을 쓰는" 편의를 두지 않는다.
   조용한 기본값은 무엇이 돌았는지 아무도 모르는 상태를 만든다.
5. **금지 목록에 등록한다** — `scripts/checks/layer_imports.py`의 단일 출처
   (`AI_PROVIDER_SDKS`, `STORAGE_DRIVERS`)에 SDK 이름을 더한다. 등록하지 않으면 그 의존은
   규칙 **밖**에 있고, 도메인에 박혀도 검사가 통과한다.
6. **검사가 실제로 잡는지 확인한다** — 위반이 0임을 확인한 뒤 결함을 주입해 본다. import 형태가
   여러 가지이므로(`import x`, `from x import y`, 점 표기) 한 형태만 막히면 다른 형태로
   빠져나간다.

외부 평가 지표를 끼우는 자리는 셋이다 — `src/core/services/evaluation/adapters.py`(경계),
`src/core/services/evaluation/registry.py`(등록), `pipelines/evaluation_metrics.toml`(선언). 비용이
드는 지표는 `needs_budget = true`로 선언하고 기본 묶음에는 구현을 두지 않는다.

### 계약을 두 겹으로 나누는 경우

정책(프롬프트, 인젝션 방어, 품질 기준)이 끼는 의존은 **작업 Port**(도메인이 요구하는 일)와
**능력 Port**(공급자가 할 수 있는 일)로 나눈다. 한 겹만 두면 그 정책이 공급자 구현으로 들어가고,
공급자를 더할 때마다 다시 구현해야 하며 **한 번 빠뜨리면 그 경로의 정책만 조용히 사라진다.**
나누면 정책은 도메인 한 곳에 남는다. 정제 AI가 그 예다
([data-refinement](docs/data-refinement.md)).

이 구분이 **여러 공급자를 엮는 자리**도 만든다 — 싸고 빠른 공급자로 먼저 걸러내고 모자랄 때만
비싼 쪽으로 올리는 구성을 조립 지점에서 꽂을 수 있고, 도메인은 그 변화를 모른다
(`src/core/services/refinement/staged_extractor.py`).

### 동기/비동기는 경로의 사정에 맞춘다

요청을 받아 응답하는 경로는 비동기, 배치 경로는 동기로 둔다. 한쪽에 맞추려고 다른 쪽을 바꾸지
않는다 — 이득 없이 호출부와 테스트 전체를 함께 바꾸게 되고, 동작이 같다는 것을 보장해야 하는
상황에서 위험만 늘린다.

### 동작이 같다는 것을 어떻게 보이는가

외부 호출을 감싸는 구조를 바꿀 때는, **보내는 요청을 골든으로 고정한 뒤** 리팩터한다. 모델
응답은 호출마다 달라 비교 기준이 못 되지만 요청은 결정적이라 바이트 단위로 견줄 수 있다
(`tests/unit/test_ai_request_contract.py`, `tests/fixtures/ai_contract/`).

골든을 자동 재생성하는 수단은 두지 않는다 — 한 번의 재생성으로 증명력이 통째로 사라진다.
골든이 없으면 통과가 아니라 실패시킨다.

## 작업을 끝내기 전 체크리스트

1. 바꾼 코드의 동작·구조를 서술하는 문서가 지금도 맞는가? (모듈 docstring 포함)
2. 구조가 바뀌었다면 [`docs/directory-structure.md`](docs/directory-structure.md)의 트리와 책임표가 맞는가?
3. 엔드포인트·스키마가 바뀌었다면 생성물(`openapi.json`, `docs/api-reference.md`, SDK)을 재생성했는가?
   라우터를 새로 만들었다면 **그것이 속한 앱**(운영 `src/api/main.py` 또는 작업대 `src/api/workbench.py`)에 `app.include_router(...)`로 등록했는가? — 등록을
   빠뜨리면 엔드포인트가 앱에 없고, 그러면 생성물도 바뀌지 않아 드리프트 검사가 조용히 통과한다.
4. [`docs/limitations.md`](docs/limitations.md)의 제약 중 **해소된 것이 있는가?** 있으면 표에서 지우고
   해당 기능 문서를 갱신한다.
5. 새로 생긴 제약·미결정 사항이 있는가? 있으면 [`docs/limitations.md`](docs/limitations.md)에 추가한다.
6. 바꾼 문서의 버전(`MAJOR.MINOR`)과 최종 갱신일을 올리고 대응 이력 로그에 항목을 남겼는가?
   로그 파일명은 대응 문서의 파일명을 따르되, 이름이 겹치거나 여러 문서를 한 세트로 묶을 때는
   문서군을 가리키는 이름을 쓴다(`logs/AGENTS.md`, `logs/cron.md`) — 규칙은
   [`docs/README.md`](docs/README.md) "로그 파일의 형식"이 소유한다.
7. 저장소 밖 참조나 중복 서술을 새로 만들지 않았는가?
8. 작업대(`/workbench`)의 **동작**을 바꿨다면 [`docs/workbench-guide.md`](docs/workbench-guide.md)의
   절차가 지금도 맞는가? 그 문서는 코드를 읽지 않는 팀원이 보는 글이라, 틀리면 사람이 틀린
   순서로 누른다.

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
브라우저 로그인에 남은 값)은 [`docs/limitations.md`](docs/limitations.md)가 소유한다. **결함으로 오해해 구현을
제안하기 전에 먼저 읽는다.**

## 문서 지도 — "이걸 알고 싶으면 이 문서"

전체 목차는 [`docs/README.md`](docs/README.md). 각 문서가 소유한 사실은 다음과 같다.

| 알고 싶은 것 | 문서 |
|---|---|
| 네이밍, 파일 성격별 docstring 서식, 의존성·환경변수 기본 원칙 | [coding-standards.md](docs/coding-standards.md) |
| **배포된 서버의 구조** — 어떤 기계가 무엇을 책임지고 누가 누구를 깨우는가(자동 생성) | [deployment-overview.md](docs/deployment-overview.md) |
| 전체 디렉토리 트리, 폴더별 역할, 파일 네이밍 | [directory-structure.md](docs/directory-structure.md) |
| `src/api/` 안에서 코드를 어느 레이어에 둘지 | [layer-responsibilities.md](docs/layer-responsibilities.md) |
| 왜 Port(추상 인터페이스)로 분리하는지, 조립 지점이 어디인지 | [architecture.md](docs/architecture.md) |
| raw/common 컬렉션 구조, dedup 키, 인덱스, 검색 설계 | [mongodb-schema.md](docs/mongodb-schema.md) |
| AI 데이터 정제 파이프라인 각 단계가 무엇을 채우는지 | [data-refinement.md](docs/data-refinement.md) |
| `BaseCollector` 뼈대, 소스 13종의 수집 방식, 신규 소스 추가 절차 | [collector-integration.md](docs/collector-integration.md) |
| 어디서 예외를 잡고 무엇으로 바꾸는지, 로그 포맷·레벨, RFC 9457 응답 | [error-handling-and-logging.md](docs/error-handling-and-logging.md) |
| **무엇을 어디에 얼마나 남기고 알림에 무엇을 싣는가** — 경계·실패, 추적 식별자, 보존 기간, 역추적 첨부, 비밀값 가리기(자동 생성) | [observability-policy.md](docs/observability-policy.md) |
| 예외 클래스 전체 목록(상태코드·에러코드)과 새 예외 추가 절차 | [exceptions.md](docs/exceptions.md) |
| 테스트를 어디에 어떤 모양으로 두는지, mongomock fixture | [testing.md](docs/testing.md) |
| `.env` 규칙, `Settings` 단일 진입점, 비밀값 주입 | [secrets-and-config.md](docs/secrets-and-config.md) |
| `Dockerfile` / `docker-compose.yml` 범위 | [docker.md](docs/docker.md) |
| 실제 배포(GCP VM + OS cron)와 접속 정보 | [deployment-gcp.md](docs/deployment-gcp.md) |
| 문서·주석이 쓰는 자체 낱말의 뜻(회차·원장·관문·지문·쪽지·세대·조합·브레이크) | [glossary.md](docs/glossary.md) |
| 어떤 검사가 언제 도는지(워크플로 7개, pre-commit) | [ci-cd.md](docs/ci-cd.md) |
| FE SDK 사용법, 코드젠·npm 배포, 상시 서버 검증 | [sdk.md](docs/sdk.md) |
| `/dashboard/sources`·`/metrics/summary` 각 필드의 계산 근거 | [operations-api.md](docs/operations-api.md) |
| 지금 못 하는 것과 그 이유 | [limitations.md](docs/limitations.md) |
| 파이프라인 평가의 설계 — 무엇을 재고, 어떻게 판정하고(관문), 정답집을 어떻게 두는가 | [evaluation-design.md](docs/evaluation-design.md) |
| 작업대를 **쓰는 법**(팀원이 읽는 글) — 무엇을 어떤 순서로 누르는가, 막혔을 때 무엇을 보는가 | [workbench-guide.md](docs/workbench-guide.md) |
| 그 화면이 **왜 그렇게 지어졌는가** — 앱을 가른 이유, 인증 없는 선택의 대가, 정답집이 사는 자리, 외부 평가 도구를 끼우는 자리 | [evaluation-platform.md](docs/evaluation-platform.md) |
| 지표 선언 표(임계·최소 표본) — 선언 파일에서 생성되므로 손으로 고치지 않는다 | [evaluation-reference.md](docs/evaluation-reference.md) |
| 제품 분석(PostHog)이 무엇을 보내고 보내지 않는가, **Sentry와 PostHog를 켜는 순서** | [product-analytics.md](docs/product-analytics.md) |
| 팀이 함께 골든셋을 만드는 작업대와 조합 비교 평가의 **계획**(결정·범위·지울 것) | [evaluation-workbench-plan.md](docs/evaluation-workbench-plan.md) |
| 검색 조합을 **갈아끼우는 절차** — 지금 어떤 조합이 있고, 바꾸고 되돌리는 순서, 어느 층에서 거절되는가, 용어 정의 | [rag-variants-guide.md](docs/rag-variants-guide.md) |
| 조합 **명세** — 단계별로 무엇이 다르고 각 조합이 무엇을 포기하는가, 어느 조합이 세대를 새로 요구하는가(자동 생성) | [rag-variants-reference.md](docs/rag-variants-reference.md) |
| 검색의 **축을 갈아끼우는 구조** — 축을 하나 더하는 절차, 무엇이 어느 층에서 검증되는가(선언·조립·기동·CI·배포 후), 남은 단계 | [rag-variants-plan.md](docs/rag-variants-plan.md) |
| 데이터 스키마를 앞으로 어떻게 바꾸는가 | [schema-redesign-plan.md](docs/schema-redesign-plan.md) |
| 엔드포인트·스키마 목록(자동 생성) | [api-reference.md](docs/api-reference.md) |
| cron 스케줄 등록 방법 | [cron/README.md](cron/README.md) |
| Airflow DAG 열두 개가 무엇을 깨우는지, **어느 DAG가 깨어 있는지**, 소스 하나만 다시 돌리는 방법, 조합을 갈아끼우는 방법, 전환·되돌리기 | [airflow-operations.md](docs/airflow-operations.md) |
| **왜** 그렇게 설계했는지 — 경계·메모리 배분·검증 관문·단계별 순서·위험·미해결 | [airflow-orchestration-plan.md](docs/airflow-orchestration-plan.md) |
| 어느 기계 구성으로 운영할지(회의 비교 자료) | [orchestration-options.md](docs/orchestration-options.md) |
| 문서가 지금 이 모습이 된 이유(변경 이력) | [logs/](logs/) |

## 계층별 `AGENTS.md`

폴더 안에서의 판단 기준(무엇을 하지 말 것, 새 파일을 어디에 만들 것)은 각 계층이 갖는다.

- [`src/api/AGENTS.md`](src/api/AGENTS.md) — FastAPI 서버 계층
- [`src/core/AGENTS.md`](src/core/AGENTS.md) — 도메인 계층(타입·도메인 서비스·Port)
- [`src/infra/AGENTS.md`](src/infra/AGENTS.md) — 저장소 구현 계층(문서 저장소 + 관계형 저장소)
- [`src/collectors/AGENTS.md`](src/collectors/AGENTS.md) — 수집 계층(신규 수집 소스 추가 절차 포함)
- [`src/shared/AGENTS.md`](src/shared/AGENTS.md) — 전 계층 공용(설정·예외·코드젠 산출물)
