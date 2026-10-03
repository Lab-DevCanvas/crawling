# 배포 — GCP Compute Engine e2-micro (Always Free VM) + OS cron

> 버전: 1.7 · 최종 갱신: 2026-10-03
> 역할/범위: API 서버(`src/api`)를 실제로(로컬이 아니라 팀원이 접속할 수 있는 공개 URL로)
> 배포하는 방법과, 매일 2회 크롤링을 어떻게 자동 실행하는지를 다룬다. 로컬 실행법은
> `README.md` "빠른 시작", 로컬에서 전체 스택을 확인하는 방법은 `docker.md`를 본다. 서버 안에서
> cron을 등록하는 상세 방법은 `cron/README.md`를 본다 — 이 문서는 "VM 자체를 어떻게 만들고 배포
> 파이프라인을 어떻게 돌리는가"를 다룬다.

## 왜 이 조합인가 (GCP Compute Engine e2-micro + OS cron)

- **컴퓨트 = GCP Compute Engine e2-micro (Always Free 티어).** us-west1/us-central1/us-east1
  리전 중 하나에서 e2-micro 인스턴스 1대는 매달 항상 무료다(과금 없음, 카드는 본인 확인용으로만
  등록). RAM 1GB는 이 워크로드에 넉넉하지 않다 — 상한 없이 돌리다 수집이 VM 전체 메모리를 먹고
  호스트가 멈춘 사고가 실제로 있었다([`../cron/README.md`](../cron/README.md) "사고 이력"). 그래서
  API 컨테이너와 수집 컨테이너 양쪽에 메모리 상한을 걸고, 수집은 소스마다 컨테이너를 끊어 돌린다.
- **스케줄링 = 실제 OS cron.** e2-micro는 SSH로 접속 가능한 진짜 리눅스 서버이므로, 서버 자체의
  crontab에 `cron/collect_all.sh`를 등록한다 — GitHub Actions나 다른 외부 스케줄러에
  의존할 필요가 없다(상세 등록 방법은 `cron/README.md`).
- **MongoDB는 Atlas 무료 클러스터(M0)를 쓴다** — 컴퓨트를 어디에 두는지와 무관한 결정
  (`secrets-and-config.md` "팀 공유 MongoDB" 절).

배포된 API에 인증이 없다는 점(운영자용 엔드포인트 포함)은 이 배포 구성이 아니라 저장소 차원의
제약이다 — [`limitations.md`](./limitations.md)가 소유한다.

이 조합을 고르기까지 검토한 다른 후보와 그 결과는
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
2. **로컬 gcloud CLI 로그인**: Google Cloud SDK를 설치하고(`gcloud --version`으로 확인) 터미널에서
   아래 두 명령을 **직접** 실행한다(브라우저 로그인 창이 뜬다 — 에이전트는 본인 대신 로그인할 수
   없다):
   ```bash
   gcloud auth login
   gcloud config set project <위에서 메모한 PROJECT_ID>
   ```
3. **팀 공유 MongoDB 접속 문자열 준비**: 운영 담당자에게 받은 Atlas 접속 문자열(`MONGODB_URI`)을
   복사해둔다(`.env.example` 참고 형식) — 다음 단계에서 필요하다.

### 2) 그다음부터는 에이전트가 실행 (`scripts/gcp_deploy.sh`)

로그인이 끝났다고 알려주면, 아래 명령 한 줄로 나머지(Compute Engine API 활성화 → 방화벽 규칙 →
e2-micro VM 생성(Docker 자동 설치) → 저장소 파일 전송 → 이미지 빌드·컨테이너 실행 → crontab 등록)를
전부 대신 실행한다:

```bash
MONGODB_URI="<Atlas 접속 문자열>" ./scripts/gcp_deploy.sh <PROJECT_ID>
# 선택: DATA_GO_KR_SERVICE_KEY_DECODING=... YOUTHCENTER_API_KEY=... DATABASE_URL=... 도 같이 넘기면
#       복지로/온통청년 collector도 함께 동작한다(없어도 배포는 되고 그 두 소스만 스킵됨)
```

스크립트 내용과 각 단계 설명은 `scripts/gcp_deploy.sh`의 헤더 주석 참고. 완료되면 VM의 외부 IP와
API URL을 콘솔에 출력한다.

## 배포 상태와 접속 정보

| 항목 | 값 |
|---|---|
| VM 이름 / zone / 머신 타입 | `taco-crawling-vm` / `us-central1-a` / `e2-micro` (`scripts/gcp_deploy.sh`) |
| OS / 타임존 | Debian 12 기본 이미지 / **UTC**(Asia/Seoul 아님 — 크론 시각 계산은 [`../cron/README.md`](../cron/README.md)) |
| 컨테이너 이름 | `taco-api` |
| API 베이스 URL | `http://34.59.75.165:8000` |

**이 문서의 표가 API 베이스 URL의 단일 출처다** — 다른 문서는 여기를 가리키기만 한다.

이 IP는 고정이 아니어서 VM을 정지했다 켜면 바뀐다. 그때 같은 주소를 든 자리를 함께 고쳐야 하는데,
**그 목록을 사람이 세지 않는다** — `scripts/checks/server_address.py`가 자리 목록과 "전부 같은
값인가"를 소유하고 CI가 검사한다. 한 곳을 빠뜨리면 거기서 실패하므로 이 문단이 목록을 또 적지
않는다(실제로 예전에 적어 둔 목록이 실제와 달라져 있었다).

빠뜨렸을 때 가장 늦게 드러나는 자리는 패키지로 배포되는 SDK의 기본 주소다 — FE가 설치한 뒤에
알게 된다. 왜 고정 IP·도메인이 없는지는 [`limitations.md`](./limitations.md)가 소유한다.

## 동작 확인

배포 직후, 그리고 IP가 바뀌었을 때 확인하는 것(아래 `<BASE_URL>`은 위 표의 값):

- `curl <BASE_URL>/health` → `{"status": "ok"}`류 응답 확인.
- 브라우저로 `<BASE_URL>/docs` 접속 → Swagger UI로 전체 API 확인.
- VM에 SSH로 접속해 `crontab -l`로 크론이 등록됐는지, `docker ps`로 `taco-api` 컨테이너가 떠 있는지
  확인한다(`gcloud compute ssh taco-crawling-vm --zone=us-central1-a`).

배포된 서버가 계속 살아 있고 실제로 수집하고 있는지는 `.github/workflows/server-verify.yml`이 매일
자동으로 확인한다([`ci-cd.md`](./ci-cd.md)).

## 팀원에게 공유할 내용

- **API 베이스 URL / Swagger UI**: 위 표의 주소와 그 `/docs` 경로. 로그인 없이 바로 보이고 거기서
  직접 요청도 날려볼 수 있다.
- **데이터 조회**: `GET /activities`(통합 스키마), `GET /raw/{source}`(소스별 원본).
- **수동 재크롤링**: `POST /crawl-jobs`에 `{"source": "linkareer"}`(특정 소스) 또는 `{}`(전체
  소스)를 보내면 202와 함께 `job_id`가 오고, `GET /crawl-jobs/{job_id}`로 진행 상태를 본다
  ([`collector-integration.md`](./collector-integration.md) §7). 정기 수집은 `cron/crontab.example`의
  스케줄대로 자동으로 돌지만, 즉시 필요하면 이걸 쓴다.
- **주의**: 전 API가 무인증이고 CORS도 전체 허용이므로 URL 자체를 외부에 공개하지 않는다. 쓰기
  액션(`POST /crawl-jobs`, `/source-configs`의 활성화, `POST /activities/{id}/unmerge`)도 주소를
  아는 사람이면 누구나 호출할 수 있다 — 배경은 [`limitations.md`](./limitations.md).

## CD(자동 배포)에 필요한 1회 설정

`.github/workflows/deploy-gcp.yml`은 `main`의 CI가 성공하고 그 커밋이 서버 동작에 영향을 주는
변경을 담고 있을 때 `scripts/gcp_deploy.sh`를 그대로 재사용해 재배포한다(트리거 판정 방식은
[`ci-cd.md`](./ci-cd.md)). 그러려면 GCP 콘솔/`gcloud`에서 아래가 한 번 설정돼 있어야 한다 —
계정 생성·브라우저 인증이 섞여 있어 에이전트가 대신 할 수 없다. 설정이 끝났는지는 GitHub Actions
탭의 `Deploy API server to GCP` 워크플로 실행 결과로 확인한다(설정 전에는 인증 단계에서 실패한다).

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
   - `INFISICAL_PROJECT_ID` · `INFISICAL_CLIENT_ID` · `INFISICAL_CLIENT_SECRET`: 비밀값 저장소
     접속용 **부트스트랩 자격증명 셋**

   **접속 문자열과 API 키는 여기 등록하지 않는다** — 그 값들은 Infisical에 있고, 배포가 거기서
   받아 간다. 왜 두 곳에 두지 않는지는 [`secrets-and-config.md`](./secrets-and-config.md)가
   소유한다. 어떤 키를 Infisical에 넣어야 하는지도 같은 문서에 있다.

새 환경변수를 배포 서버에 도달시키려면 **Infisical의 `prod`에 넣으면 된다** — 워크플로를
고치지 않아도 배포가 그 값을 함께 받아 간다. 넣는 것을 잊으면 CI의 정합 검사가 잡는다.

관계형 저장소를 처음 붙일 때만 사람이 한 번 할 일이 있다: 테이블을 만드는 마이그레이션은 배포가
자동으로 돌리지 않으므로 `python -m alembic upgrade head`를 한 번 직접 돌려야 한다.
