# 배포 — GCP Compute Engine e2-micro (Always Free VM) + OS cron

> **이 문서의 역할/범위**: API 서버(`src/api`)를 실제로(로컬이 아니라 팀원이 접속할 수 있는 공개
> URL로) 배포하는 방법과, 매일 1회 크롤링을 어떻게 자동 실행하는지를 다룬다. 로컬 실행법은
> `README.md` "Quick Start", 로컬에서 전체 스택을 확인하는 방법은 `docker.md`를 본다. 서버 안에서
> cron을 등록하는 상세 방법은 `cron/README.md`를 본다 — 이 문서는 "VM 자체를 어떻게 만들고 배포
> 파이프라인을 어떻게 돌리는가"를 다룬다.
>
> **작성일**: 2026-08-28 · **최종 갱신**: 2026-09-01(크론 시각 오기 수정 — "새벽 3시"가 아니라
> VM이 UTC라 실제로는 KST 낮 12시) · **버전**: 1.1.1

## 왜 이 조합인가 (GCP Compute Engine e2-micro + OS cron)

Ouroboros interview로 다음 제약을 확정했다: **"진짜 0원 유지"** + **"GCP를 실제로 써보는 연습도
겸한다"** + **"기존에 원했던 실제 OS cron 방식을 되도록 살린다"**(2026-08-27에 처음 세웠던 계획).

- **컴퓨트 = GCP Compute Engine e2-micro (Always Free 티어).** us-west1/us-central1/us-east1
  리전 중 하나에서 e2-micro 인스턴스 1대는 매달 항상 무료다(과금 없음, 카드는 본인 확인용으로만
  등록). 실제 11개 소스 전체 크롤링을 로컬에서 재현해 측정한 피크 메모리(~124MB)가 e2-micro의
  1GB RAM에 여유 있게 들어가는 것을 확인했다(`docs/migration.md` 2026-08-28 실행 이력 참고) —
  코드 수정 없이 그대로 올릴 수 있다.
- **스케줄링 = 실제 OS cron.** Render 같은 관리형 서비스와 달리 e2-micro는 SSH로 접속 가능한
  진짜 리눅스 서버이므로, 2026-08-27에 원래 세웠던 계획대로 서버 자체의 crontab에
  `scripts/run_collectors.py`를 등록한다 — GitHub Actions나 다른 외부 스케줄러에 의존할 필요가
  없다(상세 등록 방법은 `cron/README.md`).
- **이건 2026-08-28에 한 번 거쳐갔던 "Render 무료 Web Service + GitHub Actions 트리거" 결정을
  다시 뒤집은 것이다.** 그 결정은 "0원 유지"만 보고 고른 조합이었는데, Render가 관리형 서비스라
  OS cron을 쓸 수 없어 GitHub Actions로 우회해야 했다 — 실제로는 메모리 문제가 전혀 아니었는데
  그렇게 판단해 선택을 서두른 것이 잘못이었다(사용자 판단, 2026-08-28). GCP e2-micro도 마찬가지로
  0원이면서, 진짜 서버라 우회 없이 원래 계획(OS cron)을 그대로 쓸 수 있어 최종 선택했다. 관련
  산출물(`render.yaml`, `.github/workflows/daily-crawl.yml`, `docs/deployment-render.md`)은
  삭제했다 — 상세 이력은 `docs/migration.md`에 남아 있다.
- **MongoDB는 그대로 Atlas 무료 클러스터(M0)를 쓴다** — 컴퓨트를 어디에 두는지와 무관하게 이미
  결정된 부분(`secrets-and-config.md` "팀 공유 MongoDB" 절)이라 이번 배포 결정으로 바뀌는 게 없다.
- **`/crawl-jobs`는 이번에도 인증을 붙이지 않는다** — 실제 공개 URL이 되면 그 주소를 아는 누구나
  임의로 크롤링을 반복 트리거할 수 있다는 위험을 인지한 상태에서, "일단 돌아가는 것 확보"를
  우선했다(사용자 결정, 2026-08-28). **다음 단계**(아래 참고)로 남겨둔다.

## 역할 분담 — 사람이 직접 할 일 vs 에이전트가 대신 할 일

계정 생성·결제 정보 입력·브라우저 로그인은 AI 에이전트가 대신 할 수 없다(정책상 금지 — 과금 없는
무료 티어여도 마찬가지). 반면 **`gcloud auth login`으로 로컬 CLI가 한 번 인증되고 나면, 그 뒤의
VM 생성·방화벽 설정·배포·crontab 등록은 전부 에이전트가 `gcloud` CLI로 직접 실행할 수 있다** —
Render 때(콘솔 클릭만 가능)와 가장 크게 다른 점이다.

### 1) 사람이 먼저 할 일 (아래 3가지, 순서대로)

1. **GCP 계정 + 프로젝트 생성 + 결제 계정 연결**: [console.cloud.google.com](https://console.cloud.google.com)
   에서 (기존 구글 계정으로) 로그인 → 새 프로젝트 생성(프로젝트 ID를 메모해둔다, 예:
   `taco-infocroll-123456`) → 결제 계정 연결(카드는 본인 확인용, Always Free 한도 안에서는
   과금되지 않는다).
2. **로컬 gcloud CLI 로그인**: 이 컴퓨터에는 Google Cloud SDK가 이미 설치돼 있다(에이전트가 준비함,
   `gcloud --version`으로 확인 가능). 터미널에서 아래 두 명령을 **직접** 실행한다(브라우저 로그인
   창이 뜬다 — 에이전트는 본인 대신 로그인할 수 없다):
   ```bash
   gcloud auth login
   gcloud config set project <위에서 메모한 PROJECT_ID>
   ```
3. **팀 공유 MongoDB 접속 문자열 준비**: 팀 노션 문서에서 Atlas 접속 문자열(`MONGODB_URI`)을
   복사해둔다(`.env.example` 참고 형식) — 다음 단계에서 필요하다.

### 2) 그다음부터는 에이전트가 실행 (`scripts/gcp_deploy.sh`)

로그인이 끝났다고 알려주면, 아래 명령 한 줄로 나머지(Compute Engine API 활성화 → 방화벽 규칙 →
e2-micro VM 생성(Docker 자동 설치) → 저장소 파일 전송 → 이미지 빌드·컨테이너 실행 → crontab 등록)를
전부 대신 실행한다:

```bash
MONGODB_URI="<Atlas 접속 문자열>" ./scripts/gcp_deploy.sh <PROJECT_ID>
# 선택: DATA_GO_KR_SERVICE_KEY_DECODING=... YOUTHCENTER_API_KEY=... 도 같이 넘기면
#       복지로/온통청년 collector도 함께 동작한다(없어도 배포는 되고 그 두 소스만 스킵됨)
```

스크립트 내용과 각 단계 설명은 `scripts/gcp_deploy.sh`의 헤더 주석 참고. 완료되면 VM의 외부 IP와
API URL(`http://34.59.75.165:8000`)을 콘솔에 출력한다.

## 실제 배포 결과 (2026-08-29)

`gcloud auth login` + GCP 결제 계정 연결 완료 후 `scripts/gcp_deploy.sh taco-infocrawling` 실행으로
실제 배포 완료. VM 이름 `taco-crawling-vm`(zone `us-central1-a`), 외부 IP `34.59.75.165`
(임시/ephemeral IP — 재시작 시 바뀔 수 있음, "다음 단계" §2 참고). `/health`, `/activities` 응답
확인 완료(MongoDB Atlas 연동 정상).

배포 중 Windows 환경에서 스크립트 버그 2건을 발견해 `scripts/gcp_deploy.sh`에서 수정했다:
1. **파일 전송**: Windows의 `gcloud compute scp`는 내부적으로 `pscp`를 쓰는데, `pscp`는 OpenSSH
   전용 플래그(`--scp-flag="-o StrictHostKeyChecking=no"`)와 원격 경로의 `~` 확장을 지원하지
   않아 전송이 조용히 실패했다(에러를 `|| echo`로 삼켜서 눈에 안 띔). `tar`로 저장소를 묶어 절대
   경로로 전송한 뒤 VM에서 풀어내는 방식으로 교체 — OS 무관하게 동작한다.
2. **crontab 등록**: `set -euo pipefail` 상태에서 `crontab -l 2>/dev/null | grep -v ...`가
   (기존 crontab이 없어 `grep -v`가 매칭 없음 → exit 1) 실패하면서 파이프 앞부분이 중단돼, 뒤에
   이어지는 `echo`가 실행되지 않고 **빈 내용이 `crontab -`으로 들어가 크론이 등록되지 않는** 문제가
   있었다. `|| true`를 추가해 해결.

또한 실제 VM(Debian 12 기본 이미지)의 타임존은 **UTC**로 확인됐다(Asia/Seoul 아님) — 크론 실행
시각 관련 상세는 `cron/README.md` "설치 방법" 절 참고.

## 동작 확인

- `curl http://34.59.75.165:8000/health` → `{"status": "ok"}`류 응답 확인.
- 브라우저로 `http://34.59.75.165:8000/docs` 접속 → Swagger UI로 전체 API 확인.
- VM에 SSH로 접속해 `crontab -l`로 크론이 등록됐는지, `docker ps`로 `taco-api` 컨테이너가 떠 있는지
  확인한다(`gcloud compute ssh taco-crawling-vm --zone=us-central1-a`).

## 팀원 접속 정보 (그대로 복사해 공유)

- **API 베이스 URL**: `http://34.59.75.165:8000` (배포 완료 시 출력된 값 — IP는 고정 IP를 예약하지
  않는 한 VM을 재시작하면 바뀔 수 있다, 아래 "다음 단계" 참고)
- **API 문서(Swagger UI)**: `http://34.59.75.165:8000/docs` — 로그인 없이 바로 보이고, 여기서 직접
  요청도 날려볼 수 있다.
- **데이터 조회**: `GET /activities`(통합 스키마), `GET /raw/{source}`(소스별 원본) — 둘 다 인증
  없이 조회 가능.
- **수동 재크롤링이 필요할 때**: `POST /crawl-jobs`에 `{"source": "linkareer"}`(특정 소스) 또는
  `{}`(전체 소스)를 보내면 202와 함께 `job_id`가 오고, `GET /crawl-jobs/{job_id}`로 진행 상태를
  볼 수 있다(`mongodb-schema.md` "/crawl-jobs" 절 참고). 매일 KST 낮 12시(VM 타임존이 UTC라
  crontab은 `0 3 * * *`로 등록됨, `cron/README.md` 참고) 자동으로도 돌지만 즉시 필요하면 이걸 쓴다.
- **주의**: 위 API들은 아직 인증이 없다 — URL 자체를 외부에 공개하지 않는다(다음 단계에서 보호 예정).

## 다음 단계 (이번 라운드 범위 밖)

1. **`/crawl-jobs` 인증** — 지금은 공유비밀키 등 최소한의 보호도 없이 배포됐다(사용자 결정,
   2026-08-28 — "일단 배포, 문제 생기면 그때 추가"). URL이 외부로 새어나가면 누구나 반복 트리거할
   수 있으므로, 실사용이 늘면 우선순위 높여 처리한다.
2. **고정 외부 IP 예약** — 지금은 VM을 재시작하면 외부 IP가 바뀔 수 있는 임시(ephemeral) IP다.
   팀원에게 URL을 계속 공유해야 하면 GCP에서 고정(static) 외부 IP를 예약하는 게 좋다(Always Free
   한도 안에서는 "사용 중인" 고정 IP는 무료, "생성만 하고 안 붙인" 고정 IP는 과금 대상이라는 점만
   주의).
3. **배포 자동화(CD)** — 지금은 `scripts/gcp_deploy.sh`를 코드가 바뀔 때마다 사람이 다시 실행해야
   한다(또는 에이전트에게 다시 요청). 자동 재배포(예: push 시 GitHub Actions가 VM에 SSH로 접속해
   재배포)는 이번 라운드 범위 밖이다.
