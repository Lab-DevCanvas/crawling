# cron/ — 배포 서버(GCP VM) OS cron 스케줄링

> **이 문서의 역할/범위**: `scripts/run_collectors.py`를 매일 2회 정기 실행하는 방법인 "배포 서버의
> OS cron"을 다룬다. 실제 배포처(GCP Compute Engine e2-micro VM)와 배포 절차 전체는
> `docs/deployment-gcp.md`를 본다 — 이 문서는 "그 서버 안에서 크론을 어떻게 등록하는지"만 다룬다.
>
> **최종 갱신**: 2026-09-03

스케줄러를 배포 서버 자신의 OS cron으로 쓰는 이유는 `docs/deployment-gcp.md` "왜 이 조합인가"를
본다. 이 방식에 이르기까지의 검토 과정(관리형 서비스를 먼저 시도했다가 되돌린 이력)은
[`../logs/deployment-gcp.md`](../logs/deployment-gcp.md)에 있다.

## 설치 방법

`cron/crontab.example`을 그대로 서버(VM)의 crontab에 등록한다:

```bash
crontab -e
# crontab.example의 아래 줄을 붙여넣는다 (컨테이너 이름은 docs/deployment-gcp.md 기준 taco-api)
# sudo가 붙는 이유: VM에 apt로 설치한 docker.io는 배포 계정이 docker 그룹에 없어 sudo 없이는
# `docker exec`가 permission denied로 실패한다(scripts/gcp_deploy.sh가 실제로 등록하는 줄 그대로).
0 3,9 * * * sudo docker exec taco-api python scripts/run_collectors.py >> /home/<user>/cron-run_collectors.log 2>&1
```

- **실제 배포된 VM(`taco-crawling-vm`, Debian 12 기본 이미지)의 타임존은 UTC다**(별도로
  Asia/Seoul로 바꾸지 않았다 — `timedatectl` 확인 완료, 2026-08-29). 따라서 `0 3,9 * * *`는
  **UTC 03:00/09:00 = KST(UTC+9) 12:00/18:00에 실행된다.** 정오 이후 추가되는 오늘 시작 공고도
  저녁 실행에서 보완 수집한다. VM 타임존을 한국 시간에 맞추고 싶으면
  `sudo timedatectl set-timezone Asia/Seoul` 실행 후 crontab 표현식도 KST 기준으로 다시 바꿔야 한다.
- 이미 떠 있는 API 컨테이너(`taco-api`) 안에서 `run_collectors.py`를 실행한다. 컨테이너를 새로 띄우지
  않고 `docker exec`를 쓰는 이유는 이미지를 두 번 갖고 있을 필요 없이 API 서버와 동일한 환경(의존성,
  `.env`)을 그대로 재사용하기 위해서다.
- 로그는 컨테이너 안이 아니라 VM의 홈 디렉터리에 남긴다 — 컨테이너가 재시작돼도 로그가 사라지지
  않게 하기 위해서다.

## 중복 저장 방지 — 스케줄러 방식과 무관하게 이미 갖춰져 있다

cron이든 다른 방식이든, 같은 날 같은 소스를 "오늘자 데이터만" 다시 조회해도 **내용이 그대로면 새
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
