# 프로젝트 전반 이력 로그

> **이 문서의 역할/범위**: `docs/*.md` 어느 한 문서에 딱 대응되지 않는, 프로젝트 전반의 날짜순
> 실행 이력 — 특히 기존 flat 구조(`common/`, `government-policy/`, `contest/`, `job/`, `main.py`)
> 에서 지금의 `src/` 기반 구조로 옮긴 이력을 담는다. **이 파일은 로그다 — "현재 어떤 구조인지"는
> [`../docs/directory-structure.md`](../docs/directory-structure.md)를 본다.** 개별 문서에 대응하는
> 이력은 각 `logs/<문서명>.md`에 있다(`docs/README.md` "이력은 logs/에 있다" 참고).
>
> **기간**: 2026-08-24 ~ 2026-09-04(계속 追記)

## 실행 이력 (2026-08-24, Seed `seed_5a1c55b6fc93` 실행)

| 이전 위치 | 새 위치 | 비고 |
|---|---|---|
| `common/base_collector.py` | `src/collectors/base.py` | 클래스/동작 변경 없음, import 경로만 |
| `common/period.py` | `src/collectors/period.py` | 동일 |
| `government-policy/bokjiro/` | `src/collectors/government_policy/bokjiro/` | `res/` 폴더(과거 결과 JSON)째로 이동, 이력 보존 |
| `government-policy/youthcenter/` | `src/collectors/government_policy/youthcenter/` | 동일 |
| `contest/linkareer/` | `src/collectors/contest/linkareer/` | 동일 |
| `contest/allcon/` | `src/collectors/contest/allcon/` | 동일 |
| `contest/campuspick/` | `src/collectors/contest/campuspick/` | 동일 |
| `contest/data_go_kr/` | `src/collectors/contest/data_go_kr/` | 동일 |
| `job/saramin.py`, `job/jobkorea.py` | `src/collectors/job/*.py` | `main.py`도 새 경로로 import 수정, `SaraminCollector`/`JobkoreaCollector`로 리팩토링 |
| (신규) | `src/api/`, `src/common/`, `scripts/`, `tests/`, `cron/`, `docs/` | 이번에 새로 생성 |
| (신규, 2026-08-24) | `src/collectors/activity/{linkareer,campuspick,allforyoung}/` | 대외활동(공모전 제외) collector 3종 신규 |
| (신규, 2026-08-24) | `src/infra/repositories/raw_repository.py` | 함수형이던 `raw_store.py`를 `RawRepository` 클래스로 격상, `raw_store.py` 삭제 |

각 사이트 모듈의 `sys.path.insert(...)` 깊이와 `.env` 상대경로(`load_dotenv(...)`)는 폴더 depth가
2단계 늘어난 만큼(`government-policy/bokjiro/` → `src/collectors/government_policy/bokjiro/`)
`../..` → `../../../..`로 수정했다. `from common.xxx import ...`는 전부
`from src.collectors.xxx import ...`로 바뀌었다.

**이동 후 검증**: `allcon.py`, `youthcenter.py`를 새 경로에서 직접 `python
src/collectors/.../<site>.py`로 실행해 정상 수집·저장(res/ 생성)됨을 확인했다(2026-08-24).
신규 대외활동 collector 3종(`linkareer_activity` 60건, `campuspick_activity` 24건, `allforyoung`
19건)도 동일하게 직접 실행해 실제 사이트에서 정상 수집·저장됨을 확인했다. `pytest -q` 43개 테스트
전부 통과(2026-08-24 기준).

## 신규 생성 항목 요약

- **`src/api/`**: FastAPI 서버(`main.py`, `deps.py`, `errors.py`, `core/{config,db,logging}.py`,
  `routers/{activities,raw}.py`, `services/{activity_service,raw_service}.py`,
  `schemas/{activity,raw}.py`).
- **`src/common/normalize.py`**: collector 결과 → MongoDB `common_activities` 정규화 매핑.
- **`src/infra/repositories/`**: `RawRepository`(raw 컬렉션) + `ActivityRepository`(common_activities)
  — 둘 다 API 서버뿐 아니라 `scripts/run_collectors.py`도 쓰기 때문에 `src/api/` 밖에 둔다
  (`mongodb-schema.md` "RawRepository / ActivityRepository" 절 참고).
- **`src/collectors/activity/`**: 대외활동(공모전 제외, 2026-08-24 신규) — `linkareer_activity`,
  `campuspick_activity`, `allforyoung` 3개 collector(`collector-integration.md` §4 참고).
- **`scripts/run_collectors.py`**: 전체 collector 실행 + MongoDB 적재 단일 진입점(cron 대상,
  2026-08-24 기준 총 11개 collector: 정부정책 2 + 공모전 4 + 대외활동 3 + job 2).
- **`tests/`**: mongomock 기반 API 테스트 + unit 테스트 56개.
- **`cron/`**: 임시 cron 설정 예시.
- **`Dockerfile`, `docker-compose.yml`, `.dockerignore`**: 로컬 데모 실행 환경.
- **`requirements.txt`**: `fastapi`, `uvicorn`, `pydantic-settings`, `pymongo`, `dnspython`(Atlas
  `mongodb+srv://` 접속용), `pytest`, `pytest-cov`, `mongomock` 추가.

## `main.py`(job 크롤링)는 사실상 레거시가 됐다 (2026-08-24 갱신)

기존 `main.py`는 jobs/contests/policies/activities 4개 카테고리를 한 파일에서 오케스트레이션했지만,
contests/policies는 실제로는 항상 빈 배열을 반환하는 TODO 상태였다(`crawl_contests` 등). 첫 작업으로
실제 구현된 6개 소스가 `scripts/run_collectors.py`로 이전됐고, **이어서 job/(사람인·잡코리아)도
`SaraminCollector`/`JobkoreaCollector`(BaseCollector 계열, `crawl_saramin`/`crawl_jobkorea` 내부
로직은 변경 없이 그대로 재사용)로 리팩토링되어 같은 스크립트에 통합됐다.** `main.py`는 이제 과거
출력 포맷(`res/results_YYYY-MM-DD.json`의 `{"jobs": {...}}` 구조)이 필요한 경우에만 쓰는 레거시
엔트리포인트다. `raw_saramin`/`raw_jobkorea` MongoDB 컬렉션은 `scripts/run_collectors.py`가 적재하며,
`docs/testing.md`에 job collector 최소 테스트(`tests/unit/test_job_collectors.py`, 파싱 헬퍼 +
BaseCollector 계약)도 추가됐다.

**2026-08-26부로 `common_activities`에도 연결됐다** — `src/common/normalize.py`에 `_saramin`/
`_jobkorea` 매핑 함수를 추가해 `category="job"`으로 통합했다. saramin/jobkorea는 collector
단계에서 기간 판정을 하지 않으므로(`start_date`/`deadline` 원본 문자열만 raw에 저장), 정규화
함수 안에서 `judge_period()`를 직접 호출하되 다른 소스와 필드 집합을 맞추기 위해 `period_basis`는
제외한 4개 필드만 채운다(`collector-integration.md` §5, `mongodb-schema.md` "common_activities에
통합되는 소스" 참고).

## 실행 이력 (2026-08-26, 3주차 작업)

| 변경 | 내용 |
|---|---|
| `src/api/repositories/activity_repository.py` → `src/infra/repositories/activity_repository.py` | `scripts/run_collectors.py`도 이 클래스로 upsert해야 해서 `RawRepository`와 같은 위치로 이동(`layer-responsibilities.md` "repository를 src/infra/repositories/에 두는 경우" 참고) |
| `scripts/run_collectors.py`의 common_activities 적재 방식 변경 | 직접 `find_one_and_update()`로 upsert하던 것을 `ActivityRepository.upsert_many()` 호출로 교체 — 기존 방식은 `first_collected_at`/`last_seen_at`을 채우지 않아 `ActivityRead` 스키마와 어긋나는 버그였음(이번에 발견·수정) |
| `src/api/routers/raw.py`, `services/raw_service.py`, `schemas/raw.py` (신규) | `/raw/{source}` 읽기 전용 조회 API 추가(`mongodb-schema.md` "/raw/{source}" 절 참고) |
| MongoDB 호스팅 | 로컬 데모용 `docker-compose.yml` mongo 컨테이너 외에, 팀 공유 기본값으로 MongoDB Atlas 무료 클러스터(M0) 연결 확정(`secrets-and-config.md` "팀 공유 MongoDB" 절) |

**검증**: 실제 Atlas 클러스터에 연결해 `scripts/run_collectors.py`를 전체 실행 — 11개 소스 모두
성공, `common_activities` 371건(contest 59/government-policy 192/activity 100/job 20) 적재 확인.
`/raw/{source}` API의 `RawSource` Enum 검증 과정에서, 의존성 함수(`get_raw_repository`)가
`source: str`로 받으면 FastAPI가 라우터 자체의 Enum 검증(422)보다 먼저 그 함수를 호출해버려
잘못된 source로도 `raw_<오타>` 컬렉션이 실제 생성되는 문제를 실제 클러스터에서 재현·확인하고
의존성 함수도 Enum 타입으로 맞춰 수정했다.

**서브에이전트 리뷰 2회를 거쳐 발견·수정한 항목**:
- `raw_repository.py` docstring이 `ActivityRepository`의 옛 경로(`src/api/repositories/`)를
  참조하던 것을 새 위치로 수정.
- `_saramin`/`_jobkorea`가 다른 9개 정규화 함수와 달리 `period_basis`까지 `common_activities`에
  섞어 넣던 것을 `_judge_job_period()` 헬퍼로 통일(제외) — 소스 전체가 같은 필드 집합을 유지하도록.
- `/raw/{source}` 422 테스트가 상태코드만 확인하고 "컬렉션 미생성"까지는 검증하지 않던 것을 보강.
- `scripts/run_collectors.py`의 저장 로직을 `store_collector_result()`로 분리해 네트워크 호출 없이
  mongomock으로 테스트 가능하게 하고, `tests/unit/test_run_collectors.py` 신규 추가.
- `test_normalize.py`에 saramin의 upcoming 케이스, period_basis 제외 검증 테스트 추가.
- `mongodb-schema.md`/`collector-integration.md`의 "5개 기간 필드" 서술이 위 period_basis 제외
  결정과 모순되던 것을 "4개 필드"로 수정(이 문서 포함).

`pytest -q` 52개 테스트 전부 통과.

**추가 작업**: `common_activities` 스키마도 raw DTO와 동일한 패턴으로 타입화했다 —
`src/core/types/persistence/common_activity.py`의 `CommonActivity` dataclass를 유일 진실로 삼고,
`src/api/schemas/activity.py`의 pydantic 모델은 그것을 참조해 검증만 담당하도록 역할을
분리했다(`mongodb-schema.md` "common_activities도 CommonActivity 타입이 유일 진실이다" 참고).
`ActivityRepository`에 `find_many_typed()`/`find_by_id_typed()`를 추가했고,
`tests/unit/test_common_activity_dto.py`가 두 정의(dataclass ↔ pydantic)의 필드명 집합이
어긋나지 않는지 자동 검증한다. `pytest -q` 56개 테스트 전부 통과.

## 실행 이력 (2026-08-26, 아키텍처 재설계 라운드)

서브에이전트 2회 적대적 아키텍처 리뷰(문제 20건 발견)를 근거로 Ouroboros interview로 7개 판단
지점을 좁혀 다음을 실행했다:

| 변경 | 내용 |
|---|---|
| `src/common/source_registry.py` (신규) | `RAW_ID_FIELDS`/`SOURCE_NORMALIZERS`/`RAW_DTO_MAP` 세 곳에 흩어져 있던 소스 등록을 `SOURCE_REGISTRY: dict[str, SourceSpec]` 하나로 통합. 기존 이름은 하위호환 별칭으로 유지 |
| `src/shared/generated/raw_source_enum.py` (신규, 코드젠) | `RawSource` Enum을 `scripts/gen_source_enum.py`로 `SOURCE_REGISTRY`에서 생성 — 동적 파생(DRY)과 IDE 가시성을 동시에 만족. `tests/unit/test_generated_source_enum.py`가 드리프트 검증 |
| `src/api/repositories/` 제거 | 판단 기준("API 밖에서도 쓰이면 common")을 예외 없이 적용하면 이 폴더가 항상 비므로 폐지(`layer-responsibilities.md`) |
| `mypy.ini` (신규) | 느슨한 설정으로 도입. 기존 코드 23건 정리(대부분 bs4 반환 타입 좁히기), `# type: ignore`는 동적 dict→dataclass 변환 한 곳에만 사용 |
| `.github/workflows/ci.yml` (신규) | push/PR마다 `pytest -q` + `mypy src/` 자동 실행 |
| 11개 collector 전체 | `_fetch_*_raw()`(네트워크)와 `_parse_*()`(순수 파싱) 분리 + `tests/fixtures/`의 실제 응답 원문으로 회귀 테스트 추가(`docs/testing.md` "collector 파싱 회귀 테스트" 참고) |

`common_activities`의 `summary` 필드 등 의도적으로 유지하기로 한 항목(§"다음 단계" 참고)은 이번
라운드에서 손대지 않았다.

`pytest -q` 95개 테스트 전부 통과(11개 collector의 fixture 기반 파싱 회귀 테스트 38건 신규 포함),
`mypy src/` 67개 소스 파일 전부 통과(에러 0건).

**재검증 라운드(적대적 리뷰 서브에이전트, 위 실행 이력 직후)**: MEDIUM 2건 발견 후 즉시 수정 —
(1) `source_registry.py`의 DTO 등록 누락이 설명 없는 `KeyError`로 터지던 것을 `ValueError`로
바꿔 어떤 소스가 빠졌는지 알려주게 함, (2) `native_id_field` 미등록이 조용히 해시 dedup으로
폴백하던 것을 `NATIVE_ID_FALLBACK_ALLOWLIST`로 명시하지 않으면 테스트가 실패하게 강제함
(`tests/unit/test_raw_dto_registry.py`). HIGH 등급 이슈는 없었음 — 전체 리포트는 이번 라운드
커밋 기록 참고.

## 완료된 항목 (원래 "다음 단계"였던 것 — 갱신 이력)

- ~~raw 데이터 구조를 타입으로 명시~~ — `src/core/types/persistence/raw/<source>.py`에 소스별 dataclass 추가,
  `RawRepository.find_many_typed()`로 읽기(`mongodb-schema.md` "소스별 raw DTO" 참고).

- ~~job/ collector를 BaseCollector 패턴으로 통합~~ — 2026-08-24 완료(`SaraminCollector`/
  `JobkoreaCollector`, 위 §"main.py는 사실상 레거시" 참고).
- ~~공모전 제외 대외활동 수집 모듈~~ — 2026-08-24 완료(Ouroboros interview로 사이트/범위 확정 후
  `linkareer_activity`/`campuspick_activity`/`allforyoung` 3개 collector 구현,
  `collector-integration.md` §4 참고).
- ~~raw 저장 코드의 리포지토리 설계~~ — 2026-08-24 완료(`RawRepository` 클래스, 위 "신규 생성 항목
  요약" 참고).
- ~~채용 정보를 `common_activities`로 통합~~ — 2026-08-26 완료(위 "실행 이력" 참고).
- ~~실제 MongoDB 배포 환경 결정~~ — 2026-08-26 완료, MongoDB Atlas 무료 클러스터(M0)로 확정(위
  "실행 이력" 참고).
- ~~raw 컬렉션 조회 API~~ — 2026-08-26 완료(`/raw/{source}`, 위 "실행 이력" 참고).
- ~~common_activities 스키마 타입화~~ — 2026-08-26 완료(`CommonActivity` dataclass, 위 "추가 작업"
  참고).

## 실행 이력 (2026-08-27, 운영 API 확장 라운드)

| 변경 | 내용 |
|---|---|
| 스케줄러를 배포 서버 OS cron으로 확정 | `cron/README.md`를 "임시"에서 "확정"으로 갱신 — GitHub Actions는 채택하지 않음(아래 "다음 단계" 1번 해소). 중복 방지는 기존 upsert 구조가 이미 보장하고 있어 추가 구현은 필요 없었다(같은 문서 "중복 저장 방지" 절 참고) |
| `src/common/crawl_runner.py` (신규) | `scripts/run_collectors.py`의 `_build_collectors()`/저장 로직을 재사용 가능한 함수(`build_collectors()`, `run_source()`, `run_all()`, `store_collector_result()`)로 이전 — cron과 신규 수동 트리거 API가 같은 코드를 공유하게 함. `scripts/run_collectors.py`는 이 모듈을 호출하는 얇은 CLI 래퍼로 축소됨(동작 변경 없음) |
| `src/core/types/persistence/common_activity.py`의 `also_available_on` (신규 필드) | 서로 다른 플랫폼의 동일 활동을 향후 하나의 통합 문서로 병합할 수 있도록 "이 활동을 볼 수 있는 다른 출처 목록"을 담는 `CrossSourceRef` 리스트 필드 추가. **매칭(중복 판정) 알고리즘은 이번 라운드 범위 밖** — 스키마/API 계약만 준비, 기본값은 빈 리스트(`mongodb-schema.md` "also_available_on" 절 참고) |
| `/raw/{source}/{native_id}` DELETE (신규) | 잘못 수집된 raw 원본 항목을 수동으로 삭제하는 API. 생성/수정 API는 추가하지 않음(raw는 collector 전용 쓰기 경로 원칙 유지) |
| `/crawl-jobs` POST/GET (신규) | 특정 소스 하나 또는 전체 소스를 수동으로 즉시 트리거하는 API. 작업 id를 즉시 반환하고 실제 크롤링은 `BackgroundTasks`로 비동기 실행, 진행 상태(pending/running/completed/failed)와 결과는 MongoDB `crawl_jobs` 컬렉션에 남아 서버 재시작에도 유지됨. 이번 라운드에서는 인증을 붙이지 않음(요구사항 명시) |
| `openapi.json`(저장소 루트, 신규) + `tests/unit/test_openapi_spec.py` | OpenAPI 스펙을 커밋해두고, 코드가 실제로 생성하는 스펙과 어긋나면 테스트가 실패하게 함 |
| `scripts/gen_openapi_spec.py`, `scripts/gen_api_docs.py` (신규) | 전자는 `app.openapi()` → `openapi.json` 재생성, 후자는 `openapi.json` → `docs/api-reference.md`(사람이 읽는 API 문서) 재생성 |

`/activities` CRUD(조회/생성/수정/삭제)는 이미 이전 라운드에 전부 갖춰져 있었다(`routers/
activities.py`) — 이번 라운드에서는 그대로 유지하고 `also_available_on` 필드만 추가했다.

`pytest -q` 117개 테스트 전부 통과, `mypy src/` 72개 소스 파일 전부 통과(에러 0건). 이번 라운드에서
실제 사이트로 네트워크 요청을 보내는 크롤링 스크립트는 실행하지 않았다(요구사항) — 모든 신규
테스트는 mongomock과 monkeypatch로 collector 실행을 대체했다.

## 다음 단계 (이번 Seed 범위 밖 — 별도 결정/작업 필요)

1. ~~스케줄러를 cron으로 확정할지 GitHub Actions로 갈지~~ — 2026-08-27 완료, 배포 서버 OS cron으로
   확정(위 "실행 이력" 참고, `cron/README.md`).
2. **대외활동 모듈 2차 확장** — 이번엔 링커리어(대외활동/교육/동아리)·캠퍼스픽·요즘것들 3개 사이트만
   구현했다. 사전 조사에 있었던 씽유(공모전 사이트라 이번 범위에서 명시적으로 제외 — "공모전 제외"
   원칙과 충돌), 드림스폰·더드림(장학금 — 별도 도메인이라 이번엔 제외, 사용자 확정)은 필요시 별도
   라운드로 착수.
3. **Infisical 실제 프로젝트 셋업** — 이 문서 세트는 "Infisical이 있다는 가정 하의 실행법"까지만
   다룬다(`docs/secrets-and-config.md`). 계정 생성/키 등록 자체는 팀이 별도 진행.
4. **교차 출처 매칭(중복 판정) 알고리즘** — `also_available_on` 필드는 스키마만 준비됐고, 서로 다른
   플랫폼의 동일 활동을 실제로 매칭해 이 필드를 채우는 로직(제목 유사도, 기관명, 기간 등을 이용한
   판정 규칙과 그 실행 지점 — cron 적재 시점인지 별도 배치인지)은 다음 라운드 작업이다.
5. **`/crawl-jobs` 인증/권한** — 이번 라운드에서는 명시적으로 인증을 붙이지 않았다(데모/내부용).
   실제 운영 전환 시 별도 라운드로 인증을 추가한다.
6. **데이터 관리(운영) API 추가 확장**: 페이지네이션 커서 방식, 검색(텍스트 인덱스) 등은 실제
   사용처가 생기면 확장한다.

## 실행 이력 (2026-08-28, GitHub Actions CI 실패 수정)

PR에서 CI가 계속 실패해 로컬에서 `.env` 없는 완전히 새 가상환경(`python -m venv` + `pip install -r
requirements.txt`)으로 CI를 그대로 재현해 원인 3가지를 찾아 수정했다 — 로컬 개발 환경이 이미
설치돼 있던 패키지/`.env`로 문제를 가려서 이 세 가지 모두 이전까지 안 보였다.

| 원인 | 증상 | 수정 |
|---|---|---|
| `lxml`이 `requirements.txt`에 없음 | `jobkorea.py`가 `BeautifulSoup(html, "lxml")`을 쓰는데 새 가상환경엔 lxml이 없어 `bs4.exceptions.FeatureNotFound` | `requirements.txt`에 `lxml>=5.0` 추가 |
| `fastapi`/`pydantic`/`pydantic-settings`가 `>=`로만 고정돼 있음 | pydantic 패치 버전이 올라가면 `openapi.json`의 내부 스키마 표현(`ValidationError`의 `ctx`/`input` 필드 등)이 미세하게 달라져 `test_openapi_spec.py` drift 검사가 실패 | 세 패키지를 정확한 버전(`==`)으로 고정, `openapi.json`/`docs/api-reference.md` 재생성 |
| 크롤링 job 테스트 2건이 `bokjiro`를 테스트 소스로 사용 | `bokjiro`/`youthcenter`는 API 키가 있어야 `build_collectors()`에 등록되므로, 키가 없는 환경(CI에 시크릿 미설정)에서는 "미등록 소스"로 422가 나 테스트가 깨짐 | API 키가 필요 없는 `campuspick`으로 테스트 소스 교체(`tests/api/test_crawl_jobs.py`, `tests/unit/test_crawl_job_service.py`) |

**검증**: `.env` 파일을 임시로 치운 완전히 새 가상환경에서 `pytest -q`(124개 전부 통과)와
`mypy src/`(72개 파일 에러 0건)로 CI와 동일한 조건을 재현해 확인했다.

## 실행 이력 (2026-08-28, 실배포 결정 — Render 무료 + GitHub Actions)

Ouroboros interview로 "0원 유지 + 설치/배포 최대한 간단" 제약을 확정한 뒤, 실제 크롤링(11개 소스
전체)을 로컬에서 재현해 메모리 사용량을 실측했다(피크 약 124MB — 기존 `run_all()`이 이미 소스를
순차 처리하며 소스 하나 저장 후 다음으로 넘어가는 구조라 전체를 메모리에 쌓지 않기 때문에 코드
수정 없이도 512MB~1GB급 최소 인스턴스에서 충분함을 확인).

| 결정 | 내용 |
|---|---|
| API 서버 배포처 | Render 무료 Web Service(`render.yaml` 신규, Docker 이미지 그대로 사용) |
| 매일 1회 크롤링 트리거 | GitHub Actions 스케줄(`.github/workflows/daily-crawl.yml` 신규)이 배포된 서버의 `POST /crawl-jobs`를 호출 — **2026-08-27에 확정했던 "배포 서버의 OS cron"을 뒤집음**(Render 같은 관리형 서비스엔 OS cron을 등록할 SSH 접근 자체가 없고, Render의 자체 Cron Job은 유료 기능이라 0원 제약과 충돌) |
| MongoDB | 기존 Atlas 무료 클러스터(M0) 그대로 — 컴퓨트 배포처와 무관 |
| `/crawl-jobs` 인증 | 이번에도 붙이지 않음(사용자 결정, "일단 배포" 우선) — `docs/deployment-render.md` "다음 단계" 참고 |

상세 배포 절차/팀원 접속 정보는 `docs/deployment-render.md` 신규 문서에, 폐지된 OS cron 결정의
이력은 `cron/README.md`에 남겼다(코드는 그대로 두어 나중에 실제 VM으로 옮기면 재사용 가능).

**이 결정은 같은 날(2026-08-28) 저녁 다시 뒤집혔다 — 아래 절 참고.**

## 실행 이력 (2026-08-28, 실배포 재결정 — GCP e2-micro + OS cron, Render 결정을 뒤집음)

바로 위 절의 "Render 무료 + GitHub Actions" 결정을 사용자가 직접 재검토했다: "GitHub Actions로
트리거한 건 내 판단 미스였다(메모리가 부족할 줄 알고)" — 즉 관리형 서비스(Render)를 고른 이유가
실제로는 메모리 제약이 아니라 "0원 유지"만 보고 서두른 선택이었고, 그 결과 원래(2026-08-27)
계획이던 실제 OS cron을 쓰지 못하고 GitHub Actions로 우회해야 했던 것이 잘못이었다는 판단이다.
여기에 "GCP를 실제로 써보는 연습도 겸하고 싶다"는 요구가 추가되면서, Ouroboros interview로 아래를
재확정했다:

| 결정 | 내용 |
|---|---|
| API 서버 배포처 | GCP Compute Engine e2-micro (Always Free 티어) VM — 관리형 서비스가 아닌 실제 SSH 접근 가능한 서버 |
| 매일 1회 크롤링 트리거 | **원래(2026-08-27) 계획대로 서버 자신의 OS cron 복원** — VM이 항상 떠 있으므로 GitHub Actions 같은 외부 우회가 불필요해짐(`cron/README.md`) |
| MongoDB | 기존 Atlas 무료 클러스터(M0) 그대로 — 컴퓨트 배포처와 무관, 이번에도 안 바뀜 |
| `/crawl-jobs` 인증 | 이번에도 붙이지 않음(사용자 결정, "일단 배포" 우선) — `docs/deployment-gcp.md` "다음 단계" 참고 |
| 배포 실행 주체 | `gcloud auth login`(사람이 브라우저로 직접 로그인)만 사람이 하고, 이후 VM 생성·방화벽·배포·crontab 등록은 전부 에이전트가 `scripts/gcp_deploy.sh`로 대신 실행 — Render 때(콘솔 클릭만 가능)와 다른 점 |

Render+GitHub Actions 조합의 산출물(`render.yaml`, `docs/deployment-render.md`,
`.github/workflows/daily-crawl.yml`)은 완전히 삭제했다(사용자 결정 — 이번엔 이력 보존 없이
삭제). 상세 배포 절차/팀원 접속 정보는 `docs/deployment-gcp.md` 신규 문서에, OS cron 등록
방법은 `cron/README.md`(v4.0.0으로 갱신, 다시 "확정" 상태로 되돌림)에 있다.

## 실행 이력 (2026-08-29, GCP 실제 배포 완료)

사용자가 `gcloud auth login` + GCP 프로젝트(`taco-infocrawling`) 결제 계정 연결을 직접 완료한 뒤,
`scripts/gcp_deploy.sh taco-infocrawling` 실행으로 실제 배포가 끝났다. VM `taco-crawling-vm`
(zone `us-central1-a`), 외부 IP `34.59.75.165`, `/health`·`/activities` 응답으로 MongoDB 연동까지
확인 완료. 진행 중 발견한 이슈:

- **결제 계정 미연결로 1차 시도 중단** — `gcloud services enable compute.googleapis.com`이
  `FAILED_PRECONDITION`으로 실패. 결제 계정 연결은 계정/결제 관련 작업이라 에이전트가 대신 할 수
  없어 사용자가 콘솔에서 직접 연결한 뒤 재시도했다.
- **`scripts/gcp_deploy.sh` 버그 2건 수정**(Windows `gcloud`의 `pscp` 백엔드가 OpenSSH 전용 scp
  플래그·`~` 원격경로 확장을 지원하지 않아 파일 전송이 조용히 실패한 문제, `set -e` 상태에서
  `crontab -l | grep -v ...`가 기존 크론이 없을 때 실패해 크론 등록 자체가 빈 값으로 덮어써지던
  문제) — 상세는 `docs/deployment-gcp.md` "실제 배포 결과" 절.
- **VM 타임존이 UTC로 확인됨**(Asia/Seoul 아님) — `cron/README.md`에 "`0 3 * * *` = UTC 03:00 =
  KST 12:00" 명시로 수정.

## 실행 이력 (2026-09-04, 팀원 PR 검토·검증)

`John Han`이 올린 3개 커밋(`c3363f7` 사람인/잡코리아 오늘 시작 공고 누락 수정, `051bd51` 일일
크롤링 KST 12/18시 2회 실행 전환, `80d2984` 머지)을 검토했다.

- `pytest -q` 129개 전부 통과(신규 job collector 파싱 테스트 포함), `mypy src/` 클린 —
  자체 검증(회귀 테스트)은 이상 없음.
- 실제 사이트(사람인/잡코리아)에 대해 `crawl_saramin`/`crawl_jobkorea`를 직접 라이브로 실행해
  검증: 사람인 6건, 잡코리아 7건이 "오늘 시작" 공고로 정상 수집됨을 확인 — 잡코리아는 새 일간
  상세 API(`_fetch_day_raw`/`_parse_day`)가 월간 달력의 "+N건" 절삭 문제를 실제로 해결했고,
  사람인은 당일 OPEN/CLOSE 동시 발생 공고에서 CLOSE 우선 제외 로직이 실제 응답에서도 정상
  동작함을 확인했다. **결론: 정상 동작, 별도 수정 불필요.**

같은 라운드에서 함께 진행한 "이중 서버 저장" 점검·수정은 [`collector-integration.md`](./collector-integration.md),
DB 데이터 품질 점검은 [`mongodb-schema.md`](./mongodb-schema.md), SDK 파이프라인 점검/npm
스코프 변경은 [`sdk.md`](./sdk.md) 로그를 본다.

## 실행 이력 (2026-09-18, `src/common/` 분해 — GraphNode 팀 컨벤션(`core/ports/`)으로 재배치)

sibling 프로젝트 GraphNode(Node/TS, 다른 스택이지만 같은 팀)가 이미 쓰고 있는
`core/services|ports|types/persistence` + `infra/repositories` + `shared` 레이어링을 이
저장소(Python/FastAPI)에도 이식했다 — 팀이 여러 저장소를 넘나들 때 같은 멘탈 모델을 재사용하기
위함(사용자 승인 범위). `src/common/`에 뭉쳐 있던 4개 하위 폴더를 전부 `git mv`로 이동했다(모두
`docs/directory-structure.md`가 이미 이 새 경로를 반영한 상태).

| 이전 위치 | 새 위치 |
|---|---|
| `src/common/dto/common_activity.py` | `src/core/types/persistence/common_activity.py` |
| `src/common/dto/source_config.py` | `src/core/types/persistence/source_config.py` |
| `src/common/dto/raw/*.py`(11개 소스 + `__init__.py`) | `src/core/types/persistence/raw/*.py` |
| `src/common/refinement/*.py`(10개 파일 + `__init__.py`) | `src/core/services/*.py` |
| `src/common/repositories/*.py`(6개 리포지토리 + `__init__.py`) | `src/infra/repositories/*.py` |
| `src/common/generated/raw_source_enum.py` | `src/shared/generated/raw_source_enum.py` |
| (신규) | `src/core/ports/*.py` — `ActivityRepositoryPort`/`RawRepositoryPort`/`CrawlJobRepositoryPort`/`SourceConfigRepositoryPort`/`DashboardRepositoryPort`/`MetricsRepositoryPort`(`typing.Protocol`) |

`src/common/normalize.py`/`source_registry.py`/`crawl_runner.py`/`__init__.py`는 **옮기지
않고 그대로 `src/common/`에 남겼다** — 사용자가 승인한 목표 구조(`docs/directory-structure.md`)가
`dto`/`repositories`/`refinement`/`generated` 4개만 명시적으로 재배치 대상으로 지정했고, 이 세
파일은 domain type/service/port/repository/코드젠 산출물 어느 범주에도 깔끔히 들어맞지 않는
"collector·api·scripts가 공유하는 그 외 유틸"이라 재배치 범위 밖으로 판단했다(추가 이동이
필요하다고 판단되면 별도 라운드에서 논의).

`src/api/services/*.py` 6개 파일의 repository 타입 힌트를 구체 클래스에서 대응 Port로 변경(런타임
동작 변경 없음, `src/api/deps.py`는 그대로 구체 클래스를 생성). 설계 근거는 신규
[`architecture.md`](./architecture.md)에, 레이어 책임표 갱신은 [`layer-responsibilities.md`](./layer-responsibilities.md)에 남겼다.

**`src/common/dto/`가 전부 persistence 타입인지 검증**: `common_activity.py`(공식 docstring:
"`common_activities` 컬렉션 문서 하나의 구조")와 `raw/*.py`(각 소스의 raw 컬렉션 문서 구조) 둘 다
명백한 MongoDB 문서 타입이라 `core/types/persistence/`로 이동했다. `source_config.py`도 같은
검증을 거쳤다 — docstring이 "`source_configs` 컬렉션 문서 하나의 구조"라고 명시하고 있어 이것도
persistence 타입으로 판단, `core/types/persistence/source_config.py`로 함께 옮겼다(비-persistence
값 객체/enum은 이 폴더에 없었다 — 판단 근거는 `dto/__init__.py`가 비어 있고 세 파일 모두 위
검증을 통과했다는 점).

**검증**: 이동 전 baseline `pytest -q` 397개 전부 통과/`mypy src/` 96개 파일 클린 확인 →
`git mv`로 전체 이동 → `src.common.{dto,repositories,refinement,generated}` 임포트를 코드/문서
전체(스크립트로 자동 치환 후 수동 grep 재확인)에서 갱신 → `scripts/gen_source_enum.py`의
`Path(...) / "src" / "common" / "generated" / ...`처럼 문자열 결합이라 정규식이 못 잡은 하드코딩
경로 1건 발견해 별도 수정 → `openapi.json`/`docs/api-reference.md`/`raw_source_enum.py`
재생성(코드젠 산출물이라 경로 변경 후 반드시 재생성해야 함) → 이동 후 `pytest -q` 397개 전부
통과(테스트 추가/삭제 없음, 실제 로직 변경이 없는 순수 이동이므로 baseline과 동일한 397건이
그대로 유지됨), `mypy src/` 107개 파일 클린(신규 `core/ports/` 6개 + 확장된 `core/types/persistence/raw/`
분리로 파일 수 증가) — `scripts/run_collectors.py`/`run_refinement.py`/`reindex_search.py`/
`gen_openapi_spec.py`/`gen_source_enum.py`/`verify_deployment.py`/`gen_api_docs.py` 전부
`python -c "import scripts.X"` 스모크 임포트로 정상 확인.

## 실행 이력 (2026-09-18, 잔여 `src/common/` 해체 — 3개 파일 최종 위치로 이동)

앞 절에서 `src/common/`에 남겨 뒀던 3개 파일의 최종 위치를 사용자가 확정해 `git mv`로 옮기고
`src/common/` 패키지(`__init__.py`만 남음)를 삭제했다.

| 이전 위치 | 새 위치 | 근거 |
|---|---|---|
| `src/common/crawl_runner.py` | `src/core/services/crawl_runner.py` | 수집 오케스트레이션 비즈니스 로직 — API `CrawlJobService` 백그라운드 작업과 `scripts/run_collectors.py`가 공유 |
| `src/common/normalize.py` | `src/core/services/normalize.py` | raw → 공통 스키마(`common_activities`) 정규화 규칙 |
| `src/common/source_registry.py` | `src/collectors/registry.py` | `SOURCE_REGISTRY`는 소스↔collector 등록 단일 지점이라 collector 옆에 둔다 |
| `src/common/__init__.py` | (삭제) | 남은 모듈 없음 |

`UnknownSourceError`/`SourceDisabledError`는 이름·정의 그대로 `crawl_runner.py`에 남겼다(서비스
예외 재구성은 별도 작업).

**import 경로 갱신**: `src/`·`scripts/`·`tests/`의 `src.common.*` import문 16곳(15개 파일) +
docstring/주석 경로 표기를 치환 스크립트로 일괄 갱신 후 grep으로 재확인. `scripts/gen_source_enum.py`는
import와 생성 헤더의 "Source of truth" 경로를 갱신했고, 재생성한 `src/shared/generated/raw_source_enum.py`는
헤더 경로 주석 한 줄만 달라졌다(Enum 멤버 동일). 문자열 결합 경로(`Path(...) / "src" / "common"`)는
이번에는 발견되지 않았다.

**순환 import 점검**: `src/collectors/registry.py` → `src.core.services.normalize` →
`src.collectors.period`, `src.infra.repositories.raw_repository` → `src.collectors.registry` 경로 모두
`src/collectors/__init__.py`·`src/core/services/__init__.py`가 아무것도 import하지 않으므로 순환 없음.
`import src.api.main`, `import src.collectors.registry`, `scripts/*.py` 전 모듈 로드 모두 성공.

**남은 표기**: `src/api/routers/dashboard.py` 모듈 docstring 한 줄이 옛 경로
(`src/common/source_registry.py`)를 가리킨다 — 라우터 파일은 동시 작업 중인 다른 작업 범위라
이번에 건드리지 않았다(후속 정리 대상).

**문서 갱신**: `directory-structure.md`(트리 — `collectors/registry.py`, `core/services/{crawl_runner,normalize}.py`
추가, `common/` 항목과 폴더 역할표의 "잔여 common/" 행 제거), `architecture.md`(`core/services/` 번역표에
두 모듈과 infra 직접 import 예외 명시), `collector-integration.md`, `layer-responsibilities.md`,
`mongodb-schema.md`, `error-handling-and-logging.md`, `data-refinement.md`, `dashboard.md`,
`coding-standards.md`, 루트 `README.md` 구조 트리.

**검증**: `pytest -q` 404개 전부 통과(baseline과 동일), `mypy src/` 108개 파일 클린,
`python scripts/check_router_schema_separation.py` 위반 없음.
