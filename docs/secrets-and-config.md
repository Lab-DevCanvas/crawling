# 설정/비밀관리 표준 — Infisical + `.env`

> 버전: 2.11 · 최종 갱신: 2026-12-27
> 역할/범위: 비밀값이 어디에 살고, 환경변수를 어디서 읽고, 로컬 개발과 배포에서 각각 어떻게 값을
> 주입하는지를 정의한다 — 이 저장소의 설정 계층에 대한 단일 진실 문서다. 실제 Settings
> 클래스 구현은 `src/shared/config/settings.py`, `.env` 파일 규칙 자체는
> `docs/coding-standards.md` §8을 승계한다.

## 원칙: 코드는 항상 "환경변수"만 안다

`Settings` 클래스(pydantic-settings) 입장에서, 값이 로컬 `.env` 파일에서 왔는지 배포 워크플로가
컨테이너에 넣어 준 것인지는 구분되지 않는다 — 둘 다 프로세스 환경변수로 보이기 때문이다. 이
원칙 덕분에 주입 경로를 바꿔도 애플리케이션 코드는 그대로다.

## 로컬 개발: `.env` / `.env.example`

- 실제 값은 저장소 루트의 `.env`(git에 올리지 않음, `.gitignore` 등록됨).
- 키 이름만 있는 템플릿은 저장소 루트의 `.env.example`(git 커밋 대상) — 새 팀원/agent가 어떤
  키가 필요한지 바로 알 수 있게 한다.
- 새 환경변수를 쓰는 코드를 추가하면 **반드시 `.env.example`에도 키 이름을 함께 추가**한다.
  `.env.example`의 키 집합은 `Settings`의 필드 집합과 1:1로 대응한다(필드명 = 키 이름 소문자).
  일반 설정값의 목록은 `.env.example`이고, 이 문서는 **발급받아야 하는 토큰과 키**만 아래
  "토큰과 키 명세"에 정리한다.

## 팀 공유 MongoDB: Atlas 무료 클러스터(M0)

로컬 `mongo` 컨테이너 대신 팀이 공유하는 MongoDB Atlas 무료 클러스터를 기본값으로 쓴다. 접속
문자열(`mongodb+srv://<user>:<password>@<cluster-host>/?appName=Cluster0`, 계정 비밀번호 포함)은
git에 올리지 않으므로 운영 담당자에게 받아 각자 로컬 `.env`의 `MONGODB_URI`에 붙여넣는다.
Atlas의 Network Access(IP 접근 허용 목록)는 전체 허용(0.0.0.0/0)으로 설정돼 있어 팀원 로컬 IP를
따로 등록할 필요가 없다 — 데모/팀 프로젝트 규모에서 편의성을 우선한 결정이며, 운영 환경으로 갈 때는
반드시 좁혀야 한다.

`mongodb+srv://` 스킴은 `dnspython` 패키지가 있어야 파싱된다(`requirements.txt`에 등록돼 있음 —
설치가 안 됐다면 `pip install -r requirements.txt`를 다시 실행).

## 환경변수를 읽는 단일 진입점 — `src/shared/config`

`src/shared/config/settings.py`의 `Settings` 클래스 하나만 환경변수를 정의한다. API 서버,
collector, 도메인 서비스 어느 계층이든 `os.environ`을 직접 읽지 않고 항상 `get_settings()`로
값을 가져온다.

```python
from src.shared.config import get_settings

settings = get_settings()  # lru_cache로 프로세스당 1회만 생성
client = MongoClient(settings.mongodb_uri)
```

`src/api`가 아니라 `src/shared`에 두는 이유: 설정은 API 서버만의 관심사가 아니다. `src/core`와
`src/collectors`도 설정값이 필요한데, 이들이 `src/api`를 import하면 api → core/collectors 방향인
계층 의존이 역전된다(계층 규칙은 [`layer-responsibilities.md`](./layer-responsibilities.md) 참고).
`src/shared`는 모든 계층이 import해도 되는 최하위 계층이므로 설정 계층을 여기에 둔다.

`Settings`는 `env_file`로 저장소 루트의 `.env`를 직접 읽으므로, collector를 단독 스크립트
(`python -m src.collectors.government_policy.bokjiro`)로 실행할 때도 `load_dotenv()` 호출이 필요 없다.
프로세스 환경변수가 `.env` 파일 값보다 우선한다.

`get_settings()`는 `lru_cache`로 싱글턴을 재사용한다 — 환경변수를 바꿔가며 검증하는 테스트는
`get_settings.cache_clear()`를 호출한다(`tests/conftest.py`가 테스트마다 자동으로 비운다).

## 비밀값의 단일 출처는 Infisical이다

**값이 사는 곳은 Infisical 한 곳이다.** 저장소 비밀값(GitHub Secrets)에는 Infisical에 접속하기
위한 **부트스트랩 자격증명 셋**과 배포에 필요한 클라우드 자격증명만 남는다.

예전에는 같은 값이 Infisical 없이 저장소 비밀값에 직접 등록돼 있었다. 그 상태를 그대로 두지 않은
이유: **같은 값이 두 곳에 살면 어긋날 수 있고, 어긋났을 때 어느 쪽이 쓰였는지 추적할 수 없다.**
한쪽만 고치고 배포하면 "고쳤는데 안 바뀌는" 현상이 생기는데, 그 원인은 로그에 드러나지 않는다.

| 어디에 | 무엇이 | 왜 거기인가 |
|---|---|---|
| Infisical | 접속 문자열·API 키 등 **실제 비밀값** | 한 곳에서 고치면 로컬·CI·서버가 함께 바뀐다 |
| GitHub Secrets | `INFISICAL_PROJECT_ID` · `INFISICAL_CLIENT_ID` · `INFISICAL_CLIENT_SECRET` | 이 셋은 Infisical에서 받을 수 없다 — 받으려면 이것이 먼저 필요하다 |
| GitHub Secrets | 배포용 클라우드 자격증명 | 비밀값 저장소와 무관한 배포 수단이다 |

**비밀값이 0개가 되지는 않는다.** 여러 개를 관리하던 것이 **자격증명 하나로 줄어드는** 것이다.
그 하나는 여전히 GitHub Secrets와 로컬 `.env`에 있어야 한다.

### 자격증명을 발급할 때 사용 횟수를 제한하지 않는다

발급 화면에는 **사용 횟수 제한**이 있다. 작게 잡으면 몇 번 쓰고 멈추는데, 그때 돌아오는 말은
"접근 거부"라서 **자격증명이 틀린 것으로 읽힌다** — 실제로 그렇게 한 번 헤맸다. CI는 푸시마다,
배포는 배포마다, 로컬 실행도 매번 한 번씩 쓰므로 제한을 두면 반드시 소진된다.

소진된 뒤에는 그 값이 아예 무효가 되므로 **새로 발급해야** 한다(횟수를 늘리는 것으로는 되살릴
수 없다). 이 실패를 만나면 `scripts/infisical.py`가 원인을 집어 알려준다 — 그 짚어 주는 문장이
없으면 자격증명 자체를 의심해 엉뚱한 곳을 고치게 된다.

### 꺼져 있어도 돌아간다

부트스트랩 자격증명 셋 중 **하나라도 비어 있으면 Infisical 경로가 꺼진 것으로 본다.** 그때는
환경변수와 `.env`의 값이 그대로 쓰인다. 이 저장소의 다른 선택 설정과 같은 규칙이다 — 주입하면
켜지고, 없으면 그 경로만 꺼진 채 나머지가 돈다.

그래서 Infisical을 쓰지 않는 사람도 `.env`만으로 지금처럼 개발할 수 있고, 포크에서 보낸 PR도
CI가 돈다(포크에는 자격증명이 전달되지 않는다).

### 로컬에서 쓰는 방법

둘 중 아무 쪽이나 쓴다. 섞어 써도 된다 — `.env`가 있으면 그 값이 쓰이고, 없는 키만 Infisical에서
받는 식이 아니라 **둘은 독립된 경로**다(아래 "어느 값이 이기는가" 참고).

```bash
# 방법 1 — Infisical CLI가 값을 환경변수로 주입해 명령을 실행한다. .env 파일이 필요 없다.
infisical login                      # 처음 한 번(사람 계정)
infisical run --env=dev -- uvicorn src.api.main:app --reload
infisical run --env=dev -- python scripts/run_collectors.py

# 방법 2 — .env에 직접 값을 둔다(지금까지의 방식, 그대로 유효하다)
cp .env.example .env                 # 그리고 값을 채운다
uvicorn src.api.main:app --reload
```

### 어느 값이 이기는가

**실행 환경의 환경변수가 `.env`보다 이긴다.** `Settings`가 그렇게 동작한다(`pydantic-settings`의
기본 우선순위). 그래서 `infisical run`으로 주입한 값은 `.env`에 같은 키가 있어도 그쪽이 쓰인다 —
"로컬 `.env`가 낡았는데 왜 서버 값으로 도나" 같은 혼동이 생기는 자리이므로 적어 둔다.

### 배포·CI에서의 흐름

1. 워크플로가 `scripts/export_infisical_env.py`로 Infisical의 `prod` 비밀값을 받아 **실행 환경에
   내보낸다.** 내보내기 전에 값을 로그에서 가리라고 먼저 지시한다 — Infisical에서 받은 값은 CI가
   등록된 비밀값으로 알지 못해 자동으로 가려지지 않는다.
2. 그다음 단계부터는 그 값이 **평범한 환경변수**다. 그래서 배포 스크립트(`scripts/gcp_deploy.sh`)는
   Infisical을 전혀 모른다 — 비밀값을 어디서 받는지가 바뀌어도 배포 절차는 그대로여야 하기 때문이다.
3. 배포 스크립트가 그 값으로 VM 위에 `.env`를 만들고, 컨테이너를 `docker run --env-file .env`로
   띄운다. 정기 수집(cron)도 같은 파일을 읽는다. 이미지 안에는 `.env`가 들어 있지 않다
   (`.dockerignore`) — 비밀값은 이미지가 아니라 실행 시점에만 존재한다.

**서버는 Infisical에 직접 접속하지 않는다.** 배포 때 받아 `.env`로 떨어뜨리는 쪽을 골랐다 —
서버가 실행마다 Infisical을 부르면 Infisical이 내려갈 때 정기 수집이 함께 멈추고, 자격증명이 VM에
상주해야 하며, 1GB 머신에 프로세스가 하나 더 붙는다. 대신 **값을 바꾸면 재배포가 한 번 필요하다.**

### 공급자 주소도 설정이 갖는다

AI 공급자 주소는 코드가 아니라 설정이 갖는다(`GOOGLE_GENERATIVE_BASE_URL`,
`GOOGLE_RANKING_BASE_URL`). 비워 두면 공급자의 공개 주소를 쓰고, 사내 프록시를 거치거나
공급자를 바꿀 때만 채운다. 두 주소는 서로 다른 서비스다 — 생성·임베딩과 재정렬은 호스트도
인증 방식도 다르다.

구현 쪽에는 주소 기본값을 두지 않는다. 두면 설정을 갈아도 기본값을 쓰는 경로가 남아 조용히
옛 주소로 나간다. 주소를 아는 곳은 설정 하나다.

### 어느 기능이 켜졌는지 한 곳에서 본다

`Settings`는 값을 읽는 단일 진입점이지만 **"이 값이 없으면 무엇이 꺼지는가"를 말하지 않는다.**
모든 필드에 기본값이 있어서, 값을 넣지 않으면 예외가 아니라 그 기능만 조용히 꺼진다 — 배포는
성공하고 로그도 깨끗한데 특정 경로만 돌지 않는 상태가 된다.

그래서 **기능과 그것을 켜는 조건**을 `src/shared/config/readiness.py`가 선언으로 갖는다.
`python scripts/check_env_readiness.py`를 돌리면 무엇이 켜졌고 무엇이 왜 꺼졌는지 한 화면에 나온다.
배포도 끝에 같은 것을 서버에서 한 번 찍어 기록을 남긴다.

**스위치로 끈 것과 값을 빠뜨린 것을 가른다.** 둘을 같은 실패로 묶으면 일부러 끈 기능 때문에 늘
빨간불이 되고, 그러면 사람이 그 보고를 읽지 않게 된다. 전자는 의도된 상태이고 후자만 실패다.

선언은 `Settings` 안에 섞지 않는다 — 설정은 값을 읽는 일만 하고, 기능 묶음은 바뀌는 이유가 다르다.
선언한 이름이 실제 필드와 어긋나면 `tests/unit/test_env_readiness.py`가 잡는다(없는 값을 비었다고
보는 조용한 오판을 막는다).

### 키가 빠진 것을 기계가 잡는다

단일 출처가 되면서 생긴 위험: **키 하나가 빠져도 아무것도 터지지 않는다.** 그 키를 쓰는 기능만
조용히 꺼진 채 배포가 성공한다 — 수집 소스 하나가 빠지거나, 정제 배치가 돌지 않거나, 관계형 저장소
쓰기가 멈춘 상태로.

`scripts/check_infisical_parity.py`가 CI에서 그 침묵을 깬다. `.env.example`과 **기능 선언**이
요구하는 키가 Infisical의 각 환경에 다 있는지 보고, **반대 방향도 본다** — 저장소에 있는데 코드가
모르는 키다. **키는 있지만 값이 빈 것도 본다** — 빈 값은 "없음"과 결과가 같으면서 더 나쁘다:
키가 보이니 넣었다고 믿게 된다. 한 방향만 보면 이름을 바꾸거나 기능을 지운 뒤 남은 값을 놓친다. 쓰이지 않는 비밀값은
그 자체가 노출 면적이고, 왜 있는지 아는 사람이 없어지면 지우지도 못한다. 판정 기준과 "비어 있는 것이 지금은 정상인 키" 목록은
`scripts/checks/infisical_parity.py`가 소유한다 — 그 목록은 **이유를 함께 적게** 되어 있다.
이유 없이 등록하면 임시 예외가 영구히 남고, 그러면 진짜로 빠진 키도 함께 묻힌다.

키 이름은 모든 단계에서 `.env.example`과 **같은 이름**을 쓴다 — 코드가 변수명을 그대로 참조하므로
한 단계에서 이름이 어긋나면 값이 조용히 기본값으로 떨어진다.

## 토큰과 키 명세

발급받거나 만료되는 값만 적는다. 따로 적지 않은 값의 보관 위치는 **Infisical `prod`**이고, 배포와
매일 실행되는 비밀값 전달(`secrets-refresh.yml`)이 서버의 환경파일로 옮긴다. `dev`에 넣지 않는 값과
그 이유는 `scripts/checks/infisical_parity.py`에 있다. "정해진 만료 없음"은 발급처가 만료일을 두지
않는다는 뜻이며, 유출이 의심되면 같은 화면에서 폐기하고 새로 발급한다.

### 비밀값 저장소와 배포

| 이름 | 용도 | 쓰는 곳 | 발급처 | 만료·갱신 | 보관 위치 |
|---|---|---|---|---|---|
| `INFISICAL_CLIENT_ID` · `INFISICAL_CLIENT_SECRET` (`INFISICAL_PROJECT_ID`는 식별자) | 비밀값 저장소 접속 | CI와 배포 workflow, `scripts/infisical.py` | Infisical의 Machine Identity(Universal Auth) | 사용 횟수를 제한하지 않고 발급한다(위 절). 만료일을 두었으면 그 전에 새로 발급 | GitHub Secrets, 로컬 `.env` |
| `GCP_WIF_PROVIDER` · `GCP_SA_EMAIL` (`GCP_PROJECT_ID`는 식별자) | GitHub Actions의 GCP 인증 | 배포 workflow | GCP Workload Identity Federation | 저장된 키가 없다. 실행마다 단기 토큰을 발급한다 | GitHub Secrets |
| npm 배포 권한 | SDK 배포 | `sdk-publish.yml` | npm의 신뢰 배포(OIDC) 설정 | 저장된 토큰이 없다 | 없음 |

### 자동 수정 고리

두 값은 수집 서버의 `/opt/taco/repair.env`(root:docker, 640)에만 쓴다. 배포와 비밀값 전달이 API와
수집 컨테이너가 받는 환경파일에서 이 두 줄을 제거한다.

| 이름 | 용도 | 쓰는 곳 | 발급처 | 만료·갱신 |
|---|---|---|---|---|
| `CLAUDE_CODE_OAUTH_TOKEN` | 모형 호출(구독) | 고리 컨테이너의 `claude` | 로컬에서 `claude setup-token` 실행 | 1년. 만료 전에 같은 명령으로 다시 발급 |
| `GH_TOKEN` | 가지 push, PR 생성·병합, workflow 결과 조회 | 고리 컨테이너의 `git`·`gh` | GitHub Settings → Developer settings → Personal access tokens | 발급할 때 정한 만료일. 만료 전에 다시 발급해 값을 교체 |

`GH_TOKEN`에 필요한 권한은 이 저장소 하나에 대한 다음 권한이다.

- **Fine-grained 토큰**: Contents 읽기·쓰기, Pull requests 읽기·쓰기, Actions 읽기. 조직 저장소이므로
  Resource owner를 조직으로 정하고, 조직이 승인을 요구하면 승인까지 받아야 한다.
- **Classic 토큰**: `public_repo`.
- Workflow 수정 권한은 주지 않는다. 고리는 CI 설정을 바꿀 수 없다.

고리가 만드는 병합 커밋의 작성자는 토큰을 발급한 계정이다. 토큰이 만료되면 고리는 시작 검사에서
멈추고 그 사실을 알린다.

### 저장소 접속

| 이름 | 용도 | 쓰는 곳 | 발급처 | 만료·갱신 |
|---|---|---|---|---|
| `MONGODB_URI` | 원장 접속(계정 비밀번호 포함) | API, 수집, 배치 | MongoDB Atlas의 Database Access | 정해진 만료 없음 |
| `SEARCH_TRACE_MONGODB_URI` | 검색 진단 기록의 쓰기 접속(선택) | 검색 API | 위와 같음 | 위와 같음 |
| `DATABASE_URL` | PostgreSQL 접속(비밀번호 포함) | 관계형 저장소 쓰기 | PostgreSQL 제공자의 접속 정보 화면 | 정해진 만료 없음 |
| `AI_POSTGRES_DSN` · `RAG_POSTGRES_PASSWORD` | 벡터 저장소 접속 | 검색·색인, RAG 기계의 Compose | 직접 정한다 | 정해진 만료 없음. 바꾸면 DB 계정의 비밀번호도 함께 변경 |

### 수집과 AI

| 이름 | 용도 | 쓰는 곳 | 발급처 | 만료·갱신 |
|---|---|---|---|---|
| `DATA_GO_KR_SERVICE_KEY_DECODING` | 공공데이터 계열 수집 | `src/collectors/`의 공공데이터 소스 | data.go.kr의 활용신청 | API마다 활용 기간이 있다. 마이페이지에서 확인하고 연장 신청 |
| `YOUTHCENTER_API_KEY` | 청년정책 수집 | `youthcenter` 수집기 | 온통청년 오픈API 신청 | 신청 화면에서 확인 |
| `ANTHROPIC_API_KEY` | 2단계 정제(종량 과금) | 정제 배치 | Anthropic Console의 API keys | 정해진 만료 없음. **고리에는 전달하지 않는다** |
| `GOOGLE_AI_STUDIO_API_KEY` | 검색의 질문 해석·생성·임베딩 | 검색 API, 색인 | Google AI Studio | 정해진 만료 없음 |
| `MARKETING_GOOGLE_AI_API_KEY` | 마케팅 글 작성 | 발행 회차 | Google AI Studio. 검색 키와 다른 키로 발급해 한도를 나눈다 | 정해진 만료 없음 |
| `SELFHEAL_MODEL_API_KEY` | 장애 분석 명령의 모델 호출(선택) | `scripts/triage_incident.py` | Google AI Studio. 위 둘과 다른 키로 발급 | 정해진 만료 없음 |
| `GOOGLE_VISION_API_KEY` | 포스터 글자 인식(선택) | `src/infra/vision_ocr.py` | Google Cloud Console의 API 키 | 정해진 만료 없음 |
| `DECISION_API_KEY` | 분류·결정 전용 모델(선택) | 검색 조합 | 해당 모델 제공자 | 제공자 화면에서 확인 |

### 로그인과 오케스트레이터

| 이름 | 용도 | 쓰는 곳 | 발급처 | 만료·갱신 |
|---|---|---|---|---|
| `JWT_SECRET` | 로그인 토큰 서명 | API | 직접 만든다(긴 임의 문자열) | 정해진 만료 없음. 바꾸면 발급된 로그인이 모두 무효 |
| `GOOGLE_OAUTH_CLIENT_SECRET` | 브라우저 로그인의 코드 교환 | API | Google Cloud Console의 OAuth 클라이언트 | 정해진 만료 없음 |
| `ORCHESTRATOR_API_USER` · `ORCHESTRATOR_API_PASSWORD` | 작업대가 평가 회차를 실행 | API | 오케스트레이터의 로그인 계정 | 정해진 만료 없음 |

### 알림과 마케팅

| 이름 | 용도 | 쓰는 곳 | 발급처 | 만료·갱신 |
|---|---|---|---|---|
| `FAILURE_WEBHOOK_URL` · `AUTOMATION_WEBHOOK_URL` | 실패 알림과 자동화 보고. 주소를 알면 누구나 보낼 수 있으므로 비밀값이다 | 모든 작업, n8n | Discord 채널의 웹훅 설정 | 정해진 만료 없음 |
| `N8N_MARKETING_WEBHOOK_URL` · `N8N_WEBHOOK_SECRET` | 발행 회차 요청 | `publish_marketing`, n8n | 주소는 `n8n-wire` workflow의 출력, 비밀값은 직접 만든 임의 문자열 | 정해진 만료 없음. 비밀값을 바꾸면 `n8n-wire`를 다시 실행 |
| n8n의 ssh 키 | n8n이 회차 기계에서 정해진 명령 하나를 실행 | n8n 컨테이너의 `/keys/n8n` | `scripts/wire_n8n.sh`가 생성 | 정해진 만료 없음. 보관 위치는 오케스트레이터 기계다 |
| `NOTION_TOKEN` | 발행 일지 기록 | 발행 회차 | Notion의 integration 설정 | 정해진 만료 없음 |
| `MARKETING_THREADS_ACCESS_TOKEN` | Threads 게시 | 발행 회차 | Meta 개발자 콘솔 | 60일. `threads-token.yml`이 자동 갱신 |
| `MARKETING_INSTAGRAM_ACCESS_TOKEN` | Instagram 게시 | 발행 회차 | Meta 비즈니스의 시스템 사용자 | 만료 없는 토큰으로 발급 |
| `MARKETING_LINKEDIN_ACCESS_TOKEN` | LinkedIn 게시(미발급) | 발행 회차 | LinkedIn 개발자 콘솔 | 발급할 때 표시되는 만료일 전에 재발급 |
| `MARKETING_X_API_KEY` · `MARKETING_X_API_SECRET` · `MARKETING_X_ACCESS_TOKEN` · `MARKETING_X_ACCESS_SECRET` | X 게시 | 발행 회차 | X 개발자 콘솔의 Keys and tokens. OAuth 1.0a의 네 값이 모두 필요하다(Bearer Token이나 OAuth 2.0 토큰이 아니다) | 정해진 만료 없음 |

### 오류 추적과 제품 분석

| 이름 | 용도 | 쓰는 곳 | 발급처 | 만료·갱신 |
|---|---|---|---|---|
| `SENTRY_DSN` (`SENTRY_ORG_SLUG`는 식별자) | 오류 전송 | API, 수집, 배치 | Sentry 프로젝트의 Client Keys | 정해진 만료 없음 |
| `POSTHOG_API_KEY` | 제품 이벤트 전송. 넣으면 로그인한 사람의 기록이 나간다 | API | PostHog의 Project API key(`phc_`로 시작) | 정해진 만료 없음 |
| `POSTHOG_PERSONAL_API_KEY` | 쌓인 기록의 조회와 대시보드 수정. 모든 이용자의 기록을 읽을 수 있다 | 운영자의 작업 환경만. 서버에는 전달하지 않는다 | PostHog의 Settings → Personal API keys(`phx_`로 시작). 권한은 Query 읽기, Person 읽기, Insight·Dashboard 읽기와 쓰기 | 만들 때 정한 만료일 |

## 새 환경변수를 추가할 때 체크리스트

1. `.env.example`에 키 이름 + 한 줄 설명 추가.
2. 로컬 `.env`(git에 없음)에도 실제 값 채워 넣기.
3. 배포에도 그 값이 필요하면 **Infisical의 `dev`와 `prod` 양쪽에** 같은 이름으로 넣는다.
   저장소 비밀값에는 넣지 않는다 — 값이 두 곳에 살면 어긋난다(위 "비밀값의 단일 출처" 절).
   넣는 것을 잊으면 CI의 정합 검사가 잡는다. 값을 아직 구할 수 없으면
   `scripts/checks/infisical_parity.py`의 `DECLARED_ABSENT`에 **이유와 함께** 등록한다.
   운영에서만 의미가 있는 값(`SENTRY_*`·`POSTHOG_*`)도 같은 목록에 등록하고 prod에만 넣는다 —
   무엇을 넣고 어떻게 반영하는지는 [제품 분석](./product-analytics.md) 9절이 소유한다.
4. `src/shared/config/settings.py`의 `Settings`에 필드 추가(필드명은 환경변수명을 소문자로 바꾼
   것과 일치해야 한다 — 예: `YOUTHCENTER_API_KEY` → `youthcenter_api_key`).
5. 발급받는 토큰이나 키면 위 "토큰과 키 명세"에 한 줄을 추가한다.
6. 이 값을 쓰는 모듈의 docstring에도 "필요 환경변수" 항목으로 반영(`docs/coding-standards.md` §6).

## 배포 시 선택 설정 전달

`scripts/render_deploy_env.sh`는 템플릿의 필수 키와 실행 환경에 명시적으로 주입된 주석 형태의
선택 키를 렌더링한다. 지정되지 않은 선택 키는 생략해 Settings 기본값을 유지하고, 명시된
false·빈 문자열은 보존한다. 템플릿 밖의 키와 Infisical 부트스트랩 자격증명은 전달하지 않는다.
비밀값을 출력하는 렌더러의 stdout은 권한 600 임시 파일로만 리다이렉트한다.

**RAG 기계는 자기 선언을 따로 갖는다**(`deploy/rag-gcp/env.keys`, 렌더러는
`scripts/render_rag_env.sh`). 그 기계가 쓰는 키 집합이 메인과 다르기 때문이다 — `Settings`에
없는 Compose 전용 값이 있고, 수집·운영자 경로의 비밀값은 그 기계에 두지 않는다. 그리고 그
렌더러는 **필수 키가 비어 있으면 실패한다**: 올린 파일이 서버의 기존 설정보다 우선하므로 빈
값이 섞이면 멀쩡한 설정을 지우고, 그 실패는 배포가 끝난 뒤에야 드러난다. 선언한 키가 앱 설정도
Compose 값도 아니면 `tests/unit/test_rag_env_declaration.py`가 막는다 — 읽는 곳이 없는 비밀값을
그 기계에 쌓지 않는다. 켜고 끄는 방법은 [배포](./deployment-gcp.md)가 소유한다.
운영 배포 워크플로는 비밀값이 아닌 정책 설정 `AI_INDEX_EVENTS_ENABLED=true`를 명시해
수집 변경 이벤트를 유지한다. 일반 조회 API의 AI 검색 활성화와는 별개의 설정이다.

## 검색 진단 기록의 쓰기 연결

`SEARCH_TRACE_MONGODB_URI`는 내부 검색 실행 기록용 연결이다. 비어 있으면 `MONGODB_URI`를
사용하고 데이터베이스 이름은 `MONGODB_DB_NAME`을 공유한다. 원장 계정이 읽기 전용일 때
원장 권한을 넓히지 않고 별도 쓰기 연결을 지정한다. RAG 배포 Compose는 기본적으로 같은
구성의 내부 MongoDB 볼륨에 기록한다. 일반 API 환경에서는 쓰기 가능한 연결을 준비해야 한다.
기록은 해당 컬렉션의 읽기·쓰기·인덱스 생성 권한이 필요하다. 조회 명령도 같은 설정을 사용한다.
