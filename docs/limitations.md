# 지금 못 하는 것 — 제약과 그 이유

> 버전: 1.0 · 최종 갱신: 2026-09-19
> 역할/범위: 이 저장소가 **지금** 하지 못하는 것과, 그것이 코드 문제가 아니라 무엇에 막혀 있는지를
> 한곳에 모은다. 계획표가 아니라 현재 사실의 목록이다 — "언제 할 것인가"는 적지 않고, "무엇이
> 채워지면 풀리는가"만 적는다. 각 항목은 코드 어디를 열면 그 상태를 눈으로 확인할 수 있는지를
> 함께 적는다. 개별 기능이 어떻게 동작하는지는 각 전담 문서를 본다.

여기 적힌 항목은 **구현이 빠진 것이 아니라 막혀 있는 것**이다. 코드와 단위 테스트는 이미 있는데
실행 조건(예산·합의·인프라)이 없어서 돌지 않는 경우가 대부분이고, 다른 문서에서 "아직 안 한다"는
서술을 만나면 그 이유는 전부 이 문서가 소유한다.

| 제약 | 현재 상태 | 막힌 이유 | 해소 조건 |
|---|---|---|---|
| Claude API 키 | 미발급. 로컬 `.env` 템플릿에 키 이름만 있고 값이 없으며, 배포 경로에도 주입되지 않는다 | 예산 | 예산 확보 → 키 발급 → 배포 경로에 주입 → 파일럿 실행 |
| 데이터 정제 배치 | 코드와 단위 테스트는 전부 있으나 운영 데이터를 한 건도 처리한 적이 없다 | 위와 동일(정제 전 단계가 전부 Claude API 호출이다) | 위와 동일 |
| 의미 검색·임베딩·벡터 DB | `embedding`은 값이 항상 `null`인 예약 필드다 — 채우는 코드가 없다 | 예산 + 기술 논의(모델 선택, 저장소, 건당 비용, 원문이 바뀌었을 때의 재임베딩 정책) | 기술 검토와 예산 결정 |
| 인증·권한 | 운영자용 엔드포인트를 포함해 전 API가 무인증이고, CORS는 전체 허용이다 | 프론트엔드와 로그인·인증 방식(JWT/세션, BFF 적용 여부, 권한 레벨)을 아직 논의하지 않았다 | 프론트엔드와 규격 합의 |
| 서버 주소 | 무료 인스턴스의 유동(ephemeral) IP로만 접속한다. 도메인도 TLS도 없다 | 비용 | 도메인·고정 IP 확보 |

## 각 항목을 코드에서 확인하는 법

### Claude API 키

- `src/shared/config/settings.py` — `anthropic_api_key` 필드의 기본값이 빈 문자열이다. 이 값이
  비어 있어도 앱은 뜨고, 실제 AI 호출 시점에 인증 에러가 난다.
- `.env.example` — `ANTHROPIC_API_KEY=` 키만 있고 값이 없다.
- `.github/workflows/deploy-gcp.yml` — 배포 스텝이 컨테이너에 넘기는 시크릿 목록에
  `ANTHROPIC_API_KEY`가 없다. 즉 키를 발급하더라도 배포 서버에 도달하려면 이 목록에 먼저 추가해야
  한다. (`MONGODB_URI` 등 다른 키는 GitHub Secrets에 정상 등재돼 있어 이 문제와 무관하다.)
- `src/core/services/refinement/ai_client.py` — 이 키로 Anthropic 클라이언트를 만드는 유일한 지점이다.

### 데이터 정제 배치

- `scripts/run_refinement.py` — 배치 진입점. 사람이 필요할 때 직접 실행하는 CLI이고, 스케줄러에
  걸려 있지 않다(`cron/crontab.example`에 이 스크립트가 없다 — 등록된 것은 수집 배치뿐이다).
- `src/core/services/refinement/refinement_runner.py` — 실제 파이프라인. 각 단계가 무엇을 채우는지는
  [`data-refinement.md`](./data-refinement.md)가 소유한다.
- 파이프라인 전 단계가 AI 호출을 거치므로, 위 API 키 없이 돌릴 수 있는 것은 모킹된 단위
  테스트(`tests/unit/test_refinement_runner.py` 등)뿐이다.
- 이 때문에 `common_activities`의 정제 관련 필드(`refinement_confidence`, `refined_at`,
  `publish_status` 등)는 운영 데이터에서 전부 기본값 상태다 — `/metrics/summary`가
  `publish_status` 분포를 담지 않는 이유가 이것이다([`operations-api.md`](./operations-api.md)).

### 의미 검색·임베딩·벡터 DB

- `src/core/types/persistence/common_activity.py` — `embedding: list[float] | None = None`.
  저장소 전체에서 이 필드에 값을 쓰는 코드가 없다.
- `src/api/schemas/activity.py` — `ActivityRead.embedding`. API 응답에 자리는 있지만 항상 `null`이다.
- 지금의 검색은 MongoDB 네이티브 텍스트 인덱스 기반 키워드 검색이다 —
  [`mongodb-schema.md`](./mongodb-schema.md) "검색 인덱스" 절이 소유한다.

### 인증·권한

- `src/api/main.py` — 등록된 미들웨어는 `CORSMiddleware`와 `CorrelationIdMiddleware` 둘뿐이고,
  인증 미들웨어나 전역 의존성이 없다.
- `src/api/deps.py` — provider 중 인증·인가를 다루는 것이 없다. 라우터도 보안 의존성을 선언하지
  않는다.
- `src/shared/config/settings.py` — `cors_allow_origins`의 기본값이 `["*"]`다.
- 그래서 운영자용 엔드포인트(`/source-configs`의 소스 활성화, `/crawl-jobs`의 수동 크롤링 트리거,
  `PATCH /activities/{activity_id}/publish-status`)도 누구나 호출할 수 있다. 배포 주소를 아는
  사람만 닿는다는 것 외에 접근 통제가 없다.

### 서버 주소

- `.github/workflows/server-verify.yml`의 `API_BASE_URL`, `scripts/verify_deployment.py`의 같은 이름
  기본값, `sdk/src/config.ts`의 `DEFAULT_BASE_URL`이 현재 주소를 들고 있다 — VM을 재시작해 IP가
  바뀌면 이 세 곳을 함께 고쳐야 한다.
- 접속 정보와 VM 구성은 [`deployment-gcp.md`](./deployment-gcp.md)가 소유한다.
- 고정 IP·도메인이 없으므로 TLS 인증서도 없다. 현재 접속은 평문 HTTP다.
