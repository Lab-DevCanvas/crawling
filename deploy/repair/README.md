# 자동 수정 고리의 이미지와 준비 스크립트

> 버전: 1.2 · 최종 갱신: 2026-12-17

이 폴더는 고리의 회차가 실행되는 이미지(`Dockerfile`)와, 배포가 수집 서버에서 실행하는 준비
스크립트(`prepare.sh`)를 담는다. 설계는 `docs/auto-repair-loop-plan.md` §7, 환경변수는
`docs/airflow-operations.md`, 토큰의 권한과 발급 방법은 `docs/secrets-and-config.md`에 있다.

## 사람이 하는 일

서버에서 직접 하는 준비는 없다. 비밀값 저장소의 운영 환경에 `CLAUDE_CODE_OAUTH_TOKEN`과 `GH_TOKEN`을
넣으면 다음 배포나 비밀값 전달이 `/opt/taco/repair.env`에 쓴다. 그 뒤 Airflow 화면에서
`auto_repair`를 켠다.

## 준비 스크립트가 하는 일

`scripts/gcp_deploy.sh`가 배포마다 실행한다.

1. 의존성 파일이나 Dockerfile이 바뀌었으면 `taco-repair-loop` 이미지를 다시 만든다. 바뀌지 않았으면
   만들지 않는다.
2. 작업 복사본 `/opt/taco/repair-workspace`가 없으면 복제한다. 소유자는 1000:1000이다.
3. 작업 복사본에 `.env`가 있으면 지운다. 모형이 쓴 코드가 읽을 수 있는 폴더이기 때문이다.

## 컨테이너 실행

`scripts/orchestration/auto_repair.py`의 `in_container`가 명령을 만든다.

- **작업 복사본의 소유자로 실행한다.** 다른 사용자로 실행하면 git이 그 폴더를 거절하고("dubious
  ownership"), 시험까지 함께 실패해 원인을 알아보기 어렵다.
- **git 설정은 환경변수로 준다.** 인증은 `gh`가 `GH_TOKEN`을 읽어 처리한다.
- **메모리 상한을 둔다.** 같은 기계에서 사용자 API가 실행되므로, 메모리가 모자라면 고리가 먼저
  종료되게 한다.

## 왜 이 이미지로 실행하는가

고리의 시험 결과는 배포될 환경의 결과여야 한다. 그래서 저장소 이미지를 기반으로 해석기와 의존성을
배포되는 것과 같게 두고, 커밋과 병합에 필요한 `git`·`gh`와 모형 명령줄, 시험 도구만 더한다.
