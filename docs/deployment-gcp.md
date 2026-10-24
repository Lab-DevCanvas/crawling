# 배포 — GCP Compute Engine e2-micro (Always Free VM) + OS cron

> 버전: 1.25 · 최종 갱신: 2026-10-24
> 역할/범위: API 서버(`src/api`)를 실제로(로컬이 아니라 팀원이 접속할 수 있는 공개 URL로)
> 배포하는 방법과, 매일 2회 크롤링을 어떻게 자동 실행하는지를 다룬다. 로컬 실행법은
> `README.md` "빠른 시작", 로컬에서 전체 스택을 확인하는 방법은 `docker.md`를 본다. 서버 안에서
> cron을 등록하는 상세 방법은 `cron/README.md`를 본다 — 이 문서는 "VM 자체를 어떻게 만들고 배포
> 파이프라인을 어떻게 돌리는가"를 다룬다.

## 지금 돌고 있는 구성 — 한 장

읽는 사람이 가장 먼저 묻는 것이 "지금 뭐가 어디서 도는가"인데, 그 답이 이 문서 여러 절과
`rag-overview.md`에 흩어져 있었다. 그래서 **전체를 한 장으로** 둔다. 세부는 각 절이 소유하므로
여기서는 **무엇이 어디 있고 누가 무엇을 부르는지**만 적는다.

```mermaid
graph TB
  FE["외부 프런트 서버<br/>(Vercel 등)"]

  subgraph VM1["VM ① 조회·수집 · taco-crawling-vm · e2-micro"]
    API1["API 컨테이너<br/>:8000 공개"]
    CRON["수집 cron"]
  end

  subgraph VM2["VM ② 색인·RAG · taco-rag-pilot-vm · e2-medium"]
    NGINX["nginx + certbot<br/>호스트에 직접 설치<br/>:443"]
    API2["api 컨테이너<br/>127.0.0.1:8001<br/>(같은 앱 이미지)"]
    PG[("pgvector<br/>이 VM의 디스크")]
    SW["sync-worker"]
    NGINX -->|"/ai/search 하나만"| API2
    API2 --> PG
    SW --> PG
  end

  ATLAS[("MongoDB Atlas<br/>taco_infocroll · VM 밖")]

  FE -->|"http://34.59.75.165:8000<br/>평문 · 전 경로"| API1
  FE -->|"https://136.64.15.200/ai/search<br/>HTTPS + 서버 토큰"| NGINX
  CRON --> ATLAS
  API1 --> ATLAS
  API2 --> ATLAS
  SW --> ATLAS
```

### 두 VM의 차이

| | VM ① 조회·수집 | VM ② 색인·RAG |
|---|---|---|
| 이름 | `taco-crawling-vm` | `taco-rag-pilot-vm` |
| 주소 | `34.59.75.165` — **고정이 아니다**(정지→시작하면 바뀐다) | `136.64.15.200` — **고정**(`taco-rag-static-ip`로 예약) |
| 바깥에 열린 것 | `:8000` **평문 HTTP**, API의 **전 경로** | `:443` HTTPS, **`/ai/search` 하나만**(그 외 404) |
| 앞단 | 없음 | **호스트에 직접 설치한 nginx**(컨테이너가 아니다) + certbot |
| API 컨테이너 | `-p 8000:8000` | `127.0.0.1:8001` **loopback 전용** |
| 보호 | 없다 | 서버 간 Bearer + 분당 10건(9절) |

**두 VM의 API는 같은 앱 이미지다.** 다른 것은 **노출 방식뿐이다** — VM ②의 api는 loopback이라
바깥에서 직접 부를 수 없고, nginx가 한 경로만 열어 준다.

### 프런트는 두 VM을 **둘 다** 부른다

| 부르는 것 | 어디로 | 무엇을 |
|---|---|---|
| 일반 API | VM ① (평문, 주소가 바뀜) | 공고 조회 등 전 경로 |
| AI 검색 | VM ② (고정 IP, HTTPS) | `/ai/search` 하나 |

고정 IP가 VM ②에 붙어 있고 **인증서도 그 IP로 발급**돼 있으므로, 그 VM이나 그 주소를 건드리면
**프런트의 AI 검색이 즉시 끊긴다.** 구성을 바꿀 때 가장 먼저 봐야 하는 자리다.

### 데이터가 어디에 쌓이는가 — **수집과 색인이 갈린다**

| 무엇 | 어디로 | VM 안인가 |
|---|---|---|
| 수집 결과(원본·정제) | **Atlas** `taco_infocroll` | **아니다 — 이미 VM 밖** |
| 색인 결과(벡터) | **pgvector** (`rag_pgdata` 볼륨) | **그렇다 — VM ②의 디스크** |

이 구별이 구성을 바꿀 때 전부를 정한다. 수집 데이터는 이미 밖에 있어 VM ①은 꺼도 잃을 것이
없지만, **벡터는 VM ②의 디스크에만 있다.** 그래서 색인 작업만 "돌 때 띄우는" 방식으로 바꾸려
해도 그 VM은 계속 떠 있어야 한다(이유는
[구성 선택지](./orchestration-options.md) 1절이 소유한다).

### 실측값 (2026-10-24)

구성을 바꾸는 판단의 근거가 되므로 측정한 날짜와 함께 남긴다. 값은 시간이 지나면 어긋나므로,
판단할 때는 다시 측정한다.

| VM ② 측정 | 값 | 무엇을 뜻하나 |
|---|---|---|
| 메모리 | 3908MB 중 **2905MB 여유** (컨테이너 넷 실사용 합 ~346MB) | 컨테이너를 더 올릴 여유가 있다 |
| 디스크 | 19GB 중 **1.4GB 남음(93% 사용)** | **여기가 빡빡하다** — 이미지를 더 빌드할 여유가 적다 |
| 이미지 | 37개 · 10.5GB (**활성 6개**) | 릴리스 태그가 쌓였다 — 보존 개수를 정한 곳이 없다 |
| 쓰이지 않는 것 | `mongo` 컨테이너가 떠 있으나 **api·sync-worker 둘 다 Atlas를 가리킨다** | 볼륨 482MB·메모리 102MB를 회수할 수 있다 |

측정 명령은 아래 "배포 이미지와 디스크 점검"이 소유한다.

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

배포된 API의 **운영자용 엔드포인트가 보호되지 않는** 점(인증 코드는 있으나 기능 스위치가 꺼져 있고 제공자 식별자가 주입되지 않았다)은 이 배포 구성이 아니라 저장소 차원의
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
- **주의**: 운영자용 엔드포인트가 아직 보호되지 않고(기능 스위치 꺼짐) CORS도 전체 허용이므로 URL 자체를 외부에 공개하지 않는다. 쓰기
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

새 환경변수를 배포 서버에 도달시키려면 **`.env.example`에 키를 선언하고 Infisical의 `prod`에
값을 넣으면 된다.** 배포 스크립트가 컨테이너에 넘길 키를 그 파일에서 뽑으므로 워크플로도
스크립트도 고치지 않는다. 값을 넣는 것을 잊으면 CI의 정합 검사가 잡는다.

키를 손으로 적어 두던 자리가 예전에 있었고, 그때는 비밀값 저장소에 넣어도 **서버에는 도달하지
않았다** — 그 목록에 추가하는 것을 빠뜨리면 그 기능만 조용히 꺼진 채 배포가 성공한다.

관계형 저장소를 처음 붙일 때만 사람이 한 번 할 일이 있다: 테이블을 만드는 마이그레이션은 배포가
자동으로 돌리지 않으므로 `python -m alembic upgrade head`를 한 번 직접 돌려야 한다.

## 별도 RAG 파일럿 VM

기존 조회·수집 VM과 분리된 유료 테스트 VM을 사용한다. 기존 `scripts/gcp_deploy.sh`와 CD는
기존 서버용이며, 파일럿은 `docker-compose.rag-gcp.yml`을 별도 프로젝트로 실행한다.

| 항목 | 값 |
|---|---|
| GCP 프로젝트 | `taco-infocrawling` |
| VM / zone | `taco-rag-pilot-vm` / `us-central1-a` |
| 사양 | `e2-medium`, RAM 4GB, 표준 영구 디스크 20GB, Ubuntu 24.04 |
| Compose 프로젝트 | `taco-rag-pilot` |
| 구성 | 격리 MongoDB + pgvector + API, 수동 색인 배치 |
| API 접근 | loopback 8001; 외부 검색은 고정 IP HTTPS + 서버 토큰 |
| 동작 상태 | 운영 공고 4,791건·벡터 5,483개 색인 완료, 운영 읽기 원장으로 API 전환 |

4GB 사양은 기존 1GB 서버의 API·수집과 메모리를 경쟁하지 않고 DB·API·배치를 시험하기 위한
선택이다. 기존 VM의 무료 티어와 달리 이 별도 VM은 과금 대상이다. 기본 Compute 서비스 계정을
연결하지 않으며 PostgreSQL·MongoDB 포트도 외부에 노출하지 않는다.

배포 디렉토리에 권한 600의 `.env.rag-gcp` 파일을 준비한다. 필수 값은
`GOOGLE_AI_STUDIO_API_KEY`, `RAG_POSTGRES_PASSWORD`(URL 안전한 난수),
`SEARCH_INDEX_GENERATION=real-local-v1`이다. 임베딩 모델과 차원은 **환경이 아니라 변형 선언이
소유하므로**(`pipelines/variants.toml`) 여기 적지 않는다 — 적어도 읽지 않는다. 모델을 바꾸려면
그 파일을 고치고 새 세대로 다시 색인한다. `RAG_POSTGRES_PASSWORD`는 Compose 전용 변수이고
앱 Settings 필드가 아니다. 이미지는 `.env.*`와 가상환경·개인 도구 설정을 제외한다.

```bash
sudo docker compose --env-file .env.rag-gcp -f docker-compose.rag-gcp.yml -p taco-rag-pilot up -d --build
sudo docker compose --env-file .env.rag-gcp -f docker-compose.rag-gcp.yml -p taco-rag-pilot run --rm indexer python scripts/index_ai_search.py --limit 90
```

기존 90개 표본과 104개 벡터는 별도 세대로 보존한다. 운영 원장 직접 색인 상태는 아래 절을
따른다. 변경 공고는 아래 증분 워커가 처리한다. PostgreSQL과 MongoDB는 각각 독립된 Docker named volume을 사용한다.
`down -v`는 테스트 데이터를 삭제하므로 일반 중지에는 사용하지 않는다.

로컬에서 다음 SSH 터널을 유지한다. 접속 URL은 `http://127.0.0.1:18001/docs`다.

```bash
gcloud compute ssh taco-rag-pilot-vm --project=taco-infocrawling --zone=us-central1-a -- -N -L 18001:127.0.0.1:8001
```

로컬 프론트 서버의 `RAG_API_URL`을 터널 주소로 지정하면 서버 파일럿을 테스트할 수 있다.
생성 요청에 실제 인용 ID·필수 인용·응답 길이 제약을 반영한 이미지가 배포되어 있다.
실제 공고 표본으로 GCP 추천·비교·지원 계획 3턴 검증을 통과했다. 추천 카드 3개·비교 3개·계획
6단계를 반환했고 인용 ID와 공고별 인용 소유 관계를 확인했다. 이는 특정 시나리오의 기능 검증이며
모든 질문의 성공을 보장하지 않는다. 동일 시나리오에서도 계획이 확인 질문으로 전환된 실행이 있어
대화 해석의 일관성은 추가 평가가 필요하다. 검증 결과는 [원시 기록](../logs/rag-gcp-validation.json)을 본다.
한도 초과는 질문 해석 단계에서 503, 답변 생성 단계에서는 카드만 포함한 degraded 응답으로
나타날 수 있다. VM 가동 상태와 LLM 사용 가능 상태는 별개다.
공개 노출·실서비스 전환 전에는 인증, 공유 사용량 제한, 생성 인용 검증과 검색 비교 보고서의
미해결 항목을 검증해야 한다. 테스트 VM만 중지하려면 다음 명령을 쓴다. 중지해도 디스크 등
일부 리소스 비용은 남을 수 있다.

```bash
gcloud compute instances stop taco-rag-pilot-vm --project=taco-infocrawling --zone=us-central1-a
```

### 운영 원장 연결 상태

RAG VM의 `rag_reader` 계정은 운영 `taco_infocroll` DB에 대한 `read` 역할만 갖는다.
접속정보와 실행 환경은 서버의 권한 600 설정 파일로 보관한다. 운영 관리자 계정은 이전하지 않았다.
이미지 `taco-rag-pilot:full-source`에 직접 전수 조회와 읽기 전용 원문 조회 수정이 반영되어 있다.

전수 조회 사전 점검 결과는 공개·미병합 공고 4,791건, 신규 청크 5,483개,
입력 텍스트 6,010,654 UTF-8 바이트다. 대상 세대는 `production-source-v1`이다.
사용자의 Gemini 외부 전송 승인 후 전체 임베딩을 완료했다. 25개 청크씩 요청하고
5,483개 새 벡터를 체크포인트에 저장한 뒤 재사용해 검색 세대를 완성했다. DB에서 문서 수와
청크 수, 768차원을 검증했고 테스트 API는 운영 읽기 원장과 새 세대로 전환했다.
운영 조회·수집 서버에는 아래 변경 이벤트 기록 기능을 적용했다. 실제 청구 금액은 확인하지 않았다.

`docker-compose.rag-gcp.yml`은 `MONGODB_URI`, `MONGODB_DB_NAME`, `SEARCH_INDEX_GENERATION`으로
직접 조회 원장과 세대를 선택할 수 있다. 미설정 시 기존 표본 구성을 유지한다. 색인 배치의 메모리
상한은 1GB다. 현재 원장 연결을 유지하려면 서버의 두 env 파일을 모두 지정한다.

```bash
sudo docker compose --env-file .env.rag-gcp --env-file .env.rag-source-runtime -f docker-compose.rag-gcp.yml -p taco-rag-pilot up -d --no-deps api
```

온라인 원문·공고 재조회는 최대 8개씩 병렬 처리한다. 원장 계정은 읽기 전용이므로 API 시작의
공통 인덱스 생성 요청은 권한 오류 경고를 남기고 기동은 계속된다. 원장 쓰기 엔드포인트를
파일럿에서 사용하지 않으며 DB 권한으로도 차단된다.

전체 원장 전환 후 하이브리드 추천 3건·공고 비교 3건을 확인했다. 일반 후속 계획은 확인 질문으로
전환됐지만 대상 1·2·3번을 명시한 요청은 계획 6단계와 인용 검증을 통과했다.
실행 결과는 [검증 기록](../logs/rag-production-index-validation.json)을 본다.

### 크롤링 연동 증분 색인 운영

운영 API와 수집 이미지에 `AI_INDEX_EVENTS_ENABLED=true`를 적용했다. 기존 수집 cron은 유지하며
전체 재색인 cron을 추가하지 않는다. 변경 기록과 재시도 방식은 [AI 검색](./ai-search.md)의
“크롤링 연동 증분 색인”을 따른다.

RAG VM의 `taco-rag-pilot-sync-worker-1`은 읽기 전용 원장 계정으로 변경 기록을 10초마다 확인한다.
이미지는 `taco-rag-pilot:sync`이며 `:local` 태그도 같은 이미지다. 새 임베딩 요청은 KST 하루
500개로 제한하고 상태와 재시도 정보는 PostgreSQL에 저장한다. 실행 명령은 다음과 같다.

```bash
sudo docker compose --env-file .env.rag-gcp --env-file .env.rag-source-runtime -f docker-compose.rag-gcp.yml -p taco-rag-pilot --profile sync up -d --no-deps sync-worker
```

수동 전수 색인 전에는 같은 Compose 명령의 `stop sync-worker`로 워커를 중지하고 완료 후 다시
시작한다. 전수 배치와 워커는 **같은 advisory lock을 잡으므로**, 워커를 멈추지 않고 전수 배치를 돌리면 그 배치가 거절된다 — 조용히 덮어쓰지 않는다. 그래도 멈추고 돌리는 절차는 그대로다: 거절당한 배치는 "했다"고 믿기 쉽다.

운영 API 이미지는 `taco-infocroll-api:rag-sync`이며 기본 태그에도 적용했다. 이전 컨테이너
`taco-api-before-rag-sync-20261006`와 이미지 `taco-infocroll-api:before-rag-sync`는 복구용으로
보존한다. 장애 시 새 API를 중지하고 이전 컨테이너를 시작하며, 기본 이미지 태그도 이전 이미지로
복구한다. 수집 환경의 이벤트 플래그를 끄면 이후 변경 기록이 중단되므로 재활성화 시 누락분을
수동 색인해야 한다. 워커 중지만으로는 원장의 변경 기록이 사라지지 않는다.

운영 API health 정상, 이벤트 플래그 활성화, 워커 실행 상태를 확인했다. 실제 원장 변경 기록
1건을 처리했고 기존 벡터 1개를 재사용하여 추가 임베딩 호출은 없었다.
검증 범위와 결과는 [증분 색인 검증 기록](../logs/rag-search-sync-validation.json)을 본다.

### 후속 비교·지원 계획 검증

RAG API는 `taco-rag-pilot:followup-final` 이미지로 실행한다. 단순 후속 질문 처리와 제안 날짜
검증 동작은 [AI 검색](./ai-search.md)을 따른다. 번호 지정 비교는 2건을 반환했고,
직전 공고들을 대상으로 한 지원 계획은 5단계를 반환했다. 기간으로 검증할 수 없는 날짜가
제거되어 계획 응답은 경고를 포함한 `degraded` 상태다. 계획별 인용 소유 관계를 확인했다.
[검증 기록](../logs/rag-followup-validation.json)에 자동 테스트와 실호출 범위를 남긴다.

### 검색 품질 보완 배포

RAG API 이미지는 `taco-rag-pilot:quality-question`이다. 원 질문을 포함한 관련성 판정과
지역 원문 필드·인턴 분류 연결을 적용했다. 이전 `taco-rag-pilot:followup-final` 이미지는
보존한다. 워커와 운영 수집 API는 변경하지 않았다. 동작과 제한은 [AI 검색](./ai-search.md),
실호출 결과는 [품질 진단](./rag-quality-evaluation.md)의 후속 검증을 따른다.

## 커밋 기준 배포

배포 여부는 일반 API·RAG API·색인 워커 세 컨테이너의 실제 실행 리비전을 기준으로 판단한다.
`scripts/should_deploy.sh`가 CI 통과 커밋까지의 누적 변경을 검사한다. 성공한 워크플로나
문서 전용 실행을 배포 기준으로 취급하지 않는다. 어느 컨테이너에라도 코드 변경이 남아 있으면
배포하고, 모두 코드가 같고 문서·SDK만 바뀌었으면 생략한다. 알 수 없는 리비전은 배포 대상으로
취급하지만 SSH 조회 실패·정지 컨테이너는 중단한다. 초기 컨테이너는 배포 스크립트로 먼저 준비한다.
더 최신 커밋이 실행 중이면 과거 CI의 배포를 생략하고, 분기된 이력은 수동 확인을 요구한다.
배포 완료 후 세 컨테이너의 실행 상태·커밋 일치와 두 API의 health를 확인해야 성공한다.

배포 워크플로는 CI를 통과한 head_sha를 체크아웃하고 운영 API와 RAG API·색인 워커에 같은
커밋을 배포한다. `scripts/gcp_deploy.sh`와 `scripts/gcp_deploy_rag.sh`는 git archive로 커밋 파일만
전송하고 서버의 releases/커밋 디렉토리에서 완전한 이미지를 빌드한다. 작업 폴더의 미추적 파일이나
로컬 비밀값은 배포에 포함되지 않는다. 이미지의 org.opencontainers.image.revision 라벨과 서버의
deployed-revision 파일로 실행 버전을 확인한다. health 실패 시 이전 이미지로 복구한다.

RAG 스크립트는 기존 VM·서버 설정 파일이 준비된 환경을 대상으로 하며, 비밀 설정과 데이터 볼륨을
보존한다. 생산 API 설정은 Infisical에서 받은 값을 권한 제한 임시 파일로 전송한다. RAG 전용
설정은 기존 권한 600 파일을 유지하며 그 환경의 비밀값 중앙 관리 이전은 별도 작업이다.

기존 수동 패치 이미지 이름은 이력 식별용으로 보존하지만, 이후 현재 배포 버전의 기준은 커밋
라벨이다. 이 절의 작업은 구현·테스트 기준을 서술하며 실제 배포 성공 기록은 배포 로그에 남긴다.

### 수집 실행 계정과 이벤트 설정

수집 cron은 배포 계정 `runner` 한 곳에서 관리한다. 다른 사용자 계정의 과거 수집 cron이
남아 있으면 환경 파일이 다른 중복 수집이 발생하므로 새 배포 계정으로 이전할 때 함께 정리한다.
배포 워크플로가 이벤트 활성화를 명시하고 선택 설정을 서버에 전달하는 규칙은
[설정 관리](./secrets-and-config.md#배포-시-선택-설정-전달)를 따른다.
Vercel 같은 외부 클라이언트 서버는 로컬 SSH 터널에 연결할 수 없다. 외부 접근을 제공하려면
인증된 HTTPS 경로가 필요하며, 일반 API의 기능 플래그를 켜는 것으로 RAG 연결을 대신하지 않는다.


### RAG 고정 IP HTTPS

RAG VM의 기존 외부 IP `136.64.15.200`을 `taco-rag-static-ip` 예약 주소로 고정했다.
`https://136.64.15.200/ai/search`는 nginx가 서버 간 Bearer 인증 후 loopback API로 전달한다.
도메인 없이 Let's Encrypt IP 인증서를 사용한다. 사용자 로그인 인증과는 별개다.
방화벽 `taco-rag-https`는 같은 태그가 붙은 VM에 TCP 80·443만 허용한다. 80은 ACME 검증
경로만 제공한다. 443은 인증된 POST 검색만 제공하고 docs·운영 경로는 404다. DB와 API의
컨테이너 포트를 추가 공개하지 않는다. 인증 토큰과 요청 본문은 nginx 접근 로그에 남기지 않는다.

초기 구성 또는 프록시 구성 변경은 저장소를 VM에 전달한 다음 실행한다. 일반 이미지 배포는
호스트의 nginx·인증서 설정을 유지한다. 프록시 설정 변경은 아래 명령으로 별도 적용해야 한다.

```bash
sudo bash scripts/setup_rag_https.sh 136.64.15.200
sudo /opt/taco-certbot/bin/certbot renew --cert-name rag-ip --dry-run --run-deploy-hooks --no-random-sleep-on-renew
sudo systemctl status rag-cert-renew.timer
```

구성 원본은 `deploy/rag-https/`에 있다. Certbot 5.8.0은 `/opt/taco-certbot`에 설치한다.
6일 수명의 인증서는 `rag-cert-renew.timer`가 4시간 간격(최대 10분 지연)으로 갱신 여부를
확인하고, 실제 갱신 후 nginx 설정 검사·reload를 수행한다. 실패는 systemd journal에서
확인한다. 별도 외부 장애 알림은 아직 없다.

서버 토큰은 `/etc/taco-rag/service-token`, 인증 매핑은 `/etc/taco-rag/auth-map.conf`에
root 전용 600 권한으로 저장한다. 설치 재실행은 토큰을 유지한다. 토큰을 교체할 때는 서버 파일을
교체하고 설치 명령을 다시 실행한 후 호출 측 비밀 환경변수도 갱신해야 한다.
외부 프론트 서버의 `RAG_API_URL`에는 HTTPS 기본 주소를, `RAG_API_TOKEN`에는 이 토큰을
설정하고 재배포한다. 토큰은 브라우저 환경변수에 넣지 않는다. 기존 공고 API 설정은 별도로 유지한다.
nginx는 전체 인증 요청에 분당 10건·순간 여유 9건(첫 요청 포함 순간 10건)을 적용한다.
nginx 제한도 JSON의 `AI_SEARCH_RATE_LIMIT`으로 응답한다. 앱은 동시 10건·분당 10건·
KST 하루 100건을 프로세스 전체에 적용한다. 사용자별 제한은 아니며 동시 10건의 운영 부하 성능을 보장하는 수치는 아니다.
사용자별 인증·분산 비용 한도는 [현재 제약](./limitations.md)을 따른다.


## 배포 이미지와 디스크 점검

일반 API VM은 과거 커밋 이미지와 빌드 캐시가 쌓이면 파일 전송·이미지 빌드가 실패할 수 있다.
배포 전 `df -h /`와 `docker system df`로 여유를 확인한다. 정리할 때는 현재 실행 이미지,
`latest`·`previous-release`, 최신 3개 커밋 이미지와 정지 상태를 포함한 모든 컨테이너 참조를
보존한다. 그 밖의 이 서비스 과거 커밋 태그만 `docker image rm`으로 강제 옵션 없이 정리한다.
참조가 충돌하면 중단한다. 데이터 볼륨과 이름이 있는 다른 용도 이미지는 정리 대상이 아니다.
태그가 없는 미사용 이미지 정리는 `docker image prune`으로 가능하며 `-a`나 볼륨 삭제를 함께
실행하지 않는다. 정리 후 실행 리비전·health·디스크 여유를 다시 확인한다.

자동 보관 정책·디스크 부족 알림은 아직 없다. 배포 실패 시 워크플로 상태만으로 실제 실행
버전을 추정하지 않고 컨테이너 리비전을 확인한다. 이 제약은 [제약 목록](./limitations.md)을 따른다.
