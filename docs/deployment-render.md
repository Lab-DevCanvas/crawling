# 배포 — Render 무료 Web Service + GitHub Actions 스케줄

> **이 문서의 역할/범위**: API 서버(`src/api`)를 실제로(로컬이 아니라 팀원이 접속할 수 있는 공개
> URL로) 배포하는 방법과, 매일 1회 크롤링을 어떻게 자동 실행하는지를 다룬다. 로컬 실행법은
> `README.md` "Quick Start", 로컬에서 전체 스택을 확인하는 방법은 `docker.md`를 본다 — 이 문서는
> "실제로 팀에 공유할 서버를 어떻게 띄우는가"만 다룬다.
>
> **작성일**: 2026-08-28 · **최종 갱신**: 2026-08-28 · **버전**: 1.0.0

## 왜 이 조합인가 (Render 무료 + GitHub Actions)

비용을 0원으로 유지해야 한다는 제약과 "설치/배포가 최대한 간단해야 한다"는 요구를 함께 만족하는
조합을 Ouroboros interview로 좁혀 확정했다.

- **API 서버 호스팅 = Render 무료 Web Service.** 기존 `Dockerfile`을 그대로 쓰고, `git push` 한
  번(정확히는 Render 대시보드에서 이 저장소를 "Blueprint"로 한 번 연결)으로 배포된다 — 서버를
  직접 만들고 관리(SSH, OS 패치, 재시작 등)할 필요가 없다. 무료 티어는 15분간 요청이 없으면 잠들고,
  다음 요청이 오면 다시 깨어난다(수십 초 소요) — 팀원이 가끔 API를 조회하는 용도로는 문제없다.
- **매일 1회 크롤링 트리거 = GitHub Actions 스케줄.** Render 무료 티어에는 Cron Job 기능이 없다
  (유료 전용). 반면 이 저장소는 이미 CI로 GitHub Actions를 무료로 쓰고 있으므로, 같은 무료 자원을
  재사용해 `daily-crawl.yml`이 매일 우리 서버의 `POST /crawl-jobs`(이미 구현된 수동 트리거 API,
  `mongodb-schema.md` "/crawl-jobs" 절 참고)를 호출하게 했다.
- **이건 원래(2026-08-27) 결정했던 "배포 서버의 OS cron"을 뒤집은 결정이다** — 그 결정은 "서버가
  어딘가에 항상 떠 있다"는 전제였는데, 실제 배포처를 정할 때 "0원"이라는 제약이 확정되면서 관리형
  서비스(Render)를 쓰게 됐고, 관리형 서비스는 SSH로 들어가 crontab을 등록하는 것 자체가 불가능하다.
  옛 결정과 그 이유는 `cron/README.md`에 폐지 처리된 채로 남겨뒀다(나중에 실제 VM으로 옮기면 다시
  쓸 수 있도록).
- **MongoDB는 그대로 Atlas 무료 클러스터(M0)를 쓴다** — 컴퓨트를 어디에 두는지와 무관하게 이미
  결정된 부분(`secrets-and-config.md` "팀 공유 MongoDB" 절)이라 이번 배포 결정으로 바뀌는 게 없다.
- **`/crawl-jobs`는 이번에도 인증을 붙이지 않는다** — 실제 공개 URL이 되면 그 주소를 아는 누구나
  임의로 크롤링을 반복 트리거할 수 있다는 위험을 인지한 상태에서, 이번 라운드는 "일단 돌아가는 것
  확보"를 우선해 인증 없이 배포하기로 확정했다(사용자 결정, 2026-08-28). **다음 단계**(아래 참고)로
  남겨둔다.

## 실제 배포 순서 (계정 생성/카드 인증은 AI가 대신 할 수 없어 사람이 직접 해야 하는 부분)

Render/GitHub 모두 계정이 있어야 하는 서비스라, 계정 생성이나 결제 정보 입력은 AI 에이전트가 대신
할 수 없다(정책상 금지 — 과금이 없는 무료 플랜이어도 마찬가지). 아래 1~4는 사람이 직접, 5~7은 이미
저장소에 준비돼 있다.

1. **Render 계정 생성**: [render.com](https://render.com)에서 GitHub 계정으로 가입한다(카드는
   본인 확인용으로만 등록되고, 무료 플랜만 쓰면 과금되지 않는다).
2. **이 저장소 연결 + Blueprint 배포**: Render 대시보드 → **New** → **Blueprint** → 이 GitHub
   저장소(`Lab-DevCanvas/crawling`) 선택 → 저장소 루트의 `render.yaml`을 자동으로 인식해 서비스
   구성을 보여준다 → **Apply**를 누르면 빌드/배포가 시작된다(첫 배포는 수 분 소요).
3. **환경변수(비밀값) 입력**: `render.yaml`에 `sync: false`로 표시된 값들은 Render가 자동으로
   채우지 않는다 — 배포된 서비스의 **Environment** 탭에서 직접 입력한다:
   - `MONGODB_URI` — 팀 노션 문서의 Atlas 접속 문자열(`.env.example` 참고 형식)
   - `DATA_GO_KR_SERVICE_KEY_DECODING`, `YOUTHCENTER_API_KEY` — 없어도 배포는 되고, 그 두 소스만
     자동으로 스킵된다(필수 아님, `crawl_runner.py`의 `build_collectors()` 참고)
   - 값을 저장하면 서비스가 자동으로 재시작된다.
4. **배포된 URL 확인**: 서비스 상단에 `https://<서비스명>.onrender.com` 형태의 URL이 표시된다.
   `render.yaml`대로면 `https://taco-infocroll-api.onrender.com`이지만, 이름이 이미 다른 계정에서
   쓰이고 있으면 Render가 다른 이름을 붙인다 — 실제 배포된 URL을 그대로 쓴다.

5. **GitHub Actions에 배포 URL 등록**: 이 저장소 → **Settings** → **Secrets and variables** →
   **Actions** → **Variables** 탭 → **New repository variable** → 이름 `RENDER_API_URL`, 값은
   위 4번에서 확인한 URL(예: `https://taco-infocroll-api.onrender.com`, 끝에 `/` 없이). 이 값은
   비밀이 아니라 공개 URL이므로 Secret이 아니라 Variable에 등록한다.
6. **동작 확인**:
   - 브라우저로 `https://<배포된 URL>/health`에 접속해 `{"status": "ok"}`류의 응답이 오는지 확인
     (첫 요청은 잠들어 있었다면 수십 초 걸릴 수 있음).
   - `https://<배포된 URL>/docs`에서 Swagger UI로 전체 API를 확인할 수 있다.
   - GitHub 저장소 → **Actions** 탭 → **Daily Crawl Trigger** 워크플로 → **Run workflow**로 수동
     실행해 크롤링이 실제로 트리거되는지 확인한다(성공하면 202 응답 로그가 보인다). 매일 자동 실행은
     `daily-crawl.yml`의 cron 스케줄(기본 UTC 00:00 = 한국시간 09:00)을 따른다.
7. **팀원에게 접속정보 공유**: 아래 "팀원 접속 정보" 절 그대로 전달하면 된다.

## 팀원 접속 정보 (그대로 복사해 공유)

- **API 베이스 URL**: `https://<배포된 URL>` (위 4번에서 확인한 값)
- **API 문서(Swagger UI)**: `https://<배포된 URL>/docs` — 로그인 없이 바로 보이고, 여기서 직접
  요청도 날려볼 수 있다.
- **데이터 조회**: `GET /activities`(통합 스키마), `GET /raw/{source}`(소스별 원본) — 둘 다 인증
  없이 조회 가능.
- **수동 재크롤링이 필요할 때**: `POST /crawl-jobs`에 `{"source": "linkareer"}`(특정 소스) 또는
  `{}`(전체 소스)를 보내면 202와 함께 `job_id`가 오고, `GET /crawl-jobs/{job_id}`로 진행 상태를
  볼 수 있다(`mongodb-schema.md` "/crawl-jobs" 절 참고). 매일 자동으로도 돌지만 즉시 필요하면 이걸
  쓴다.
- **주의**: 위 API들은 아직 인증이 없다 — URL 자체를 외부에 공개하지 않는다(다음 단계에서 보호
  예정).

## 다음 단계 (이번 라운드 범위 밖)

1. **`/crawl-jobs` 인증** — 지금은 공유비밀키 등 최소한의 보호도 없이 배포됐다(사용자 결정,
   2026-08-28 — "일단 배포, 문제 생기면 그때 추가"). URL이 외부로 새어나가면 누구나 반복 트리거할
   수 있으므로, 실사용이 늘면 우선순위 높여 처리한다.
2. **Render 무료 티어의 콜드스타트(잠들었다 깨어나는 지연)가 실사용에 불편하면** — Render 유료
   Starter 플랜(잠들지 않음)으로 업그레이드하거나, 실제 VM(Oracle Cloud Always Free 등)으로 이전을
   재검토한다. 그때는 `cron/README.md`에 남겨둔 OS cron 방식을 다시 활성화할 수 있다.
3. **배포 자동화(CD)** — 지금은 Render가 GitHub 저장소를 감시하다가 push마다 자동 재배포하는
   Render 기본 동작에 의존한다. 별도 GitHub Actions 배포 워크플로는 아직 없다(불필요 — Render의
   기본 auto-deploy로 충분).
