# 서버 구조·배포·RAG 디스크 운영

> 버전: 2.24 · 최종 갱신: 2026-12-22
> 역할/범위: 메인·RAG 서버의 역할과 호출 경로, 통합 판단, GCP 배포, 디스크 보존 정책과
> 자동 정리 운영을 소유한다. 사고 원인·해결 수치·설치 검증은 [배포 이력](../logs/deployment-gcp.md)에,
> 검색 알고리즘은 [AI 검색](./ai-search.md)에 둔다. 수집 예약은 **오케스트레이터가 소유한다**([Airflow 운영](./airflow-operations.md)) — OS cron([안내](../cron/README.md))은 되돌릴 때만 쓴다.

## 이 문서에서 확인할 내용

| 질문 | 확인 위치 |
|---|---|
| 프론트가 어느 서버를 호출하는가? | 아래 서버 역할과 호출 경로 |
| 메인과 RAG는 어떻게 데이터를 연동하는가? | 아래 공유 원장과 증분 색인 |
| 두 서버를 합칠 수 있는가? | 아래 서버 통합 판단 |
| 디스크가 왜 찼고 어떻게 해결했는가? | [원인·조치·결과 요약](../logs/deployment-gcp.md#2026-10-27--v20-서버-구조와-디스크-해결-결과-통합-정리) |
| 무엇을 얼마나 보존하는가? | 이 문서의 RAG 로그와 이미지 보관 정책·최종 보존 기준 |
| 자동 정리가 실제 설치됐는가? | 이 문서의 자동 정리 적용 상태와 확인 방법 |

## 서버 역할과 호출 경로

프론트의 Next.js 서버 프록시는 일반 공고 조회와 AI 검색을 각각 다른 API로 전달한다.
AI 검색은 메인 API를 경유하지 않는다. 브라우저에는 RAG 서비스 인증 토큰을 전달하지 않는다.

```mermaid
flowchart TD
  Browser[사용자 브라우저] --> Front[Next.js 서버 프록시]
  Front -->|일반 공고 조회| Main[메인 API]
  Front -->|AI 검색 · HTTPS · 서버 토큰| Proxy[RAG nginx]
  Proxy --> Rag[RAG API]
  Crawl[수집 회차 컨테이너<br/>오케스트레이터가 깨운다] -->|공고·변경 기록 저장| Mongo[(운영 MongoDB Atlas)]
  Main --> Mongo
  Main --> Cache[(Redis)]
  Air -->|색인 검증 성공 후| Warm[메인 VM 캐시 갱신] --> Cache
  Rag -->|공고·원문 조회| Mongo
  Rag --> Vector[(RAG PostgreSQL · pgvector)]
  Rag --> AI[Gemini API]
  Rag --> Trace[(로컬 MongoDB · 검색 진단 기록)]
  Worker[RAG 증분 워커] -->|변경 기록 조회| Mongo
  Worker -->|임베딩 요청| AI
  Worker -->|벡터·진행 상태 저장| Vector
  Air[오케스트레이터 VM] -->|SSH로 컨테이너 기동| Crawl
  Air -->|SSH로 컨테이너 기동| Worker
```

**오케스트레이터는 일을 하지 않는다.** 일정을 정하고 다른 기계에 시키기만 한다 — 실제 일은 그
기계의 컨테이너 안에서 돈다. 그렇게 가른 이유와 그 기계의 운영은
[Airflow 운영](./airflow-operations.md)이 소유한다.

| 구성 | 역할 | 통신 방식 |
|---|---|---|
| 브라우저 → Next.js | AI 검색 요청을 `/api/ai/search`로 전달 | 같은 프론트 출처의 HTTP 요청 |
| Next.js → RAG | 서버 설정 `RAG_API_URL`의 고정 IP HTTPS 주소로 `/ai/search` 호출 | `RAG_API_TOKEN`을 Bearer 인증으로 첨부 |
| RAG nginx → API | 인증된 요청을 loopback API로 전달 | 내부 HTTP, 인증·포트 제한은 아래 HTTPS 절 |
| Next.js → 메인 API | 일반 공고 목록·상세 조회 | AI 검색과 별도 일반 API 설정 사용 |
| 메인 수집 → 운영 원장 | 원본·공고·검색 변경 기록 저장 | MongoDB 연결 |
| RAG API·워커 → 운영 원장 | 검색 근거와 변경 기록 조회 | API 서버와 **같은 계정**(쓰기 가능). 코드는 읽기만 한다 |
| RAG API → 로컬 MongoDB | 요청·메시지별 내부 진단 기록 | 별도 쓰기 연결 |
| RAG API·워커 → 검색 DB | 벡터 검색·색인·작업 상태 저장 | PostgreSQL 연결 |
| 오케스트레이터 → 두 기계 | 정해진 시각에 컨테이너를 띄우고 끝날 때까지 지켜본다 | SSH(전용 연산자) |

**원장 계정을 두 기계로 가르지 않는다.** 둘이 비밀값 저장소의 같은 키(`MONGODB_URI`)를 읽으므로,
가르려면 같은 이름이 기계마다 다른 값을 가져야 한다 — 그 상태는 저장소에서 섞인다. 게다가 다음
기획에서 agent가 원장에 쓰는 작업이 예정되어 있어, 그때 다시 합쳐야 한다. 대가는 **이 기계가
필요보다 넓은 권한을 먼저 갖는다**는 것이다(침해 시 원장이 쓰기까지 노출된다). 쓰기 작업이
예정에서 빠지면 읽기 전용 계정으로 되돌리는 쪽이 맞다.

메인 VM의 사양·주소는 아래 운영 서버 정보, RAG VM의 사양·주소·포트는 별도 RAG 파일럿과
고정 IP HTTPS 절을 따른다. 로컬 MongoDB는 운영 Atlas와 별개이며 검색 진단 기록을 저장한다. 보존 기준은 아래 정책을 따른다.

RAG PostgreSQL은 메모리 상한 512MB·공유 버퍼 128MB이며, `pg_prewarm` 자동 복원을
활성화한다. 배포는 기존 볼륨을 보존한 채 PostgreSQL 선언을 적용하고 준비 상태를 최대 60초
기다린다. 설정이 바뀐 배포에서는 DB 컨테이너가 재시작되므로 그동안 검색이 일시 실패할 수 있다.

RAG 배포는 API 교체 전에 `scripts/build_vector_index.py --prepare-only`로 검색 스키마를
멱등 적용하고 세대의 모델·차원·청킹 전략과 저장된 벡터 차원을 확인한 뒤 활성 인덱스를 미리 읽는다. 빈 세대나 불일치·
DB 오류는 새 API 기동을 막고 이미지 태그를 복구한다. 벡터 검색이 비활성이면 이 검사를
생략한다. 이 절차는 임베딩 생성·전수 재색인·HNSW 인덱스 빌드를 수행하지 않는다.

### 공유 원장과 증분 색인

메인이 수집 후 RAG API에 HTTP 알림을 보내는 구조가 아니다. 원장에 기록된 변경을
RAG 워커가 읽어 검색 DB에 반영한다. 워커의 조회 주기·사용량·잠금과 실제 실행 명령은
이 문서의 크롤링 연동 증분 색인 운영 절, 큐·재시도 계약은 [AI 검색](./ai-search.md)을 따른다.
따라서 공고 저장 직후 검색 색인 반영까지는 워커 처리 지연이 있을 수 있다.

### 서버 통합 판단

두 서버는 같은 저장소·이미지 기반이므로 **VM 한 대로 통합할 수 있다**. 운영 원장도 이미
공유한다. 먼저 별도 컨테이너를 유지한 채 호스트를 합치는 방식이 API 프로세스까지 합치는
방식보다 DB 권한·메모리 제한·배포 경계를 유지하기 쉽다.

| 통합 방식 | 판단 | 이유·필요 조건 |
|---|---|---|
| 현재 메인 VM에 전부 배치 | 사양 유지 상태에서는 권장하지 않음 | RAM 1GB에서 수집·AI 검색·색인·검색 DB가 경쟁. 기존 수집 메모리 부족 이력이 있음 |
| RAG급 VM 한 대에 컨테이너 분리 | 가능, 부하 검증 필요 | 수집·색인·동시 검색의 최대 부하와 빌드 중 디스크 여유를 함께 검증 |
| 메인·RAG API를 한 프로세스로 통합 | 가능, 별도 설계 필요 | 읽기/쓰기 DB 권한, AI 설정·요청 제한·장애 영향을 재설계 |

통합하면 호스트 관리가 줄지만 한 호스트 장애가 일반 조회와 AI 검색 모두에 영향을 준다.
평상시 메모리 여유는 최대 부하 수용 능력의 증거가 아니다. 통합 자체로 이미지·로그 증가가
해결되지는 않으므로 아래 보존 정책은 통합 후에도 필요하다. 실제 이전은 수행하지 않았다.

## 왜 이 조합인가 (GCP Compute Engine e2-small)

- **컴퓨트 = GCP Compute Engine e2-small.** 처음에는 Always Free인 e2-micro(1GB)였고,
  2026-11-08에 올렸다. 올린 이유는 산수다 — 호스트(Debian + dockerd) 약 250MB + API 300MB +
  수집 400MB가 이미 1GB를 채우는데, 같은 기계에 평가 작업대 컨테이너가 하나 더 올라간다
  ([작업대 계획](./evaluation-workbench-plan.md)). e2-small(2GB)에서 그 합이 약 800MB를 남긴다.
  **이제 과금된다** — 무료 티어를 벗어나는 것이 그 대가다.
  메모리 상한은 그대로 둔다. 상한 없이 돌리다 수집이 VM 전체 메모리를 먹고 호스트가 멈춘 사고가
  실제로 있었다([`../cron/README.md`](../cron/README.md) "사고 이력"). 그래서 API 컨테이너와 수집
  컨테이너 양쪽에 상한을 걸고, 수집은 소스마다 컨테이너를 끊어 돌린다.

  **머신 타입을 바꾸는 절차**(정지가 따른다. 수집 회차가 UTC 03:00·09:00이므로 그 시각을 피하고,
  도는 회차가 없는 것을 먼저 확인한다):

  ```bash
  gcloud compute instances stop             taco-crawling-vm --zone=us-central1-a
  gcloud compute instances set-machine-type taco-crawling-vm --zone=us-central1-a --machine-type=e2-small
  gcloud compute instances start            taco-crawling-vm --zone=us-central1-a
  ```

  외부 주소는 고정 IP(`taco-crawling-static-ip`)라 정지해도 유지된다 — 이름과 인증서가 깨지지
  않는다. 올린 뒤 `free -m`(총 2GB), `docker ps`(컨테이너 복귀), `/health` 200,
  `systemctl is-active nginx api-cert-renew.timer`, `df -h /`를 확인한다.
- **스케줄링 = 오케스트레이터.** 수집을 깨우는 것은 전용 기계의 Airflow이고, 수집 컨테이너는 이 기계에서
  돈다([Airflow 운영](./airflow-operations.md)). OS cron은 되돌릴 때만 쓴다(`cron/README.md`).
- **MongoDB는 Atlas 무료 클러스터(M0)를 쓴다** — 컴퓨트를 어디에 두는지와 무관한 결정
  (`secrets-and-config.md` "팀 공유 MongoDB" 절).

배포된 API의 **운영자용 엔드포인트가 보호되지 않는** 점(인증 코드는 있으나 기능 스위치가 꺼져 있다)은 이 배포 구성이 아니라 저장소 차원의
제약이다 — [`limitations.md`](./limitations.md)가 소유한다.

이 조합을 고르기까지 검토한 다른 후보와 그 결과는
[`../logs/deployment-gcp.md`](../logs/deployment-gcp.md)에 있다.

## 역할 분담 — 사람이 직접 할 일 vs 에이전트가 대신 할 일

계정 생성·결제 정보 입력·브라우저 로그인은 AI 에이전트가 대신 할 수 없다(정책상 금지 — 과금 없는
무료 티어여도 마찬가지). 반면 **`gcloud auth login`으로 로컬 CLI가 한 번 인증되고 나면, 그 뒤의
VM 생성·방화벽 설정·배포는 전부 에이전트가 `gcloud` CLI로 직접 실행할 수 있다.**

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
e2-small VM 생성(Docker 자동 설치) → 저장소 파일 전송 → 이미지 빌드·컨테이너 실행)를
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
| VM 이름 / zone / 머신 타입 | `taco-crawling-vm` / `us-central1-a` / `e2-small` (`scripts/gcp_deploy.sh`) |
| OS / 타임존 | Debian 12 기본 이미지 / **UTC**(Asia/Seoul 아님 — 크론 시각 계산은 [`../cron/README.md`](../cron/README.md)) |
| 공개 캐시 | `taco-redis`는 호스트 포트를 열지 않는다. API와 갱신 컨테이너가 `taco-cache` 네트워크에서 접근한다. API 배포를 먼저 마친 뒤 갱신 DAG를 배포한다. |
| 컨테이너 이름 | `taco-api`(운영 API, 8000), `taco-workbench`(평가 작업대, 8002 — **loopback에만** 묶이고 앞단이 `/workbench/`를 넘긴다) |
| API 베이스 URL | `https://integrated-info.kro.kr` |
| 이름의 출처 | 무료 하위 도메인 서비스 |
| 기존 포트 주소 | `34.59.75.165:8000` — 아직 열려 있다(아무도 버리지 않았다) |

**이 문서의 표가 API 베이스 URL의 단일 출처다** — 다른 문서는 여기를 가리키기만 한다.
컨테이너의 이름·포트·메모리 상한·공개 경로는 `src/shared/config/containers.py`가 소유하고,
배포 스크립트·배포 검증·상시 검증·앞단 설정이 **그 목록을 순회**한다(어긋나면 시험이 잡는다).

#### 앞단(nginx) 설정을 기계에 반영하는 법

저장소의 `deploy/api-https/api.conf.template`을 고쳤다면 **기계에 설치해야** 바뀐다. reload만으로는
아무 일도 일어나지 않는다 — reload는 이미 설치된 파일을 다시 읽을 뿐이다.

```bash
# 기계에서 (gcloud compute ssh taco-crawling-vm --zone=us-central1-a)
cd ~/crawling/releases/<리비전>
sudo bash scripts/apply_api_nginx.sh integrated-info.kro.kr           # 바뀔 차이만 보여 준다
sudo bash scripts/apply_api_nginx.sh integrated-info.kro.kr --apply   # 설치 + 문법 검사 + reload
```

`setup_api_https.sh`를 다시 돌리지 않는다 — 그 스크립트는 **인증서를 다시 받으려 하고**, 쓰는
이름의 발급 한도를 모르는 사용자들과 나눠 쓴다([제약](./limitations.md)). 위 스크립트는 설정만
건드리고 인증서에는 손대지 않는다. 설치 전 사본을 남기고, 문법 검사에 실패하면 되돌린다.

**배포가 이 일을 대신하지 않는다.** 매 배포마다 앞단을 덮어쓰면 사람이 장애 대응으로 기계에서
급히 고친 것이 말없이 날아가기 때문이다. 그래서 사람이 의도를 갖고 부르는 자리로 둔다 — 대신
무엇을 바꿀지 먼저 보여 준다.

**두 주소가 함께 산다.** 이름으로 `GET /health`가 200으로 답하고, 그 이름에 평문 HTTP로 오는
요청은 301로 HTTPS로 돌아간다. 포트를 든 기존 주소도 그대로 열려 있다 — 아직 그것을 쓰는 쪽이
있을 수 있어 닫지 않았다.

**설정 기본값·SDK 기본 주소·상시 검증은 이름 쪽을 쓴다.** 그래야 상시 검증이 인증서 만료를 볼
수 있다(평문 주소로는 볼 인증서가 없다). 그 자리들이 전부 같은 값을 드는지는
`scripts/checks/server_address.py`가 보고, 어딘가 숫자 주소가 남아 있으면 **낡은 주소**로 잡는다.

**이 주소는 고정이다**(예약 이름 `taco-crawling-static-ip`). 쓰고 있던 임시 주소를 **같은
값으로** 예약했으므로 이 주소를 든 자리를 하나도 고치지 않았다. 그래서 VM을 정지했다 켜도 바뀌지
않는다 — 전에는 바뀌었고, 그때마다 같은 주소를 든 자리를 전부 찾아 고쳐야 했다.

고정으로 바꾼 이유는 비용이 아니라 **이름을 붙일 수 있어야 하기 때문**이다. 도메인의 A 레코드는
한 주소를 가리키고, 그 주소가 바뀌면 이름이 엉뚱한 기계를 가리킨다. 그 이름이 브라우저 로그인
경로를 제공자 콘솔에 등록할 수 있게 하는 전제다([계정·인증·인가](./accounts-and-auth.md)).

주소를 든 자리가 **전부 같은 값인가**는 여전히 `scripts/checks/server_address.py`가 소유하고 CI가
검사한다. 고정이 됐어도 그 검사를 지우지 않는다 — 이름으로 옮기는 날 같은 종류의 어긋남이 다시
생긴다. 그 자리 중 가장 늦게 드러나는 것은 패키지로 배포되는 SDK의 기본 주소다(FE가 설치한 뒤에
알게 된다).

### 이름과 HTTPS

이름과 인증서가 붙어 있다. 붙이거나 다시 붙이는 것은 **한 명령**이다.

```bash
# 1) 도메인 관리 화면에서 A 레코드를 위 표의 주소로 맞춘다.
# 2) 그다음:
./scripts/gcp_enable_api_https.sh <PROJECT_ID> <도메인>
```

그 스크립트가 하는 일: 80·443을 열고(태그를 **더한다** — 덮어쓰면 지금 쓰는 8000이 끊긴다),
설정과 설치 스크립트를 기계에 보내고, 기계 안에서 `scripts/setup_api_https.sh`를 돌린다. 이름이
이 기계를 가리키지 않으면 **인증서를 받기 전에 멈춘다** — 그 실패는 발급 시도 횟수를 깎으므로
몇 번 반복하면 그 이름으로 한동안 받을 수 없다.

어느 인증 기관에 받을지는 `ACME` 환경값이 고른다(`letsencrypt`가 기본, 그 밖에 `gts`·`zerossl`·
`eab`). 선택지별로 자격증명을 어디서 얻는지는 그 스크립트의 머리말이 소유한다.

| 항목 | 값 |
|---|---|
| 인증 기관 | Let's Encrypt가 **아니다** — 사람이 받아 온 계정 자격증명(EAB)으로 다른 기관에서 받았다 |
| 인증서 만료 | 2027-01-28 (수명 90일) |
| 자동 갱신 | `api-cert-renew.timer` active. 갱신에 그 자격증명이 다시 필요하지 않다 — 기관과 계정이 기계에 기록된다 |

**기본 기관을 쓰지 않는 이유**: Let's Encrypt의 한도("등록 도메인당 주당 50장")는 등록 도메인
단위로 매겨지고, 이 이름의 등록 도메인은 **공용 하위 도메인 서비스**다. 즉 그 한도를 모르는
사용자들과 나눠 쓰며, 재시도 창이 세 번 밀렸다(08:18 → 11:45 → 14:33 UTC). 그 한도는 **갱신
때도 같이 적용**되므로 기다려 받더라도 90일 뒤 같은 자리에 선다.

그 앞단은 **질의 문자열을 기록하지 않는다.** 로그인 콜백은 일회용 코드를 주소에 담아 돌아오므로,
평범한 접근 로그 형식을 쓰면 그 코드가 디스크에 남는다.

이름이 붙은 뒤에 넣을 인증 설정값은 [계정·인증·인가](./accounts-and-auth.md)가 소유한다.

### 오케스트레이터 기계

| 항목 | 값 |
|---|---|
| VM 이름 / zone / 머신 타입 | `taco-airflow-vm` / `us-central1-a` / `e2-small` (`scripts/gcp_deploy_airflow.sh`) |
| 화면 | `http://136.115.245.73:8080` |
| 컨테이너 이름 | `taco-airflow` |
| DAG | 저장소의 `dags/`가 전부 등록된다. **어느 DAG가 깨어 있는지는** [Airflow 운영](./airflow-operations.md)의 "깨어 있는 DAG"가 소유한다 |

**그 기계의 환경값은 배포가 비밀값 저장소에서 받아 넣는다.** `scripts/gcp_deploy_airflow.sh`가
`scripts/render_orchestrator_env.sh`로 환경파일을 만들어 권한 600으로 기계에 두고, 컨테이너는
그것을 읽는다. 이름은 손으로 다시 적지 않고 `scripts/orchestrator_env_names.py`가 `dags/_config.py`에서
뽑는다 — 값을 저장소에 넣어도 그 기계에 도달하지 않는 상태를 만들지 않기 위함이다. 어느 이름이
무엇을 바꾸는지의 표는 [Airflow 운영](./airflow-operations.md)이 소유한다.

주소가 **고정이 아니다.** 이 기계는 사람이 화면을 볼 때만 바깥에서 접근하므로, 바뀌면 그때
`gcloud compute instances list`로 다시 보면 된다 — 어느 설정도 이 주소를 들고 있지 않다. 들고
있다면 그것이 결함이다.

#### 같은 기계의 n8n

| 항목 | 값 |
|---|---|
| 화면 | 같은 기계의 `5678` 포트 |
| 컨테이너 / 판본 | `taco-n8n` / `n8nio/n8n:1.70.1` (`scripts/setup_n8n.sh`) |
| 워크플로가 남는 자리 | 그 기계의 `/opt/taco-n8n` 볼륨 — 컨테이너를 다시 띄워도 살아남는다 |
| 울타리 | **n8n 자기 로그인뿐이다**(평문 HTTP, 바깥에 열려 있다) |
| 들고 있는 열쇠 | 수집 기계로 가는 전용 ssh 열쇠(`/opt/taco-n8n/keys`) — 그 열쇠로는 **발행 wrapper 하나만** 돌 수 있다(강제 명령) |
| 워크플로의 소스 | 저장소 `deploy/n8n/` — 배포가 넣는다([`deploy/n8n/README.md`](../deploy/n8n/README.md)) |
| 실행 상한 | 30분(`EXECUTIONS_TIMEOUT=1800`), 상한의 상한 1시간. **n8n 기본값은 무제한**이라 적어 둔다 |
| 실행 기록 보관 | 30일 — 숫자의 소유자는 [실행 로그 보관 정책](./error-handling-and-logging.md) |
| 실패 알림 | **없다 — 사람이 엮어야 한다**(아래) |

**마케팅 회차를 n8n이 돌린다.** Airflow가 수집을 마치고 웹훅을 한 번 깨우면, n8n이 수집 기계에
ssh로 들어가 회차 컨테이너를 띄우고 실패하면 다시 돌린다(3번까지). 올리는 논리·키·월 상한은
그대로 저장소 코드와 비밀값 저장소에 있다 — 그 경계는
[`marketing/README.md`](../marketing/README.md)와 [자동 마케팅](./marketing-automation.md)이
소유한다.

**도커 소켓을 주지 않는다.** 이 화면은 평문 HTTP로 바깥에 열려 있고 울타리가 자기 로그인뿐이므로,
소켓을 주면 n8n이 뚫리는 날 이 기계의 모든 컨테이너가 함께 넘어간다. 대신 수집 기계의
`authorized_keys`에 **강제 명령**을 걸어 그 열쇠의 권한을 발행 하나로 좁혔다. 엮는 일은
`scripts/wire_n8n.sh`가 한 번에 하고, 비밀열쇠는 **그 기계를 떠나지 않는다**(공개열쇠만 나간다).

**워크플로를 하나라도 만들려면 오류 워크플로가 먼저다.** n8n 워크플로의 실패는 이 저장소의
실패 알림(`FAILURE_WEBHOOK_URL`)으로 **가지 않는다** — n8n은 워크플로마다 Settings → Error
Workflow에 오류 워크플로를 지정해야 하고, 지정하지 않은 워크플로의 실패는 **아무에게도 가지
않는다.** 그래서 순서는 ① 그 웹훅으로 보내는 오류 워크플로를 하나 만들고 ② 새 워크플로마다
그것을 지정하는 것이다. 이 순서는 코드로 강제할 수 없다(화면에서 하는 일이다) — 지금 할 수
있는 것은 적어 두는 것이고, 그래서 여기 적는다.

**소유자 계정이 먼저다.** n8n은 소유자가 없는 동안 **첫 방문자를 소유자로 받아들이고**, 그
사람은 거기 저장된 자격증명을 함께 가져간다. 포트를 먼저 열고 계정을 나중에 만드는 순서는
그 자체로 사고다. 설치 스크립트는 계정을 만들지 않고(사람의 비밀번호다) 소유자가 없으면
끝에서 소리내어 알린다.

바깥에 연 이유와 그 대가, `N8N_SECURE_COOKIE`를 끈 이유와 인증서를 붙이는 날 되돌리는 방법은
그 스크립트 머리말이 소유한다.

이 기계를 만드는 과정에서 **배포 스크립트의 결함 넷**이 드러났다(Docker 설치 실패를 성공으로
넘긴 것, 고정 시간 대기, 상태 폴더 권한, 고정해 둔 제공자 판본이 설치되지 않은 것). 전부 고쳤고,
마지막 것은 어긋나면 배포가 멈추도록 했다. 그 사실을 여기 적는 이유: **클라우드에 올려 보지
않으면 넷 다 보이지 않았다** — 리허설은 스크립트의 논리만 본다.

## 동작 확인

배포 직후 확인하는 것(아래 `<BASE_URL>`은 위 표의 값):

- `curl <BASE_URL>/health` → `{"status": "ok"}`류 응답 확인.
- 브라우저로 `<BASE_URL>/docs` 접속 → Swagger UI로 전체 API 확인.
- VM에 SSH로 접속해 `crontab -l`에 수집 줄이 **없는지**, `docker ps`로 `taco-api` 컨테이너가 떠 있는지
  확인한다(`gcloud compute ssh taco-crawling-vm --zone=us-central1-a`).

배포된 서버가 계속 살아 있고 실제로 수집하고 있는지는 `.github/workflows/server-verify.yml`이 매일
자동으로 확인한다([`ci-cd.md`](./ci-cd.md)).

## 팀원에게 공유할 내용

- **API 베이스 URL / Swagger UI**: 위 표의 주소와 그 `/docs` 경로. 로그인 없이 바로 보이고 거기서
  직접 요청도 날려볼 수 있다.
- **데이터 조회**: `GET /activities`(통합 스키마), `GET /raw/{source}`(소스별 원본).
- **수동 재크롤링**: `POST /crawl-jobs`에 `{"source": "linkareer"}`(특정 소스) 또는 `{}`(전체
  소스)를 보내면 202와 함께 `job_id`가 오고, `GET /crawl-jobs/{job_id}`로 진행 상태를 본다
  ([`collector-integration.md`](./collector-integration.md) §7). 정기 수집은 오케스트레이터(Airflow)가 깨운다. 되돌릴 때 쓰는 `cron/crontab.example`의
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

1. **서비스 계정 생성**: 역할은 `Compute Instance Admin (v1)` + `Service Account User` 부여.
2. **OS Login 권한 추가**: 같은 서비스 계정에 `Compute OS Login` 역할(`roles/compute.osAdminLogin`)도
   추가 — GitHub Actions가 VM에 SSH로 접속하려면 필요하다.
3. **VM에 OS Login 활성화**(최초 1회):
   ```bash
   gcloud compute instances add-metadata taco-crawling-vm --zone=us-central1-a \
     --metadata enable-oslogin=TRUE
   ```
4. **키 없는 인증 설정**: 서비스 계정 키를 **발급하지 않는다.** 대신 GitHub이 실행마다
   서명하는 짧은 수명의 토큰을 GCP가 그 서비스 계정으로 바꿔 주게 한다. 자리 하나(풀과
   OIDC 공급자)를 만들고, 그 공급자가 **이 저장소만** 믿도록 조건을 걸고, 서비스 계정에
   `roles/iam.workloadIdentityUser`를 그 저장소에만 준다.

   영구 키를 두지 않는 이유 둘이다. 첫째, 새어 나갈 키가 없다. 둘째, 조직 정책이 키 발급을
   막고 있을 수 있다(`constraints/iam.disableServiceAccountKeyCreation`) — 그 정책을 끄는
   것보다 이쪽이 싸고 안전하다.
5. **GitHub Secrets 등록**(저장소 Settings → Secrets and variables → Actions):
   - `GCP_WIF_PROVIDER`: 위에서 만든 OIDC 공급자의 전체 경로
   - `GCP_SA_EMAIL`: 그 서비스 계정의 주소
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

### 이미 선언된 키의 **값만** 바꿨을 때 — 배포하지 않는다

키 이름이 이미 `.env.example`에 있고 Infisical의 값만 넣거나 바꾼 경우(새 토큰을 받았을 때가
대부분이다), 코드는 그대로이므로 배포할 것이 없다. 그런데 값이 기계에 닿는 걸음은 **배포 때만**
일어났다 — 그래서 "비밀값 저장소에 넣으면 켜진다"가 사실이 아니었고, 켜려고 의미 없는 커밋으로
배포를 한 번 돌리는 일이 생겼다.

`Refresh machine secrets` 워크플로(`.github/workflows/secrets-refresh.yml`)가 그 걸음만 한다.

- **손으로**: Actions에서 그 워크플로를 실행한다(`gh workflow run secrets-refresh.yml`).
- **저절로**: 매일 KST 18:15에 돈다. 키를 넣고 잊어도 하루 안에 닿는다.

하는 일은 환경파일 교체 하나다. 이미지도, 코드도, 컨테이너도 건드리지 않는다. 그래서 **회차
컨테이너**(수집·마케팅·판정)는 다음 회차부터 새 값으로 뜨고, **상시 컨테이너**(API·워크벤치)는
재시작 전까지 옛 값을 들고 있다 — 상시 쪽 값을 바꿨다면 배포가 필요하다. 끝나면 실행 요약에
`report_marketing_ready`의 출력이 붙어, 무엇이 들어왔는지 값 없이 확인할 수 있다.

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

### 배포가 기록하는 것 — 무엇이 도는가

메인 VM의 운영 API는 기동 후 health를 최대 30회 확인한다. 요청마다 5초로 제한하고 실패하면 3초 기다린다. 최종 확인에도 실패하면 이전 이미지를 복구한다.

배포는 health가 통과한 뒤 그 기계에서 도는 **검색 조합의 지문**을 받아 `DEPLOY_VARIANT`로
출력한다. 리비전이 같아도 조합은 다를 수 있다 — 조합 이름은 이미지가 아니라 그 기계의 설정
파일에서 오기 때문이다.

`EXPECTED_SEARCH_VARIANT`를 배포 환경에 주면 **다를 때 되돌린다**(옛 이미지로 재기동). 주지
않으면 기록만 한다 — 기대를 추측해 되돌리면 멀쩡한 배포를 깨뜨린다.

조합이 조립될 수 없으면 애초에 health가 통과하지 않는다. 기동 시점 검증이 거절하기 때문이고,
그래서 설정이 깨진 배포는 **자동으로 옛 이미지로 돌아간다**(전에는 서버가 뜬 채 검색만 전부
거절됐고, 그 배포는 성공으로 남았다).

### RAG 기계의 설정을 비밀값 저장소에서 받기

이 기계의 설정 파일은 오래 **손으로** 만들어졌다. 그래서 배포가 그 파일을 건드리지 않았고,
값이 어디서 왔는지는 기계에 들어가 봐야 알 수 있었다. 이제 저장소에서 받아 올릴 수 있다.

| 무엇 | 어디 |
|---|---|
| 그 기계가 필요한 키의 선언 | `deploy/rag-gcp/env.keys`(`KEY=`는 필수, `# KEY=`는 선택) |
| 선언한 키만 환경에서 뽑는 렌더러 | `scripts/render_rag_env.sh` — **필수 키가 비어 있으면 실패한다** |
| 켜고 끄는 스위치 | 배포 환경의 `RAG_ENV_FROM_INFISICAL=true` |
| 기계에 놓이는 파일 | `.env.rag-infisical`(권한 600). 기존 두 파일 **뒤에** 지정되어 같은 키를 가린다 |

**기존 파일을 덮지 않는다.** 나중에 지정한 env 파일이 우선하므로, 올린 파일이 선언한 키만
가리고 나머지는 그대로 남는다 — 되돌리기는 그 기계에서 `.env.rag-infisical`을 지우는 일이다.

스위치가 꺼져 있으면 배포가 그 사실을 출력한다(`[rag-env] ...`). 조용히 한쪽으로 떨어지지
않게 두는 이유는, 설정이 어디서 오는지가 보이지 않으면 값을 고쳐도 왜 바뀌지 않는지 알 수
없기 때문이다.

켜기 전에 할 일은 **그 키들을 저장소에 넣는 것**뿐이다. 넣지 않고 켜면 배포가 렌더링 단계에서
멈추고 어느 키가 없는지 이름을 말한다 — 빈 값으로 멀쩡한 설정을 덮는 것보다 그쪽이 낫다.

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

온라인 원문·공고 재조회는 최대 8개씩 병렬 처리한다. 서버에 오래 놓여 있던 계정이 읽기
전용이면 API 시작의 공통 인덱스 생성 요청이 권한 오류 경고를 남기고 기동은 계속된다(그 실패를
삼키는 이유는 `src/api/main.py`의 수명 훅에 적혀 있다). 원장 쓰기 엔드포인트를
파일럿에서 사용하지 않으며 DB 권한으로도 차단된다.

전체 원장 전환 후 하이브리드 추천 3건·공고 비교 3건을 확인했다. 일반 후속 계획은 확인 질문으로
전환됐지만 대상 1·2·3번을 명시한 요청은 계획 6단계와 인용 검증을 통과했다.
실행 결과는 [검증 기록](../logs/rag-production-index-validation.json)을 본다.

### 크롤링 연동 증분 색인 운영

운영 API와 수집 이미지에 `AI_INDEX_EVENTS_ENABLED=true`를 적용했다. 수집을 깨우는 일은
오케스트레이터가 넘겨받았고 그 기계의 cron 예약은 꺼졌다([Airflow 운영](./airflow-operations.md)).
전체 재색인에는 예정 실행을 두지 않는다 — 비용이 가장 크고 되돌릴 수 없어 사람이 눌렀을 때만
돈다. 변경 기록과 재시도 방식은 [AI 검색](./ai-search.md)의 “크롤링 연동 증분 색인”을 따른다.

**변경 색인을 깨우는 것은 이제 상시 워커가 아니라 수집 회차다.** `index_changes` DAG가 수집
회차 자산을 보고 돌고(설명은 [Airflow 운영](./airflow-operations.md)), 새 임베딩 요청은 KST 하루
500개로 제한하며 상태와 재시도 정보는 PostgreSQL에 저장한다.

**배포가 `taco-rag-pilot-sync-worker-1`을 내린다**(`rm -sf`). 띄우지 않는 것만으로는 전에 띄워 둔
컨테이너가 남고, 그러면 DAG와 같은 큐를 보다가 저장소 잠금에 거절당해 **DAG 회차가 매번 실패**
한다 — 사유는 종료 코드뿐이어서 코드가 틀린 것처럼 보인다. 그래서 배포는 남아 있는 워커를
되돌림 사유로 본다.

워커로 되돌려야 하는 상황(DAG를 멈추고 즉시 색인을 재개해야 할 때)의 실행 명령은 다음과 같다.
**다음 배포가 이 컨테이너를 다시 지우므로**, 되돌림을 유지하려면 저장소 쪽도 함께 되돌린 커밋이
필요하다.

```bash
sudo docker compose --env-file .env.rag-gcp --env-file .env.rag-source-runtime --env-file .env.rag-infisical -f docker-compose.rag-gcp.yml -p taco-rag-pilot --profile sync up -d --no-deps sync-worker
```

수동 전수 색인 전에는 색인 DAG를 멈춘다(워커로 되돌려 둔 상태라면 같은 Compose 명령의
`stop sync-worker`). 전수 배치와 변경 색인은 **같은 advisory lock을 잡으므로**, 멈추지 않고 전수
배치를 돌리면 그 배치가 거절된다 — 조용히 덮어쓰지 않는다. 그래도 멈추고 돌리는 절차는 그대로다:
거절당한 배치는 "했다"고 믿기 쉽다.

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

배포 여부는 **리비전을 대조하는 컨테이너들**의 실제 실행 리비전을 기준으로 판단한다. 그 목록의
단일 출처는 `src/shared/config/containers.py`의 `revision_checked()`이고, **수와 이름을 여기 적지
않는다** — 적어 두면 컨테이너를 더하거나 뺀 날 이 문서만 늙고, 틀린 수는 아무것도 실패시키지
않는다. 상시 색인 워커는 그 목록에 없다(배포가 내리는 컨테이너다).
`scripts/should_deploy.sh`가 CI 통과 커밋까지의 누적 변경을 검사한다. 성공한 워크플로나
문서 전용 실행을 배포 기준으로 취급하지 않는다. 어느 컨테이너에라도 코드 변경이 남아 있으면
배포하고, 모두 코드가 같고 문서·SDK만 바뀌었으면 생략한다. 알 수 없는 리비전은 배포 대상으로
취급하지만 SSH 조회 실패·정지 컨테이너는 중단한다. 초기 컨테이너는 배포 스크립트로 먼저 준비한다.
더 최신 커밋이 실행 중이면 과거 CI의 배포를 생략하고, 분기된 이력은 수동 확인을 요구한다.
배포 완료 후 그 컨테이너들의 실행 상태·커밋 일치와 세 진입점(운영 API·작업대·RAG API)의 health를 확인해야 성공한다.

배포 워크플로는 CI를 통과한 head_sha를 체크아웃하고 운영 API와 검색 기계에 같은 커밋을 배포한다.
검색 기계 쪽 단계는 **남아 있는 상시 색인 워커를 함께 내린다**(`rm -sf`) — 색인을 깨우는 자리가
수집 회차에 매달린 DAG로 옮겨져, 그 워커가 남아 있으면 둘이 같은 큐를 본다. `scripts/gcp_deploy.sh`와 `scripts/gcp_deploy_rag.sh`는 git archive로 커밋 파일만
전송하고 서버의 releases/커밋 디렉토리에서 완전한 이미지를 빌드한다. 작업 폴더의 미추적 파일이나
로컬 비밀값은 배포에 포함되지 않는다. 이미지의 org.opencontainers.image.revision 라벨과 서버의
deployed-revision 파일로 실행 버전을 확인한다. health 실패 시 이전 이미지로 복구한다.

RAG 스크립트는 기존 VM·서버 설정 파일이 준비된 환경을 대상으로 하며, 비밀 설정과 데이터 볼륨을
보존한다. 생산 API 설정은 Infisical에서 받은 값을 권한 제한 임시 파일로 전송한다.
RAG 전용 설정도 **같은 저장소에서 받을 수 있다**(아래 "RAG 기계의 설정을 비밀값 저장소에서 받기").
스위치가 꺼져 있으면 서버의 기존 권한 600 파일을 그대로 쓴다.

기존 수동 패치 이미지 이름은 이력 식별용으로 보존하지만, 이후 현재 배포 버전의 기준은 커밋
라벨이다. 이 절의 작업은 구현·테스트 기준을 서술하며 실제 배포 성공 기록은 배포 로그에 남긴다.

### 수집 실행 계정과 이벤트 설정

수집 cron은 되돌릴 때 배포 계정 `runner` 한 곳에서 관리한다. 다른 사용자 계정의 과거 수집 cron이
남아 있으면 환경 파일이 다른 중복 수집이 발생하므로 새 배포 계정으로 이전할 때 함께 정리한다.
배포 워크플로가 이벤트 활성화를 명시하고 선택 설정을 서버에 전달하는 규칙은
[설정 관리](./secrets-and-config.md#배포-시-선택-설정-전달)를 따른다.
Vercel 같은 외부 클라이언트 서버는 로컬 SSH 터널에 연결할 수 없다. 외부 접근을 제공하려면
인증된 HTTPS 경로가 필요하며, 일반 API의 기능 플래그를 켜는 것으로 RAG 연결을 대신하지 않는다.


### 주소는 유동이다 — 기계가 스스로 알린다

고정 주소를 쓰지 않는다. 고정 주소는 **붙여 두기만 해도 과금되고**, 기계를 지웠다 다시 세우는
동안에도 계속 돈이 나간다. 대신 기계가 뜰 때마다 주소가 달라지므로 두 가지를 기계가 직접 한다.

| 무엇 | 어디가 하는가 |
|---|---|
| 뜰 때마다, 그리고 주소가 바뀔 때마다 **알림을 보낸다** | `scripts/report_ip.sh` — 부팅 30초 뒤 한 번, 그 뒤 5분마다 확인하고 **달라졌을 때만** 보낸다 |
| 주소가 바뀌면 **RAG 인증서를 그 주소로 다시 받는다** | `scripts/rag_on_ip_change.sh` — 위 스크립트가 주소 변경을 감지하면 부른다 |

주소는 메타데이터 서버에서 읽는다. 바깥 서비스에 물어보지 않는 이유: 그 서비스가 죽으면 알림도
함께 죽고, 그러면 **주소를 모르는데 모른다는 사실조차 모르게** 된다.

보내지 못한 회차는 **기록을 남기지 않는다.** 남기면 그 주소가 "이미 알린 것"이 되어 영영 알리지
않는다 — 웹훅 설정이 없던 두 기계에서 실제로 그렇게 조용히 빠졌다.

설치(기계마다 한 번):

```bash
sudo bash scripts/report_ip.sh install api        # 수집·API 기계
sudo bash scripts/report_ip.sh install rag        # 검색 기계
sudo bash scripts/report_ip.sh install airflow    # 오케스트레이터
sudo bash scripts/rag_on_ip_change.sh install     # 검색 기계에만 더한다
```

웹훅 주소는 기계의 `/etc/taco/report-ip.env`(없으면 `/etc/taco/collector.env`)의
`FAILURE_WEBHOOK_URL`이 소유한다 — 스크립트에 적지 않는다.

**주소가 바뀌면 사람이 해야 하는 일이 둘 남는다**: 도메인의 A 레코드를 새 주소로 바꾸는 것과,
바깥 프런트 서버의 `RAG_API_URL`을 새 주소로 바꾸는 것이다. 둘 다 이 저장소 밖이라 기계가
대신할 수 없다.

### RAG 고정 IP HTTPS

RAG VM의 외부 주소는 **유동이다**(위 절). 주소가 바뀌면 그 주소로 인증서를 다시 받는다.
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
검색 경로는 분당 10건·순간 여유 9건(첫 요청 포함 순간 10건)을 적용한다.
저장소 템플릿의 관심사 비교 경로 `/ai/interest-similarities`는 동일한 서버 토큰과 POST
제한을 사용하며 별도 분당 60건·순간 여유 29건을 적용한다. 이 경로는 API 이미지와
프록시를 모두 배포해야 활성화되며 현재 운영 반영 전이다.
nginx 제한도 JSON의 `AI_SEARCH_RATE_LIMIT`으로 응답한다. 앱은 동시 10건·분당 10건·
KST 하루 100건을 프로세스 전체에 적용한다. 사용자별 제한은 아니며 동시 10건의 운영 부하 성능을 보장하는 수치는 아니다.
사용자별 인증·분산 비용 한도는 [현재 제약](./limitations.md)을 따른다.


## 배포 이미지와 디스크 점검

일반 API VM은 과거 커밋 이미지가 쌓이면 **파일 전송 단계에서 배포가 죽는다.** 실제로 9.7G가
가득 차서 그 상태로 며칠이 지났고, 그동안 서버는 멀쩡해 보였다(옛 이미지가 계속 돌았다) —
CI도 초록이었다. 그래서 치우는 일을 사람의 점검이 아니라 **배포 스크립트가 한다.**

배포는 health 확인을 통과한 **뒤에** 커밋 해시로 태그된 이미지 중 최근 둘을 뺀 나머지를 지우고,
전송된 소스 꾸러미도 최근 셋만 남긴다. 먼저 치우면 되돌릴 이미지를 지우고 나서 실패할 수 있어
순서가 뒤바뀌면 안 된다. **이름이 붙은 태그는 건드리지 않는다** — `latest`·`previous-release`와
사람이 손으로 남긴 복구용 태그는 누군가 의도를 담아 붙인 이름이고, 자동 정리가 사람의 의도를
지워서는 안 된다. 컨테이너가 붙잡고 있는 이미지는 docker가 거절하므로 그대로 남는다.

손으로 치울 때도 같은 범위를 지킨다. 데이터 볼륨과 다른 용도의 이름 있는 이미지는 대상이
아니고, `docker image prune`에 `-a`나 볼륨 삭제를 함께 쓰지 않는다. 정리 후 실행 리비전·health·
디스크 여유를 다시 확인한다.

**목표는 80% 아래다.** 배포는 끝나고 그 기계의 디스크를 읽어서 말한다 —
80%를 넘으면 소리내어 알리고, 90%에서 멈춘다. 80%에서 멈추지 않는 이유는 고장이 수리를
막게 되기 때문이고(디스크가 81%인 날에 긴급 수정도 올라가지 못한다), 90%는 의견이 아니다:
이미지 하나가 3GB를 넘는 기계에서 그 위로는 다음 빌드가 자리를 못 찾아 어차피 실패한다.

**상시 감시(알림)는 여전히 없다** — 배포가 돌 때만 본다. 이 제약은
[제약 목록](./limitations.md)을 따른다. 그래서 배포 실패 시 워크플로 상태만으로 실제 실행
버전을 추정하지 않고 컨테이너 리비전을 확인한다.

### 무엇이 자리를 차지하는지 — 2026-12-12에 재어 본 값

오케스트레이터 기계가 84%였을 때 실제 구성은 이랬다.

| 자리 | 크기 | 줄일 수 있는가 |
|---|---|---|
| 이미지 레이어(overlay2) | 8.36GB, **고아 0개** | 아니다 — 아래 참고 |
| `/var/log/journal` | 483MB | 상한을 200MB로 내렸다 |
| `/var/log/syslog`·`user.log`(+회전분) | 310MB | **없앴다** — 같은 줄의 두 번째 사본이었다 |
| `releases/` | 41MB, 서른두 벌 | 다섯 벌만 둔다 |
| `state/`(메타데이터·로그) | 45MB | 그대로 둔다 — 지우면 DAG 이력이 사라진다 |

**`docker system df`의 RECLAIMABLE을 그대로 믿지 않는다.** 그 값은 2.33GB를 회수할 수
있다고 말했지만, 그 2.33GB는 `apache/airflow:3.3.2`이고 그 **스무 개 레이어가 빌드 결과
이미지와 전부 공유된다**(공유 20 / 기반 20 / 결과 23). 태그를 지워도 줄어드는 바이트는
없다. 기반 이미지는 오히려 **남겨 둔다** — 지우면 다음 빌드가 2.33GB를 다시 받는다.

확인하는 길: 고아 레이어를 세려면 `/var/lib/docker/image/overlay2/layerdb`의 `cache-id`·
`mount-id`를 모아 `overlay2/` 하위 이름과 견준다. **그 파일들에는 줄끝이 없다** — 파일마다
줄을 끊지 않으면 전부 한 줄로 붙어 "거의 다 고아"라는 답이 나온다(실제로 그렇게 나왔다).


### RAG 로그와 이미지 보관 정책

RAG Compose의 모든 서비스는 로그를 journald로 보내고, 보관은 저장소 공통 정책(14일·200MB)을 따른다.
데이터베이스 컨테이너처럼 배포가 다시 만들지 않는 서비스는 다음 재생성 때 적용된다
([에러 처리·로깅](./error-handling-and-logging.md) "실행 로그 보관 정책").
기존 컨테이너는 같은 이미지·설정·볼륨으로 재생성해야 적용된다. Docker 로그 파일을 직접
삭제하거나 데이터 볼륨을 제거하지 않는다.

`scripts/cleanup_rag_images.py`는 RAG 저장소의 40자리 커밋 태그와 삭제한 커밋의
라벨이 일치하는 미사용 중간 이미지를 정리한다. 최신 3개 커밋,
현재·직전 배포 별칭, 수동 이름·다른 저장소 태그가 있는 이미지, 정지 상태를 포함한 모든
컨테이너 참조는 보존한다. 전체 이미지/볼륨 prune이나 강제 이미지 삭제는 사용하지 않는다. 중간 이미지 정리는
커밋 라벨의 양성 필터를 지정한 `docker image prune`만 사용하며 `-a`는 쓰지 않는다.
기본 실행은 삭제 계획만 출력하고 `--apply`에서만 삭제한다. 매 삭제 직전 보호 대상을 다시
조회한다. 삭제할 커밋은 호스트의 `/var/lib/taco-rag-maintenance/retired-revisions.json`에
먼저 기록하여 태그 삭제 후 중단돼도 다음 실행에서 중간 이미지 정리를 재개한다.
보존된 태그·컨테이너와 같은 커밋은 중간 이미지 정리에서도 제외한다. Docker 조회, API health 또는 API·워커의 실행 이미지 일치 확인이 실패하면 중단한다.

배포 스크립트는 정상 기동 확인 후 정리를 호출한다. 호스트의 보조 타이머
`taco-rag-cleanup.timer`도 매일 KST 04:00부터 10분 이내에 같은 검사를 수행한다.
배포와 정리는 공통 파일 잠금으로 직렬화한다. 타이머 정의는 `deploy/rag-maintenance/`,
설치된 실행 파일은 `/opt/taco-rag-maintenance/cleanup_rag_images.py`에 둔다.
정리 결과·실패는 `journalctl -u taco-rag-cleanup.service`로 확인한다.

#### 최종 보존 기준과 적용 범위

아래 표가 RAG 호스트의 보존 기준이다. **자동**은 서버의 설정·타이머가 실행하며,
**수동**은 표의 조건을 확인하고 삭제 대상을 기록한 뒤 수행한다. 수동 항목은 일수가
지났다는 이유만으로 삭제하지 않는다. 배포 스크립트는 저장소의 Compose 로그 설정과 정리 서비스·타이머를 함께 설치하며,
정상 기동 후 같은 정리 서비스를 실행한다. 유지보수 서비스 파일 변경도 배포 판정 대상이다.

| 대상 | 보존·폐기 기준 | 실행 |
|---|---|---|
| Docker 표준 출력 로그 | 컨테이너당 10MB × 5개. 오래된 파일부터 크기 기준 회전 | 자동 적용 |
| 커밋 배포 이미지 | 생성 시각 기준 최신 3개 커밋, 현재·직전 별칭, 모든 컨테이너 참조를 보존. 나머지 커밋 태그 폐기 | 자동 적용 |
| 미사용 중간 이미지 | 폐기 기록의 커밋 라벨과 일치하는 dangling 이미지만 정리. 보존 커밋은 제외 | 자동 적용 |
| 수동 이름의 과거 이미지 | 운영 복구 기준은 현재·직전·최근 커밋 이미지다. 과거 시험용 이미지는 역할 종료와 대체 복구 수단을 확인하면 폐기 가능. 커밋 라벨이 없으면 고유 패치의 보관 또는 불필요 판정을 먼저 기록 | 수동, 타이머는 보존 |
| 중지된 시험 컨테이너 | 성공 종료는 결과·소스 보관 확인 후 폐기. 실패 종료는 원인·필요 로그 보관 후 폐기. 삭제 전 writable layer와 bind mount의 고유 파일을 확인. 컨테이너 삭제 후에만 해당 이미지 참조 재평가 | 수동, 타이머는 보존 |
| 배포 소스 디렉토리 | 보존 이미지의 커밋, 실행·복구 리비전, 진행 중 배포는 보존. 그 밖의 7일 지난 커밋 디렉토리는 Git 원본 확보·고유 파일 없음 확인 후 폐기. 심볼릭 링크·알 수 없는 이름·환경 파일은 제외 | 수동 |
| 패키지 다운로드 캐시 | 패키지 관리자가 실행 중이 아닐 때 재다운로드 가능한 archive만 패키지 관리자 명령으로 정리. 설치된 패키지·패키지 DB는 보존 | 수동 |
| 로컬 MongoDB | 검색 진단 기록을 저장하므로 운영 중에는 서비스·볼륨을 보존한다. 이벤트는 [검색 기록 정책](ai-search.md#채팅-오류-원인-추적)에 따라 TTL로 정리한다. 연결 이전·백업·복원 확인 없이 볼륨을 폐기하지 않는다 | 운영 사용·볼륨 보존 |
| 운영 MongoDB·pgvector·색인 상태 | 디스크 청소 대상에서 제외. 활성·복구 세대, 임베딩 캐시·변경 큐·실패 이력은 데이터 수명 정책 없이 임의 삭제하지 않음 | 보존 |
| 작업 전 DB 백업·설정 백업 | 최신 복원 검증 백업은 항상 보존. 30일 지난 중복 백업은 더 최신의 복원 검증 사본이 있을 때만 폐기. 같은 VM의 백업만으로 VM 장애 복구를 보장하지 않음 | 수동, 현재 백업 보존 |
| 정리 이력·시스템 로그 | 폐기 커밋 기록은 재개·감사를 위해 보존. systemd/nginx 로그는 기존 호스트 회전을 유지하며 컨테이너 로그 상한과 구분 | 기존 호스트 관리 |

MongoDB 볼륨 안의 `journal`은 DB 복구 데이터다. Docker 표준 출력 로그와 다르므로
오래됐다는 이유로 파일을 직접 지우지 않는다. `diagnostic.data` 역시 MongoDB가 관리하므로
호스트의 일반 로그 삭제 명령을 적용하지 않는다.

#### 수동 폐기 절차

1. 대상 이름·이미지 ID·태그·참조 컨테이너·고유 파일·용량을 읽기 전용으로 조사한다.
   Docker의 표시 크기는 공유 레이어와 단위 차이가 있으므로 확보 공간으로 단순 합산하지 않는다.
2. 현재·직전 배포 이미지와 API/워커 정상 상태를 확인한다. 백업이 필요한 데이터는 복원
   가능성을 확인한다. 수동 패치·시험 산출물의 폐기 근거는 배포 이력에 남긴다.
3. 배포/정리 공통 잠금을 획득하고 지정된 대상만 순서대로 처리한다. 정지된 시험 컨테이너를
   먼저 제거하고 이미지 참조를 다시 확인한다. 강제 이미지 삭제, 전체 system prune,
   볼륨 prune, DB journal 직접 삭제는 사용하지 않는다. 충돌·불명확한 참조는 중단 사유다.
4. 작업 후 API health, 현재·직전·최근 이미지, DB 볼륨 연결과 필요 데이터 건수, 타이머,
   `df -h /`를 확인하고 실제 확보 공간을 기록한다.

디스크 사용률 80% 이상은 원인 점검, 90% 이상은 신규 빌드 전에 여유 공간 확보 또는
디스크 확장 판단 기준으로 삼는다. 이 기준의 외부 알림·배포 자동 차단은 아직 구현하지 않았다.
용량 부족을 이유로 보존 대상이나 데이터 보호 조건을 자동 완화하지 않는다. 수동 이미지,
소스·DB·백업의 증가가 가능하므로 전체 디스크 사용량의 고정 상한을 보장하지 않는다.


### 자동 정리 적용 상태와 확인 방법

| 항목 | 상태 |
|---|---|
| RAG 컨테이너 로그 자동 회전 | 서버 적용 완료 |
| 일일 이미지·잔여 중간 이미지 정리 | 호스트 systemd 서비스·타이머 설치 및 활성화 완료 |
| 정리 스크립트 실실행 | 성공 확인. 실행 시각·종료 코드·파일 일치 검증은 배포 이력 참조 |
| CI 배포 성공 직후 정리 | 배포 파이프라인 연결. 정상 기동 후 정리 서비스 실행, 실패 시 롤백하고 정리하지 않음 |
| 일반 API VM 자동 정리·디스크 외부 알림 | 미구현, [제약 목록](./limitations.md) 참조 |

일일 정리는 Codex 채팅을 열어 두지 않아도 VM의 systemd가 실행한다. VM은 켜져 있어야 하며,
`Persistent=true`에 따라 중지 중 놓친 일정은 타이머 재활성화 후 실행 대상이 된다.
원격 배포 셸은 인자를 명시적으로 받고 배포와 정리를 공통 잠금으로 직렬화한다. 배포 검증에서는
워크플로 성공뿐 아니라 실제 실행 리비전·로그 옵션·정리 서비스 종료 코드도 확인한다.

서버 안에서 다음 명령으로 확인한다. 기본 스크립트 실행은 삭제 계획만 출력한다.

```bash
sudo systemctl is-enabled taco-rag-cleanup.timer
sudo systemctl is-active taco-rag-cleanup.timer
sudo systemctl list-timers taco-rag-cleanup.timer --no-pager
sudo systemctl show taco-rag-cleanup.service -p Result -p ExecMainStatus
sudo journalctl -u taco-rag-cleanup.service -n 50 --no-pager
sudo python3 /opt/taco-rag-maintenance/cleanup_rag_images.py
df -h /
```
