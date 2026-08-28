# cron/ — 배포 서버 스케줄링 (2026-08-28부로 GitHub Actions로 대체됨)

> **이 문서의 역할/범위**: `scripts/run_collectors.py`를 매일 1회 정기 실행하는 방법 중 "배포 서버의
> OS cron"을 다뤘던 문서다. **2026-08-28, 무료 배포 결정과 함께 이 방식은 폐지되고
> `.github/workflows/daily-crawl.yml`(GitHub Actions 스케줄)로 대체됐다** — 이유는
> `docs/deployment-render.md` "왜 OS cron이 아니라 GitHub Actions인가" 참고. 이 폴더는 앞으로
> "직접 관리하는 서버에 배포하기로 다시 바뀌는 경우"를 위한 참고 자료로만 남겨둔다(코드는 그대로
> 동작하지만, 현재 배포 방식에서는 쓰이지 않는다).
>
> **작성일**: 2026-08-24 · **최종 갱신**: 2026-08-28(폐지 처리) · **버전**: 3.0.0

## 왜 바뀌었나

2026-08-27 시점의 결정("배포 서버의 OS cron")은 "서버가 어딘가에 항상 떠 있다"는 것을 전제로 했다.
하지만 실제 배포 방식을 정할 때(2026-08-28) 비용을 0원으로 유지해야 한다는 제약이 확정되면서,
API 서버를 Render 무료 Web Service(15분 미사용 시 잠들었다가 요청 시 깨어남)에 올리기로 했다 —
이 방식은 서버에 SSH로 접속해 crontab을 등록하는 것 자체가 불가능하다(관리형 서비스이기 때문).
그래서 "서버 자신의 OS cron" 대신 "이미 무료로 쓰고 있는 GitHub Actions가 매일 1회 우리 서버의
`/crawl-jobs` API를 깨워서 트리거"하는 방식으로 바꿨다 — 상세 배경/대안 비교는
`docs/deployment-render.md` 참고.

## 이 폴더를 다시 쓰게 되는 경우

나중에 실제 VM(예: Oracle Cloud, DigitalOcean 등 SSH로 접속 가능한 서버)으로 이전하면, 그 서버는
항상 떠 있으므로 이 폴더의 `crontab.example`을 그대로 다시 쓸 수 있다 — 그때는 `daily-crawl.yml`을
비활성화하고 이 문서의 폐지 표시를 지우면 된다.

## 중복 저장 방지 — 스케줄러 방식과 무관하게 이미 갖춰져 있다

cron이든 GitHub Actions든, 매일 같은 소스를 "오늘자 데이터만" 다시 조회해도 **내용이 그대로면 새
문서가 추가로 쌓이지 않는다.** 이는 스케줄러가 무엇이든 상관없이 기존 upsert 구조가 보장하는
동작이다:

- `RawRepository.upsert_one()`(`src/common/repositories/raw_repository.py`)과
  `ActivityRepository.upsert_one()`(`src/common/repositories/activity_repository.py`)이 각각
  `source_native_id` / `(source, source_native_id)` 키로 `find_one_and_update(..., upsert=True)`를
  수행한다 — 같은 키의 문서가 이미 있으면 그 문서를 갱신할 뿐 새 문서를 만들지 않는다(`last_seen_at`만
  최신 시각으로 갱신됨).
- MongoDB의 유니크 인덱스(`ensure_indexes()`, `RawRepository._ensure_indexes()`)가 애플리케이션
  코드의 upsert 로직과 이중으로 중복을 막는다(`docs/mongodb-schema.md` "중복 방지 키" 절 참고).
- `tests/unit/test_raw_repository.py::test_upsert_one_is_idempotent`,
  `tests/api/test_activities.py::test_upsert_is_idempotent_on_source_and_native_id`가 이미
  회귀 테스트로 검증한다.
