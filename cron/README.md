# cron/ — 배포 서버 스케줄링 (확정)

> **이 문서의 역할/범위**: `scripts/run_collectors.py`(전체 소스를 "오늘자 데이터만" 조회하는 기존
> `fetch_today()` 경로로 실행)를 매일 1회 정기 실행하는 방법을 다룬다. **배포 서버의 OS cron으로
> 최종 확정됐다**(GitHub Actions 등 다른 스케줄러는 채택하지 않음 — `docs/migration.md` "다음 단계"
> 이력 참고). 수동으로 특정 소스 하나 또는 전체를 즉시 실행하고 싶을 때는 이 cron과 별개로
> `/crawl-jobs` API(`docs/collector-integration.md` "수동 크롤링 트리거" 절)를 쓴다.
>
> **작성일**: 2026-08-24 · **최종 갱신**: 2026-08-27 · **버전**: 2.0.0

## 결정 사항

- **스케줄러: 배포 서버의 OS cron.** 매일 1회, `scripts/run_collectors.py`를 실행해 전체 소스를
  "오늘자 데이터만"(`collector.run(mode="today")`) 수집한다.
- 이 결정은 `docs/migration.md` "다음 단계"에 있던 미결 항목(1번)을 해소한 것이다 — 앞으로 스케줄러
  방식을 바꾸려면 코드보다 이 문서를 먼저 고친다(`docs/README.md` "문서 작성 원칙" 참고).

## 사용법

1. `crontab.example`을 참고해 실제 `crontab -e`에 등록한다(경로는 각자 배포 서버 환경에 맞게 수정).
2. Infisical을 쓰는 서버라면 `infisical run --env=prod -- python scripts/run_collectors.py`처럼
   cron 커맨드 자체를 Infisical로 감싼다(`docs/secrets-and-config.md` 참고). Infisical이 아직 없는
   환경(로컬 등)은 `Project/crawling/.env`를 그대로 읽으므로 별도 조치가 필요 없다.
3. 로그는 cron이 기본적으로 버리므로, 예시처럼 `>> logfile 2>&1`로 리다이렉트해 남긴다.

## 중복 저장 방지 — 이미 갖춰져 있다(추가 구현 불필요)

cron이 매일 같은 소스를 "오늘자 데이터만" 다시 조회해도, **내용이 그대로면 새 문서가 추가로
쌓이지 않는다.** 이는 이번에 새로 만든 기능이 아니라 기존 upsert 구조가 이미 보장하던 동작이다:

- `RawRepository.upsert_one()`(`src/common/repositories/raw_repository.py`)과
  `ActivityRepository.upsert_one()`(`src/common/repositories/activity_repository.py`)이 각각
  `source_native_id` / `(source, source_native_id)` 키로 `find_one_and_update(..., upsert=True)`를
  수행한다 — 같은 키의 문서가 이미 있으면 그 문서를 갱신할 뿐 새 문서를 만들지 않는다(`last_seen_at`만
  최신 시각으로 갱신됨).
- MongoDB의 유니크 인덱스(`ensure_indexes()`, `RawRepository._ensure_indexes()`)가 애플리케이션
  코드의 upsert 로직과 이중으로 중복을 막는다(`docs/mongodb-schema.md` "중복 방지 키" 절 참고).
- 이 동작은 `tests/unit/test_raw_repository.py::test_upsert_one_is_idempotent`,
  `tests/api/test_activities.py::test_upsert_is_idempotent_on_source_and_native_id`가 이미
  회귀 테스트로 검증한다 — 같은 키로 두 번 upsert해도 컬렉션에 문서가 하나만 남는지 확인한다.

## 주의

- 여러 서버/인스턴스에서 동시에 cron이 돌면 같은 항목을 중복 upsert할 수 있다 — MongoDB
  `(source, source_native_id)` 유니크 인덱스가 있어 데이터 중복은 막히지만(마지막에 실행된 쪽이 이김),
  단일 서버에서만 cron을 등록하는 것을 권장한다.
- cron과 별개로 `/crawl-jobs` API(수동 트리거)를 통해서도 같은 `scripts/run_collectors.py` 저장
  로직(`src/common/crawl_runner.py`)을 타므로, 수동 실행과 cron 실행이 겹쳐도 동일한 dedup 규칙이
  적용된다.
