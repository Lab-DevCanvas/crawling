# cron/ — 배포 서버(GCP VM) OS cron 스케줄링

> 버전: 1.0 · 최종 갱신: 2026-09-19
> 역할/범위: `scripts/run_collectors.py`를 정기 실행하는 방법인 "배포 서버의 OS cron"을 등록하는
> 절차와 그 스케줄의 근거를 다룬다. 배포처(GCP Compute Engine e2-micro VM)와 배포 절차 전체는
> [`../docs/deployment-gcp.md`](../docs/deployment-gcp.md), 실행되는 배치가 내부적으로 무엇을 어떤
> 순서로 하고 실패하면 어떻게 되는지는 [`../docs/collector-integration.md`](../docs/collector-integration.md)
> §3-1을 본다 — 이 문서는 "그 서버 안에서 크론을 어떻게 등록하는지"만 다룬다.

스케줄러를 배포 서버 자신의 OS cron으로 쓰는 이유는 `../docs/deployment-gcp.md` "왜 이 조합인가"를
본다. 검토했다가 택하지 않은 다른 방식은 [`../logs/deployment-gcp.md`](../logs/deployment-gcp.md)에
있다.

## 설치 방법

`cron/crontab.example`이 스케줄의 단일 출처다. 그 파일의 crontab 줄을 그대로 서버(VM)의 crontab에
등록한다:

```bash
crontab -e
# cron/crontab.example의 마지막 줄을 붙여넣고 <USER>를 실제 로그인 계정명으로 바꾼다.
```

- **VM(Debian 12 기본 이미지)의 타임존은 UTC다** — Asia/Seoul로 바꾸지 않았다. `crontab.example`의
  시각은 그래서 UTC 기준이며, 주석에 대응하는 KST 시각을 함께 적어 두었다. 오전 실행이 그날 오전에
  올라온 공고를, 오후 실행이 정오 이후 추가된 공고를 보완 수집한다. VM 타임존을 한국 시간으로
  바꾸려면 `sudo timedatectl set-timezone Asia/Seoul`을 실행한 뒤 crontab 표현식도 KST 기준으로
  다시 계산해야 한다.
- `sudo`가 붙는 이유: VM에 apt로 설치한 `docker.io`는 배포 계정이 `docker` 그룹에 없어 `sudo` 없이는
  `docker exec`가 permission denied로 실패한다(`scripts/gcp_deploy.sh`가 실제로 등록하는 줄 그대로다).
- 새 컨테이너를 띄우지 않고 이미 떠 있는 API 컨테이너(`taco-api`) 안에서 실행한다 — 이미지를 두 벌
  갖지 않고 API 서버와 동일한 환경(의존성, 환경변수)을 그대로 재사용하기 위해서다.
- 로그는 컨테이너 안이 아니라 VM의 홈 디렉터리에 남긴다 — 컨테이너가 재시작돼도 로그가 사라지지
  않게 하기 위해서다(`.gitignore`가 `cron/*.log`를 제외하므로 로컬 로그가 커밋되지 않는다).

## 같은 날 다시 돌려도 중복 저장되지 않는다

cron이 하루에 여러 번 같은 소스를 "오늘자 데이터만" 다시 조회해도, 내용이 그대로면 새 문서가 추가로
쌓이지 않는다. 이는 스케줄러가 무엇이든 무관하게 저장 계층이 보장하는 동작이다 — `common_activities`는
`(source, source_native_id)` upsert로, `raw_<source>`는 `source_native_id` + 원문 해시 비교로 같은
문서를 갱신할 뿐이며, MongoDB 유니크 인덱스가 애플리케이션 로직과 이중으로 막는다. 정확한 키와
버전 보존 동작은 [`../docs/mongodb-schema.md`](../docs/mongodb-schema.md) "중복 방지 키" 절이
소유한다.

`tests/unit/test_raw_repository.py::test_upsert_one_is_idempotent`와
`tests/api/test_activities.py::test_upsert_is_idempotent_on_source_and_native_id`가 이 동작을 회귀
테스트로 고정한다.
