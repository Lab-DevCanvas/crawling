# cron/ — 임시 스케줄링 (데모 단계)

> 이 문서의 역할/범위: `scripts/run_collectors.py`를 정기 실행하는 방법 중 "리눅스 cron"을 쓸 경우의
> 설정 예시만 다룬다. GitHub Actions로 갈지 실제 cron으로 갈지는 아직 팀 결정이 나지 않았다
> (`docs/migration.md` "다음 단계" 참고) — 이 폴더는 그 결정이 나기 전까지 "일단 빠르게 데모를 굴려보기
> 위한" 임시 수단이다. 최종 스케줄러가 정해지면 이 폴더는 정리되거나 GitHub Actions workflow로 대체될
> 수 있다.

## 사용법

1. `crontab.example`을 참고해 실제 `crontab -e`에 등록한다(경로는 각자 서버 환경에 맞게 수정).
2. Infisical을 쓰는 서버라면 `infisical run --env=prod -- python scripts/run_collectors.py`처럼
   cron 커맨드 자체를 Infisical로 감싼다(`docs/secrets-and-config.md` 참고). Infisical이 아직 없는
   환경(로컬 등)은 `Project/crawling/.env`를 그대로 읽으므로 별도 조치가 필요 없다.
3. 로그는 cron이 기본적으로 버리므로, 예시처럼 `>> logfile 2>&1`로 리다이렉트해 남긴다.

## 주의

- 여러 서버/인스턴스에서 동시에 cron이 돌면 같은 항목을 중복 upsert할 수 있다 — MongoDB
  `(source, source_native_id)` 유니크 인덱스가 있어 데이터 중복은 막히지만(마지막에 실행된 쪽이 이김),
  단일 서버에서만 cron을 등록하는 것을 권장한다.
