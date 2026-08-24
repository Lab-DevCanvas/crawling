# 마이그레이션 — flat 구조 → `src/` 구조

> **이 문서의 역할/범위**: 기존 flat 구조(`common/`, `government-policy/`, `contest/`, `job/`,
> `main.py`)에서 지금의 `src/` 기반 구조로 옮긴 **실제 이력**과, 아직 남아있는 다음 단계를 기록한다.
> 목표 구조 자체는 [`directory-structure.md`](./directory-structure.md)를 본다.
>
> **작성일**: 2026-08-24 · **최종 갱신**: 2026-08-24 · **버전**: 1.3.0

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
| (신규, 2026-08-24) | `src/common/repositories/raw_repository.py` | 함수형이던 `raw_store.py`를 `RawRepository` 클래스로 격상, `raw_store.py` 삭제 |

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
  `routers/activities.py`, `services/activity_service.py`,
  `repositories/activity_repository.py`, `schemas/activity.py`).
- **`src/common/normalize.py`**: collector 결과 → MongoDB `common_activities` 정규화 매핑.
- **`src/common/repositories/raw_repository.py`**: `RawRepository` 클래스 — raw 컬렉션 upsert/조회
  (2026-08-24, 함수형이던 `raw_store.py`를 `ActivityRepository`와 동일한 클래스 패턴으로 격상,
  `mongodb-schema.md` "RawRepository" 절 참고).
- **`src/collectors/activity/`**: 대외활동(공모전 제외, 2026-08-24 신규) — `linkareer_activity`,
  `campuspick_activity`, `allforyoung` 3개 collector(`collector-integration.md` §4 참고).
- **`scripts/run_collectors.py`**: 전체 collector 실행 + MongoDB 적재 단일 진입점(cron 대상,
  2026-08-24 기준 총 11개 collector: 정부정책 2 + 공모전 4 + 대외활동 3 + job 2).
- **`tests/`**: mongomock 기반 API 테스트 + unit 테스트 43개.
- **`cron/`**: 임시 cron 설정 예시.
- **`Dockerfile`, `docker-compose.yml`, `.dockerignore`**: 로컬 데모 실행 환경.
- **`requirements.txt`**: `fastapi`, `uvicorn`, `pydantic-settings`, `pymongo`, `pytest`,
  `pytest-cov`, `mongomock` 추가.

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

**단, `common_activities`(정규화 통합 뷰)로는 아직 연결되지 않는다** — 채용 정보(company/deadline/
employment_type 등)를 공모전/정책과 같은 뷰에 합칠지, 합친다면 어떤 필드로 매핑할지는 아직 결정되지
않아 `src/common/normalize.py`에 `saramin`/`jobkorea` 매핑 함수가 없다(의도적 — 미결정 항목을
추측으로 채우지 않음). raw 컬렉션 적재까지는 완료.

## 완료된 항목 (원래 "다음 단계"였던 것 — 갱신 이력)

- ~~raw 데이터 구조를 타입으로 명시~~ — `src/common/dto/raw/<source>.py`에 소스별 dataclass 추가,
  `RawRepository.find_many_typed()`로 읽기(`mongodb-schema.md` "소스별 raw DTO" 참고).

- ~~job/ collector를 BaseCollector 패턴으로 통합~~ — 2026-08-24 완료(`SaraminCollector`/
  `JobkoreaCollector`, 위 §"main.py는 사실상 레거시" 참고).
- ~~공모전 제외 대외활동 수집 모듈~~ — 2026-08-24 완료(Ouroboros interview로 사이트/범위 확정 후
  `linkareer_activity`/`campuspick_activity`/`allforyoung` 3개 collector 구현,
  `collector-integration.md` §4 참고).
- ~~raw 저장 코드의 리포지토리 설계~~ — 2026-08-24 완료(`RawRepository` 클래스, 위 "신규 생성 항목
  요약" 참고).

## 다음 단계 (이번 Seed 범위 밖 — 별도 결정/작업 필요)

1. **채용 정보를 `common_activities`로 통합할지** — 통합한다면 dedup key(`source_job_id`는 이미
   있음), 기간 필드(`start_date`/`deadline` → `judge_period()` 매핑) 등 스키마 결정 필요.
2. **스케줄러를 cron으로 확정할지 GitHub Actions로 갈지** — 사용자가 아직 결정하지 않음(`cron/README.md`
   참고). 결정되면 `cron/` 폴더를 정리하거나 `.github/workflows/`로 대체.
3. **대외활동 모듈 2차 확장** — 이번엔 링커리어(대외활동/교육/동아리)·캠퍼스픽·요즘것들 3개 사이트만
   구현했다. 사전 조사에 있었던 씽유(공모전 사이트라 이번 범위에서 명시적으로 제외 — "공모전 제외"
   원칙과 충돌), 드림스폰·더드림(장학금 — 별도 도메인이라 이번엔 제외, 사용자 확정)은 필요시 별도
   라운드로 착수.
4. **Infisical 실제 프로젝트 셋업** — 이 문서 세트는 "Infisical이 있다는 가정 하의 실행법"까지만
   다룬다(`docs/secrets-and-config.md`). 계정 생성/키 등록 자체는 팀이 별도 진행.
5. **실제 MongoDB 배포 환경 결정** — 로컬 데모는 `docker-compose.yml`의 `mongo` 서비스로 충분하지만,
   팀 공유/운영 환경의 MongoDB 호스팅(Atlas 등)은 아직 정해지지 않았다.
6. **데이터 관리(운영) API**: 현재 `/activities`는 기초 CRUD만 있다. 인증/권한, 페이지네이션
   커서 방식, 검색(텍스트 인덱스) 등은 실제 사용처가 생기면 확장한다.
