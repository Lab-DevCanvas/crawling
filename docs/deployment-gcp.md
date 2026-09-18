# 배포 — GCP Compute Engine e2-micro (Always Free VM) + OS cron

> **이 문서의 역할/범위**: API 서버(`src/api`)를 실제로(로컬이 아니라 팀원이 접속할 수 있는 공개
> URL로) 배포하는 방법과, 매일 2회 크롤링을 어떻게 자동 실행하는지를 다룬다. 로컬 실행법은
> `README.md` "Quick Start", 로컬에서 전체 스택을 확인하는 방법은 `docker.md`를 본다. 서버 안에서
> cron을 등록하는 상세 방법은 `cron/README.md`를 본다 — 이 문서는 "VM 자체를 어떻게 만들고 배포
> 파이프라인을 어떻게 돌리는가"를 다룬다.
>
> **최종 갱신**: 2026-09-18

## 왜 이 조합인가 (GCP Compute Engine e2-micro + OS cron)

- **컴퓨트 = GCP Compute Engine e2-micro (Always Free 티어).** us-west1/us-central1/us-east1
  리전 중 하나에서 e2-micro 인스턴스 1대는 매달 항상 무료다(과금 없음, 카드는 본인 확인용으로만
  등록). 실제 11개 소스 전체 크롤링의 피크 메모리(~124MB)는 e2-micro의 1GB RAM에 여유 있게
  들어간다 — 코드 수정 없이 그대로 올릴 수 있다.
- **스케줄링 = 실제 OS cron.** e2-micro는 SSH로 접속 가능한 진짜 리눅스 서버이므로, 서버 자체의
  crontab에 `scripts/run_collectors.py`를 등록한다 — GitHub Actions나 다른 외부 스케줄러에
  의존할 필요가 없다(상세 등록 방법은 `cron/README.md`).
- **MongoDB는 Atlas 무료 클러스터(M0)를 쓴다** — 컴퓨트를 어디에 두는지와 무관한 결정
  (`secrets-and-config.md` "팀 공유 MongoDB" 절).
- **`/crawl-jobs`는 인증을 붙이지 않는다** — 실제 공개 URL이 되면 그 주소를 아는 누구나 임의로
  크롤링을 반복 트리거할 수 있다는 위험을 인지한 상태에서, "일단 돌아가는 것 확보"를 우선한
  현재 상태다. **다음 단계**(아래 참고)로 남겨둔다.

이 결정에 이르기까지의 검토 과정(Render 조합을 먼저 시도했다가 되돌린 이력 등)은
[`../logs/deployment-gcp.md`](../logs/deployment-gcp.md)에 있다.

## 역할 분담 — 사람이 직접 할 일 vs 에이전트가 대신 할 일

계정 생성·결제 정보 입력·브라우저 로그인은 AI 에이전트가 대신 할 수 없다(정책상 금지 — 과금 없는
무료 티어여도 마찬가지). 반면 **`gcloud auth login`으로 로컬 CLI가 한 번 인증되고 나면, 그 뒤의
VM 생성·방화벽 설정·배포·crontab 등록은 전부 에이전트가 `gcloud` CLI로 직접 실행할 수 있다.**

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

## 배포 상태

VM 이름 `taco-crawling-vm`(zone `us-central1-a`), 외부 IP `34.59.75.165`(임시/ephemeral IP —
재시작 시 바뀔 수 있음, "다음 단계" §2 참고). 실제 VM(Debian 12 기본 이미지)의 타임존은 **UTC**다
(Asia/Seoul 아님) — 크론 실행 시각 관련 상세는 `cron/README.md` "설치 방법" 절 참고. 배포
과정에서 있었던 스크립트 버그 수정 이력은 [`../logs/deployment-gcp.md`](../logs/deployment-gcp.md)에
있다.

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
  볼 수 있다(`mongodb-schema.md` "/crawl-jobs" 절 참고). 매일 KST 12시와 18시(VM 타임존이 UTC라
  crontab은 `0 3,9 * * *`로 등록됨, `cron/README.md` 참고) 자동으로도 돌지만 즉시 필요하면 이걸 쓴다.
- **주의**: 위 API들은 아직 인증이 없다 — URL 자체를 외부에 공개하지 않는다(다음 단계에서 보호 예정).

## 다음 단계 (이번 라운드 범위 밖)

1. **`/crawl-jobs`, `/source-configs`, `POST /activities/{id}/unmerge` 인증** — 지금은 공유비밀키
   등 최소한의 보호도 없이 배포돼 있다("일단 배포, 문제 생기면 그때 추가" 원칙). `/crawl-jobs`처럼
   반복 트리거되는 것 외에, `/unmerge`(REQ-F-012)는 데이터 상태를 바꾸는 쓰기 액션이라 URL이
   외부로 새어나가면 누구나 병합 상태를 임의로 원복할 수 있다는 노출 표면이 추가됐다 — 실사용이
   늘면 우선순위 높여 처리한다.
2. **고정 외부 IP 예약** — 지금은 VM을 재시작하면 외부 IP가 바뀔 수 있는 임시(ephemeral) IP다.
   팀원에게 URL을 계속 공유해야 하면 GCP에서 고정(static) 외부 IP를 예약하는 게 좋다(Always Free
   한도 안에서는 "사용 중인" 고정 IP는 무료, "생성만 하고 안 붙인" 고정 IP는 과금 대상이라는 점만
   주의).
3. **배포 자동화(CD)** — `.github/workflows/deploy-gcp.yml`로 구현됨(트리거 조건과 배포 대상
   판정 방식은 [`ci-cd.md`](./ci-cd.md) 참고 — 기존 `scripts/gcp_deploy.sh`를 그대로 재사용한다).
   **다만 아직 실제로 동작하지 않는다** — 사람이 1회 해야 하는 사전 준비가 남아 있다(아래
   "CD 활성화에 필요한 사전 준비" 참고). 그 전까지는 지금처럼 `scripts/gcp_deploy.sh`를
   사람이(또는 에이전트에게 요청해) 직접 실행해야 한다.

## CD 활성화에 필요한 사전 준비 (사람이 1회 해야 함, 아직 안 되어 있음)

`.github/workflows/deploy-gcp.yml`이 실제로 동작하려면 GCP 콘솔/`gcloud`에서 아래를 한 번
설정해야 한다 — 계정 생성·브라우저 인증이 섞여 있어 에이전트가 대신 할 수 없다:

1. **서비스 계정 생성**: GCP 콘솔 → IAM 및 관리자 → 서비스 계정 → 새로 만들기. 역할은
   `Compute Instance Admin (v1)` + `Service Account User` 부여.
2. **OS Login 권한 추가**: 같은 서비스 계정에 `Compute OS Login` 역할(`roles/compute.osAdminLogin`)도
   추가 — GitHub Actions가 VM에 SSH로 접속하려면 필요하다.
3. **VM에 OS Login 활성화**(최초 1회):
   ```bash
   gcloud compute instances add-metadata taco-crawling-vm --zone=us-central1-a \
     --metadata enable-oslogin=TRUE
   ```
4. **JSON 키 발급**: 위 서비스 계정 상세 화면 → 키 → 새 키 만들기(JSON) → 다운로드.
5. **GitHub Secrets 등록**(저장소 Settings → Secrets and variables → Actions):
   - `GCP_SA_KEY`: 위에서 받은 JSON 키 파일 내용 그대로
   - `GCP_PROJECT_ID`: GCP 프로젝트 ID
   - `MONGODB_URI`: 팀 노션 문서의 Atlas 접속 문자열
   - `DATA_GO_KR_SERVICE_KEY_DECODING`, `YOUTHCENTER_API_KEY`: 선택(없으면 그 두 소스만 스킵)

전부 등록되면 그다음부터 자동 배포가 실제로 시작된다 — `main`의 CI가 성공하고, 그 커밋이 서버
동작에 영향을 주는 변경을 담고 있을 때 돈다([`ci-cd.md`](./ci-cd.md) 참고). GitHub Actions 탭에서
`Deploy API server to GCP` 워크플로 실행 결과로 성공 여부를 확인한다.
