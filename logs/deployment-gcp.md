# `docs/deployment-gcp.md` 변경 이력

> 대응 문서: [`../docs/deployment-gcp.md`](../docs/deployment-gcp.md). 이 파일은 로그다 — 현재
> 배포 방식/접속 정보는 대응 문서를 본다.


## 2026-10-03 — 주택청약 수집기 2종을 배포하고 서버에서 실제 수집까지 확인했다

배포 스크립트를 직접 실행해 이미지를 다시 만들고 컨테이너를 갈았다. "배포 성공"이라는 출력만으로는
서버가 돈다는 증거가 아니므로, 배포 전후를 비교해 확인했다.

| 무엇을 봤나 | 결과 |
|---|---|
| 서버 응답 | `{"status":"ok","env":"production"}` |
| 소스 수(배포 전 → 후) | **11 → 13** |
| 배포된 스펙 vs 저장소 스펙 | 완전 일치 — 배포된 코드가 저장소와 같다는 뜻이다 |
| 저장소 검증 스크립트 | 모든 필수 검증 통과 |
| 서버에서 새 소스 수집 | `applyhome` 7건, `lh_apply` 67건 — raw·공통 스키마 양쪽 적재 완료 |
| 조회 | API로 67건·7건 모두 조회됨. 유형 원문 10종 보존, 67건 전부 상세 링크 보유 |

새 소스 둘이 검증 스크립트에서 "컬렉션이 아직 없다"로 나오는 것은 **실패가 아니라 정보**다 —
정기 수집이 돌기 전 상태가 정상이기 때문이다. 수집을 한 번 돌린 뒤에는 그 정보도 사라진다.

정기 수집에 두 소스를 손으로 등록할 자리는 없다 — `cron/collect_all.sh`가 소스 목록을 코드에서
뽑으므로 다음 실행에 자동으로 포함된다.

**이 배포는 비밀값 저장소를 거치지 않았다.** 그 경로의 자격증명이 사용 횟수 소진으로 무효가 된
상태라, 환경에 이미 있는 값으로 배포했다. 그래서 이 성공은 **배포 절차와 서버가 정상**이라는
증거이고, 비밀값 저장소 경로가 동작한다는 증거는 아니다 — 그쪽은 자격증명을 새로 발급한 뒤
워크플로 배포로 한 번 확인해야 한다.

## 2026-10-03 — v1.7 등록할 저장소 비밀값이 자격증명 셋으로 줄었다

접속 문자열과 API 키를 저장소 비밀값으로 등록하라고 적어 두었던 목록을 지웠다. 그 값들은 이제
Infisical에 있고 배포가 거기서 받아 간다.

**새 환경변수를 서버에 도달시키는 방법도 바뀌었다** — 예전에는 워크플로의 `env` 목록에도 손으로
추가해야 했는데, 이제 Infisical에 넣으면 배포가 함께 받아 간다. 손으로 고칠 자리가 하나 줄었다.

## 2026-10-02 — v1.6 주소 단일 출처를 문장이 아니라 검사기가 지키게 했다

이 문서의 표가 배포 서버 주소의 단일 출처라고 선언해 두고, "같은 주소를 든 코드 쪽 세 곳"을
문장으로 적어 두었다. **그 목록이 이미 실제와 달라져 있었다** — 적힌 파일 하나는 더 이상 주소를
들고 있지 않았고, 적히지 않은 두 곳이 들고 있었다.

목록을 고쳐 적는 대신 문장에서 지웠다. 자리 목록과 "전부 같은 값인가"는
`scripts/checks/server_address.py`가 소유하고 CI가 검사한다 — 사람이 세는 목록은 또 낡는다.

## 2026-10-01 — v1.5 DATABASE_URL을 배포 경로에 선택값으로 배선

배포가 VM에 만드는 환경 파일과 워크플로의 시크릿 목록에 `DATABASE_URL`을 더했다. **필수가 아니다**
— 없으면 정제 결과를 관계형 저장소에 쓰는 경로만 꺼지고 배포는 성공한다. 기존 두 API 키와 같은
취급이다.

테이블을 만드는 마이그레이션은 배포가 아직 자동으로 돌리지 않는다. 배포가 매번 스키마를 건드리면
실패 지점이 하나 늘고, 그 실패가 서버 기동 실패와 구분되지 않는다 — 처음 한 번은 직접 돌리는
것으로 두고 문서에 적었다.

## 2026-09-20 — v1.4 e2-micro 메모리 서술 정정, cron 등록 대상 변경

"전체 크롤링 피크 메모리 ~124MB라 1GB에 여유 있게 들어간다"고 적혀 있었으나, 실제 배포 환경에서
수집이 호스트 메모리를 고갈시켜 VM이 멈췄다(2026-09-19). 그 수치는 이 워크로드의 상한을 대표하지
못했다 — 여유가 있다는 서술을 지우고, 상한을 걸고 소스마다 컨테이너를 끊는 현재 구성을 적었다.
crontab 등록 대상도 `scripts/run_collectors.py`에서 `cron/collect_all.sh`로 갱신했다.

## 2026-09-20 — v1.3 루트 README의 절 이름 인용 정정

헤더의 역할/범위가 로컬 실행법을 `README.md` "Quick Start"로 안내했는데 그 문서의 절 제목은
"빠른 시작"이다 — 실제 제목으로 고쳤다.

## 2026-09-19 — v1.2 배포 주소 단일화, 계획 목록을 `limitations.md`로 이관

- 배포 주소가 이 문서 안에서만 6곳에 하드코딩돼 있었다. "배포 상태와 접속 정보" 표 한 곳을 단일
  출처로 삼고 나머지는 `<BASE_URL>`로 바꿨으며, 같은 값을 들고 있는 코드 3곳
  (`sdk/src/config.ts`, `.github/workflows/server-verify.yml`, `scripts/verify_deployment.py`)을
  명시해 IP가 바뀔 때 함께 고칠 곳을 한 번에 알 수 있게 했다.
- crontab 표현식을 본문에 다시 적던 것을 지우고 `cron/crontab.example`을 가리키게 했다.
- "다음 단계(이번 작업 범위 밖)" 절을 삭제했다 — 계획 목록은 현재 상태 서술이 아니다. 그중
  인증과 고정 IP는 `docs/limitations.md`가 제약으로 소유하고, CD는 "1회 설정" 절차로 남겼다.
- "CD 활성화에 필요한 사전 준비(아직 안 되어 있음)"에서 완료 여부 단정을 뺐다 — 저장소 안에서
  확인할 수 없는 사실이다. 대신 GitHub Actions 탭에서 확인하는 법을 적었다.
- "이 컴퓨터에는 Google Cloud SDK가 이미 설치돼 있다(에이전트가 준비함)"처럼 특정 실행 환경에만
  성립하는 서술을 일반 절차로 바꿨다.
## 2026-09-18 — 배포를 CI 성공에 연결

`deploy-gcp.yml`이 `main` push만 보고 돌아, 테스트가 깨진 커밋도 그대로 배포됐다. CI가 성공한
커밋에서만 배포되도록 `workflow_run` + `conclusion == 'success'`로 바꿨다. `workflow_run`에는
`paths` 필터를 쓸 수 없어, 기존 paths 필터의 의도(서버 동작에 영향을 주는 변경일 때만 재배포)는
직전 성공 배포 커밋과의 diff 판정 스텝으로 옮겼다. 문서에서는 트리거 조건 서술을
[`ci-cd.md`](../docs/ci-cd.md) 링크로 대체하고, GCP 서비스 계정·Secrets 사전 준비만 남겼다.

## 2026-09-18 — v1.1 MongoDB 접속 문자열 출처 서술 수정

`MONGODB_URI`의 출처를 외부 협업 도구 페이지 이름으로 안내하던 것을 그 이름 없이 "운영 담당자에게 받는다"로 바꿨다(`scripts/gcp_deploy.sh` 주석도 동일하게 수정). 저장소 밖 자료를 가리키는 서술(요구사항 관리 티켓 코드, 저장소 밖 문서, 저장소 밖 인터뷰 기록, 다른 저장소 이름, 외부 협업 도구 페이지, clone하면 성립하지 않는 상위 경로 표기)을 전부 저장소 안의 사실로 다시 썼다. 같은 종류의 참조가 다시 들어오면 `scripts/check_external_refs.py`가 CI와 pre-commit에서 막는다.

## 2026-09-17 — 배포 자동화(CD) 워크플로 추가

`main` push 시 자동 배포가 안 되고 있다는 점을 사용자가 지적해 확인한 결과: CD 워크플로 자체가
존재하지 않았고(`ci.yml`/`sdk-publish.yml`/`server-verify.yml`만 있음), 실제 운영 서버
(`34.59.75.165:8000`)에 curl로 `/openapi.json`을 직접 조회해 저장소 현재 `openapi.json`과
경로를 diff한 결과 13개 중 6개 경로(`/source-configs*` 전체, `/activities/{id}/unmerge`)가
없는, 이번 세션 작업 이전 시점의 낡은 빌드가 떠 있는 상태임을 확인했다.

`.github/workflows/deploy-gcp.yml`을 신규 추가 — `src/`/`scripts/`/`requirements.txt`/
`Dockerfile`/`cron/` 변경이 `main`에 push되면 기존 `scripts/gcp_deploy.sh`를 그대로 재사용해
재배포(스크립트 자체가 idempotent라 VM/방화벽 생성 단계는 건너뛰고 실제로는 코드 전송·이미지
재빌드·컨테이너 재시작만 수행). `scripts/gcp_deploy.sh`의 `gcloud compute scp`/`ssh` 3곳에
`--quiet`를 추가 — 비대화형 CI 러너에서 최초 SSH 키 생성 등 대화형 프롬프트로 멈추는 것을 방지.

다만 GCP 서비스 계정 생성·JSON 키 발급·GitHub Secrets 등록·OS Login 활성화는 브라우저
로그인/계정 관리가 섞여 있어 에이전트가 대신 할 수 없다 — 사람이 1회 준비해야 활성화된다
(`docs/deployment-gcp.md` "CD 활성화에 필요한 사전 준비" 절 참고). 그 전까지는 지금처럼
`scripts/gcp_deploy.sh`를 수동 실행해야 한다.

## 2026-09-13 — "다음 단계" 인증 목록에 `/source-configs`, `/activities/{id}/unmerge` 추가

데이터 정제 재검토에서, 교차 출처 중복 병합이 추가한 `POST /activities/{id}/unmerge`가
데이터 상태(병합 여부)를 바꾸는 쓰기 액션인데 인증 미비 목록에 반영이 안 돼 있던 걸 발견 —
`/crawl-jobs`와 나란히 명시. 같은 사각지대였던 `/source-configs`도 함께 추가.

## 2026-09-03 — 크롤링 하루 2회(KST 12시/18시)로 확장

기존 하루 1회(KST 12시)에서 하루 2회(KST 12시/18시)로 크론·검증 스케줄을 함께 확장했다.

## 2026-08-29 — 실제 배포 및 스크립트 버그 2건 수정

`gcloud auth login` + GCP 결제 계정 연결 완료 후 `scripts/gcp_deploy.sh taco-infocrawling` 실행으로
실제 배포 완료. VM `taco-crawling-vm`(zone `us-central1-a`), 외부 IP `34.59.75.165`. `/health`,
`/activities` 응답 확인 완료(MongoDB Atlas 연동 정상).

배포 중 Windows 환경에서 스크립트 버그 2건을 발견해 `scripts/gcp_deploy.sh`에서 수정했다:

1. **파일 전송**: Windows의 `gcloud compute scp`는 내부적으로 `pscp`를 쓰는데, `pscp`는 OpenSSH
   전용 플래그(`--scp-flag="-o StrictHostKeyChecking=no"`)와 원격 경로의 `~` 확장을 지원하지
   않아 전송이 조용히 실패했다(에러를 `|| echo`로 삼켜서 눈에 안 띔). `tar`로 저장소를 묶어 절대
   경로로 전송한 뒤 VM에서 풀어내는 방식으로 교체 — OS 무관하게 동작한다.
2. **crontab 등록**: `set -euo pipefail` 상태에서 `crontab -l 2>/dev/null | grep -v ...`가
   (기존 crontab이 없어 `grep -v`가 매칭 없음 → exit 1) 실패하면서 파이프 앞부분이 중단돼, 뒤에
   이어지는 `echo`가 실행되지 않고 빈 내용이 `crontab -`으로 들어가 크론이 등록되지 않는 문제가
   있었다. `|| true`를 추가해 해결.

또한 실제 VM(Debian 12 기본 이미지)의 타임존이 UTC로 확인됐다(Asia/Seoul 아님).

## 2026-08-28 — 1차 결정: Render 무료 + GitHub Actions (이후 같은 날 저녁 번복)

"0원 유지"만 보고 Render 무료 Web Service + GitHub Actions 스케줄(배포된 서버의 `POST
/crawl-jobs`를 호출)로 결정했었다. Render는 관리형 서비스라 OS cron을 등록할 SSH 접근 자체가
없고, Render의 자체 Cron Job은 유료 기능이라 위 2026-08-27 계획(OS cron)을 포기하고 GitHub
Actions로 우회해야 했다.

## 2026-08-28 — 재결정: GCP e2-micro + OS cron (현재 방식)

사용자가 위 Render 결정을 직접 재검토: "GitHub Actions로 트리거한 건 내 판단 미스였다(메모리가
부족할 줄 알고)" — 즉 Render를 고른 이유가 실제로는 메모리 제약이 아니라 "0원 유지"만 보고
서두른 선택이었다는 판단. 여기에 "GCP를 실제로 써보는 연습도 겸하고 싶다"는 요구가 더해져 GCP
Compute Engine e2-micro(Always Free) + OS cron으로 재결정했다 — 2026-08-27 최초 계획으로
복귀한 것이기도 하다. Render 조합의 산출물(`render.yaml`, `docs/deployment-render.md`,
`.github/workflows/daily-crawl.yml`)은 이력 보존 없이 삭제했다.

배포 실행 주체: `gcloud auth login`(사람이 브라우저로 직접 로그인)만 사람이 하고, 이후 VM
생성·방화벽·배포·crontab 등록은 전부 에이전트가 `scripts/gcp_deploy.sh`로 대신 실행 — Render
때(콘솔 클릭만 가능)와 다른 점.

## 2026-08-27 — 최초 계획: 배포 서버 자신의 OS cron

"진짜 0원 유지" + "기존에 원했던 실제 OS cron 방식을 되도록 살린다"는 제약으로 배포 서버 자체의
crontab에 `scripts/run_collectors.py`를 등록하는 방식을 최초 계획으로 세웠다.

