# `docs/deployment-gcp.md` 변경 이력

> 대응 문서: [`../docs/deployment-gcp.md`](../docs/deployment-gcp.md). 이 파일은 로그다 — 현재
> 배포 방식/접속 정보는 대응 문서를 본다.

## 2026-10-07 — v1.14 관련성·지역·인턴 검색 보완 배포

RAG API에 quality-question 이미지를 배포했다. 기존 데이터 분석 추천을 유지하면서
앱 개발·디자인 인턴·희소 주제·원문 지역 항목을 재검증했다. 원장과 벡터를 재작성하지 않았다.

## 2026-10-07 — v1.13 후속 비교·지원 계획 배포 검증

RAG 테스트 API에 명확한 대상 해석과 잘못된 제안 날짜 제거를 배포했다. 프론트 경유
비교 2건·계획 5단계를 확인했다. 계획은 날짜 제거 안내를 포함한 degraded 응답이며
공고별 인용 소유 관계 검증을 통과했다. 중단된 로컬 SSH 터널을 복구했다.

## 2026-10-06 — v1.12 크롤링 연동 증분 색인 적용

운영 API·수집 이미지의 이벤트 기록을 켜고 RAG 읽기 전용 증분 워커를 배포했다. 실제 이벤트 1건 완료·벡터 1개 재사용·추가 임베딩 0개와 API health를 확인했다. 기존 cron을 유지하고 새 전체 재색인 일정은 만들지 않았다.

## 2026-10-06 — v1.11 운영 공고 전체 임베딩 실행

사용자가 공고 제목·요약·원문의 Gemini 전송을 명시적으로 승인하여 전수 색인 배치를 시작했다.
읽기 전용 계정으로 원장을 조회하며 기존 표본 세대와 별도 세대를 사용한다.
- 배치 종료 코드 0. 신규 임베딩 5,483개를 저장하고 마지막 교체 단계에서는 완료 벡터 전부를 재사용했다.
- PostgreSQL 검증: production-source-v1은 공고 4,791건·청크 5,483개·768차원이다.
- 기존 real-local-v1의 90건·104벡터는 보존했다. RAG 테스트 API만 원장·새 세대로 전환했다.
- 첫 온라인 추천은 원격 순차 조회로 30초 제한을 넘겼다. 후보·원문·최신 상태 조회를 최대 8개 동시 읽기로 수정했다.
- 수정 후 추천 hybrid 3건·비교 3건과 인용 검증을 통과했다. 일반 후속 계획은 확인 질문으로 전환되어 기존 제한을 재확인했다.
- 대상을 직전 결과 1·2·3번으로 명시한 계획 요청은 HTTP 200, ok, 계획 6단계와 인용 소유 관계 검증을 통과했다.
- 코드 테스트 604개 통과, 커버리지 86.12%. 실제 청구 금액은 조회하지 않았다.

## 2026-10-06 — v1.10 운영 읽기 계정 연결 및 전수 점검

RAG 전용 read 계정 연결을 검증했다. 운영 원장 직접 조회 4,791건·5,483청크·6,010,654바이트를 확인했다. 전체 임베딩 실행은 Gemini 외부 전송 승인 부족으로 자동 검토가 차단했다. 배치는 시작하지 않았고 API는 기존 표본을 유지한다.

## 2026-10-06 — v1.9 운영 원장 직접 색인 준비

운영 DB 총 4,791건을 읽기 조회로 확인했다. 운영 자격증명 전달은 자동 승인 검토가 명시적 사용자 승인을 요구하여 차단했으며, 이동·임베딩·API 연결 전환은 실행하지 않았다.

## 2026-10-06 — v1.8 충전 후 GCP 3턴 검증 완료

사용자가 Gemini 크레딧 8,000원 충전 후 제한된 검증 실행을 승인했다. 첫 3턴에서 추천·비교는
ok, 계획은 needs_clarification이었다. 같은 질문 순서로 재검증한 두 번째 3턴은 모두 HTTP 200·ok:
추천 hybrid(카드 3·claims 3), 비교 keyword(카드 3·비교 3), 계획 keyword(카드 3·계획 6)였다.
비교·계획의 keyword 표기는 직전 카드 ID를 원장에서 다시 읽는 경로를 나타낸다.
모든 검증 대상 인용 ID와 공고별 소유 관계를 확인했다. 추가 문서 임베딩은 실행하지 않았다.
계획 의도 해석의 간헐적인 확인 질문은 남은 개선점이며 청구액·잔액은 직접 조회하지 않았다.

## 2026-10-06 — v1.7 인용 수정 배포와 호출 한도 확인

이전 이미지를 taco-rag-pilot:before-citations-20261005로 보존하고 테스트 API만 재배포했다.
로컬과 실행 컨테이너의 ai_google.py SHA-256 일치를 확인했다. DB·기존 운영 서버는 변경하지 않았다.
수정 후 GCP 3턴 검증은 첫 추천 생성의 429(degraded), 이후 질문 해석의 429(503)로 중단됐다.
서버에서 직접 확인한 quota ID는 GenerateRequestsPerDayPerProjectPerModel-FreeTier,
모델은 gemini-2.5-flash, 한도는 일 20회였다. 이를 인용 검증 실패로 잘못 분류하지 않는다.
공급자 한도가 복구되기 전까지 추가 실제 호출을 중단했다. GCP 3턴 성공은 아직 검증되지 않았다.

## 2026-10-05 — v1.6 파일럿 기동·복원·실제 API 검증

사용자의 재개 승인 후 비밀 설정을 SSH로 전송하고 서버 파일 권한을 600으로 제한했다.
MongoDB·pgvector·API를 기동하고 실제 공고 90건·104개 벡터를 복원했다. 색인 재실행은
embedded=0, reused=104로 완료됐다. SSH 터널의 health·공고 조회는 200이며,
추천은 hybrid로 카드 3개를 반환했으나 생성 검증 실패로 degraded, 비교는 ok(3개 비교),
지원 계획은 생성 검증 실패로 degraded였다. 전체 기능 성공으로 간주하지 않는다.
기존 운영 서버 health=200을 확인했다. 공개 포트는 추가하지 않았고 임시 로컬 비밀 파일은 삭제했다.

## 2026-10-05 — v1.5 별도 RAG 테스트 VM 구성

기존 VM의 메모리 969MB 중 사용 가능 약 244MB, API 컨테이너 약 261MB/300MB를 확인했다.
사용자의 별도 유료 VM 승인을 받아 e2-medium 4GB·20GB 디스크의 테스트 VM을 생성했다.
기존 API와 cron은 변경하지 않고 loopback 포트·독립 볼륨의 Compose 배포 구성을 추가했다.
VM 생성·Docker 설치·소스/공개 공고/벡터 스냅샷 전송·이미지 빌드를 완료했다. 비밀 설정 전송은
자동 승인 검토가 별도의 명시적 동의를 요구해 보류했다. 서비스 기동·데이터 복원·HTTP 검증은
그 승인을 받은 뒤 수행해야 하며 아직 완료로 기록하지 않는다.
백엔드 590개 테스트(커버리지 85.89%)와 실제 PostgreSQL 통합 테스트 2개, 정적·레이어·문서 검사를 통과했다.

## 2026-09-20 — v1.4 e2-micro 메모리 서술 정정, cron 등록 대상 변경

"전체 크롤링 피크 메모리 ~124MB라 1GB에 여유 있게 들어간다"고 적혀 있었으나, 실제 배포 환경에서
수집이 호스트 메모리를 고갈시켜 VM이 멈췄다(2026-09-19). 그 수치는 이 워크로드의 상한을 대표하지
못했다 — 여유가 있다는 서술을 지우고, 상한을 걸고 소스마다 컨테이너를 끊는 현재 구성을 적었다.
crontab 등록 대상도 `scripts/run_collectors.py`에서 `cron/collect_all.sh`로 갱신했다.

## 2026-09-20 — v1.3 루트 README의 절 이름 인용 정정

헤더의 역할/범위가 로컬 실행법을 `README.md` "Quick Start"로 안내했는데 그 문서의 절 제목은
"빠른 시작"이다 — 실제 제목으로 고쳤다.

## 2026-08-27 — 최초 계획: 배포 서버 자신의 OS cron

"진짜 0원 유지" + "기존에 원했던 실제 OS cron 방식을 되도록 살린다"는 제약으로 배포 서버 자체의
crontab에 `scripts/run_collectors.py`를 등록하는 방식을 최초 계획으로 세웠다.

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

## 2026-09-03 — 크롤링 하루 2회(KST 12시/18시)로 확장

기존 하루 1회(KST 12시)에서 하루 2회(KST 12시/18시)로 크론·검증 스케줄을 함께 확장했다.

## 2026-09-13 — "다음 단계" 인증 목록에 `/source-configs`, `/activities/{id}/unmerge` 추가

데이터 정제 재검토에서, 교차 출처 중복 병합이 추가한 `POST /activities/{id}/unmerge`가
데이터 상태(병합 여부)를 바꾸는 쓰기 액션인데 인증 미비 목록에 반영이 안 돼 있던 걸 발견 —
`/crawl-jobs`와 나란히 명시. 같은 사각지대였던 `/source-configs`도 함께 추가.

## 2026-09-18 — 배포를 CI 성공에 연결

`deploy-gcp.yml`이 `main` push만 보고 돌아, 테스트가 깨진 커밋도 그대로 배포됐다. CI가 성공한
커밋에서만 배포되도록 `workflow_run` + `conclusion == 'success'`로 바꿨다. `workflow_run`에는
`paths` 필터를 쓸 수 없어, 기존 paths 필터의 의도(서버 동작에 영향을 주는 변경일 때만 재배포)는
직전 성공 배포 커밋과의 diff 판정 스텝으로 옮겼다. 문서에서는 트리거 조건 서술을
[`ci-cd.md`](../docs/ci-cd.md) 링크로 대체하고, GCP 서비스 계정·Secrets 사전 준비만 남겼다.

## 2026-09-18 — v1.1 MongoDB 접속 문자열 출처 서술 수정

`MONGODB_URI`의 출처를 외부 협업 도구 페이지 이름으로 안내하던 것을 그 이름 없이 "운영 담당자에게 받는다"로 바꿨다(`scripts/gcp_deploy.sh` 주석도 동일하게 수정). 저장소 밖 자료를 가리키는 서술(요구사항 관리 티켓 코드, 저장소 밖 문서, 저장소 밖 인터뷰 기록, 다른 저장소 이름, 외부 협업 도구 페이지, clone하면 성립하지 않는 상위 경로 표기)을 전부 저장소 안의 사실로 다시 썼다. 같은 종류의 참조가 다시 들어오면 `scripts/check_external_refs.py`가 CI와 pre-commit에서 막는다.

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
