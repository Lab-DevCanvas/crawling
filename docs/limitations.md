# 지금 못 하는 것 — 제약과 그 이유

> 버전: 2.6 · 최종 갱신: 2026-10-03
> 역할/범위: 이 저장소가 **지금** 하지 못하는 것을 종류를 가리지 않고 한곳에 모은다 — 코드는
> 있는데 실행 조건이 없어 막힌 것(§1)과, 코드 자체가 아직 없는 것(§2) 둘 다다. 계획표가 아니라
> 현재 사실의 목록이다 — "언제 할 것인가"는 적지 않고, "무엇이 채워지면 풀리는가"만 적는다. 각
> 항목은 코드 어디를 열면 그 상태를 눈으로 확인할 수 있는지를 함께 적는다. 개별 기능이 어떻게
> 동작하는지는 각 전담 문서를 본다.

다른 문서에서 "아직 안 한다"·"미구현"이라는 서술을 만나면 그 이유는 전부 이 문서가 소유한다.

## 1. 코드는 있는데 실행 조건이 없어 막힌 것

아래 항목은 코드와 단위 테스트가 이미 있는데 실행 조건(예산·합의·인프라)이 없어서 돌지 않거나,
지금 동작하는 방식은 있지만 팀이 쓸 방식이 아직 정해지지 않은 것들이다.

| 제약 | 현재 상태 | 막힌 이유 | 해소 조건 |
|---|---|---|---|
| Claude API 키 | 미발급. 로컬 `.env` 템플릿에 키 이름만 있고 값이 없으며, 배포 경로에도 주입되지 않는다 | 예산 | 예산 확보 → 키 발급 → 배포 경로에 주입 → 파일럿 실행 |
| 데이터 정제 배치 | 코드와 단위 테스트는 전부 있으나 운영 데이터를 한 건도 처리한 적이 없다 | 위와 동일(정제 전 단계가 전부 Claude API 호출이다) | 위와 동일 |
| 의미 검색·임베딩·벡터 DB | `embedding`은 값이 항상 `null`인 예약 필드다 — 채우는 코드가 없다 | 예산 + 기술 논의(모델 선택, 저장소, 건당 비용, 원문이 바뀌었을 때의 재임베딩 정책) | 기술 검토와 예산 결정 |
| 인증·권한 | 운영자용 엔드포인트를 포함해 전 API가 무인증이고, CORS는 전체 허용이다 | 프론트엔드와 로그인·인증 방식(JWT/세션, BFF 적용 여부, 권한 레벨)을 아직 논의하지 않았다 | 프론트엔드와 규격 합의 |
| 서버 주소 | 무료 인스턴스의 유동(ephemeral) IP로만 접속한다. 도메인도 TLS도 없다 | 비용 | 도메인·고정 IP 확보 |
| 공고 유형 신규 7종 | 스키마 개편이 도입하는 공고 유형 중 교육·금융지원·복지·봉사·행사·커뮤니티·기타는 어느 문서에도 붙지 않는다 — 현재 분류기가 다루는 유형이 기존 8종뿐이고, 재분류에는 AI 호출이 필요하다 | 위 Claude API 키와 같은 이유(예산) | 키 발급 후 전체 재분류 1회 실행 |
| 구조화 데이터 저장소의 무료 한도 | 관계형 저장소를 무료 인스턴스로 쓴다 — 저장 용량과 월 오퍼레이션 상한이 있다. 현재 수집량은 상한 안이지만 조회 트래픽이 더해지면 여유가 크지 않다 | 비용 | 사용량이 한도에 가까워지면 유료 전환 또는 다른 인스턴스로 이전 |

### 각 항목을 코드에서 확인하는 법

#### Claude API 키

- `src/shared/config/settings.py` — `anthropic_api_key` 필드의 기본값이 빈 문자열이다. 이 값이
  비어 있어도 앱은 뜨고, 실제 AI 호출 시점에 인증 에러가 난다.
- `.env.example` — `ANTHROPIC_API_KEY=` 키만 있고 값이 없다.
- `.github/workflows/deploy-gcp.yml` — 배포 스텝이 컨테이너에 넘기는 시크릿 목록에
  `ANTHROPIC_API_KEY`가 없다. 즉 키를 발급하더라도 배포 서버에 도달하려면 이 목록에 먼저 추가해야
  한다. (`MONGODB_URI` 등 다른 키는 GitHub Secrets에 정상 등재돼 있어 이 문제와 무관하다.)
- `src/core/services/refinement/ai_client.py` — 이 키로 Anthropic 클라이언트를 만드는 유일한 지점이다.

#### 데이터 정제 배치

- `scripts/run_refinement.py` — 배치 진입점. 사람이 필요할 때 직접 실행하는 CLI이고, 스케줄러에
  걸려 있지 않다(`cron/crontab.example`에 이 스크립트가 없다 — 등록된 것은 수집 배치뿐이다).
- `src/core/services/refinement/refinement_runner.py` — 실제 파이프라인. 각 단계가 무엇을 채우는지는
  [`data-refinement.md`](./data-refinement.md)가 소유한다.
- 파이프라인 전 단계가 AI 호출을 거치므로, 위 API 키 없이 돌릴 수 있는 것은 모킹된 단위
  테스트(`tests/unit/test_refinement_runner.py` 등)뿐이다.
- 이 때문에 `common_activities`의 정제 관련 필드(`refinement_confidence`, `refined_at`,
  `publish_status` 등)는 운영 데이터에서 전부 기본값 상태다 — `/metrics/summary`가
  `publish_status` 분포를 담지 않는 이유가 이것이다([`operations-api.md`](./operations-api.md)).

#### 의미 검색·임베딩·벡터 DB

- `src/core/types/persistence/common_activity.py` — `embedding: list[float] | None = None`.
  저장소 전체에서 이 필드에 값을 쓰는 코드가 없다.
- `src/api/schemas/activity.py` — `ActivityRead.embedding`. API 응답에 자리는 있지만 항상 `null`이다.
- 지금의 검색은 MongoDB 네이티브 텍스트 인덱스 기반 키워드 검색이다 —
  [`mongodb-schema.md`](./mongodb-schema.md) "검색 인덱스" 절이 소유한다.

#### 인증·권한

- `src/api/main.py` — 등록된 미들웨어는 `CORSMiddleware`와 `CorrelationIdMiddleware` 둘뿐이고,
  인증 미들웨어나 전역 의존성이 없다.
- `src/api/deps.py` — provider 중 인증·인가를 다루는 것이 없다. 라우터도 보안 의존성을 선언하지
  않는다.
- `src/shared/config/settings.py` — `cors_allow_origins`의 기본값이 `["*"]`다.
- 그래서 운영자용 엔드포인트(`/source-configs`의 소스 활성화, `/crawl-jobs`의 수동 크롤링 트리거,
  `PATCH /activities/{activity_id}/publish-status`)도 누구나 호출할 수 있다. 배포 주소를 아는
  사람만 닿는다는 것 외에 접근 통제가 없다.

#### 서버 주소

- `.github/workflows/server-verify.yml`의 `API_BASE_URL`, `scripts/verify_deployment.py`의 같은 이름
  기본값, `sdk/src/config.ts`의 `DEFAULT_BASE_URL`이 현재 주소를 들고 있다 — VM을 재시작해 IP가
  바뀌면 이 세 곳을 함께 고쳐야 한다.
- 접속 정보와 VM 구성은 [`deployment-gcp.md`](./deployment-gcp.md)가 소유한다.
- 고정 IP·도메인이 없으므로 TLS 인증서도 없다. 현재 접속은 평문 HTTP다.

## 2. 구현 범위가 아직 좁아 코드가 없는 것

§1과 달리 여기 항목은 막혀 있는 것이 아니라 **아직 짜지 않은 것**이다. 돈이나 합의를 기다릴 필요
없이 언제든 구현할 수 있고, 지금 그 자리에 무엇이 있는지만 결정론적으로 적는다.

### collector의 `fetch_all()` — 대부분의 소스에서 `fetch_today()`와 동일하다

`BaseCollector`(`src/collectors/base.py`)는 정기 수집용 `fetch_today()`와 백필/초기 적재용
`fetch_all()` 두 인터페이스를 요구한다. 그런데 쪽을 끝까지 넘기는 소스(정부 OpenAPI 두 소스,
청약홈, LH 청약플러스)를 제외한 나머지는 `fetch_all()`이 `fetch_today()`와 같은 것을 반환한다 —
목록 첫 화면(또는 검증된 1페이지)만 가져온다. 즉 **지금 이 저장소에는 과거 데이터를 소급 수집하는
경로가 대부분의 소스에서 없다.** 정기 수집이 매일 첫 화면을 훑어 쌓는 것이 주된 적재 방식이다.

LH 청약플러스는 쪽을 끝까지 넘기지만 그것이 소급 수집이 되지는 않는다 — 목록 화면의 기본 조건이
"공고중 + 최근 2개월"이라 끝까지 넘겨도 지금 열려 있는 공고가 전부다.

- 어느 소스가 그런지의 단일 진실은 코드다. 저장소 루트에서 아래를 돌리면 해당 소스가 전부 나온다
  (개수를 여기 적지 않는 이유는, 소스가 늘거나 구현이 채워지면 곧바로 낡기 때문이다).

  ```bash
  grep -rn "def fetch_all" -A2 src/collectors/
  ```

  `BaseCollector`의 계약상 `fetch_all()`은 모든 collector에 정의돼 있으므로, 구분 기준은 "정의
  여부"가 아니라 **그 본문이 `fetch_today()`와 같은 것을 돌려주는가**다. 해당하는 collector는
  전부 `fetch_all()`의 docstring이나 바로 아래 주석이 그 사실과 이유를 한 줄로 밝히고 있고,
  파일 하나로 된 collector는 모듈 최상단 docstring의 "비고" 항목에도 같은 내용을 적는다
  (`coding-standards.md` §6의 docstring 규격).
- 막힌 이유가 따로 있는 것은 아니다. 소스마다 페이지네이션 방식이 다르고(AJAX 파라미터, SSR
  fallback, RSC 스트리밍 페이로드 — `collector-integration.md` §4), 전체 페이지를 훑는 동작을
  상대 사이트에 실제로 걸어 검증해야 해서 각 소스별 조사 비용이 남아 있을 뿐이다.
- 확장할 때의 절차는 신규 collector 추가와 같은 파일만 건드린다 — `fetch_all()` 본문을 채우고,
  `collector-integration.md` §4 표의 "페이징" 칸과 그 collector의 docstring을 같은 작업에서
  갱신한다. 새 소스를 추가하는 것이 아니므로 코드젠 재실행은 필요 없다.

### 공고 첨부파일(PDF·HWP) — 링크 주소만 보존하고 받지 않는다

공고문 본문이 첨부파일에만 들어 있는 소스가 있다(LH 청약플러스가 그렇다 — 주택형별 표의
임대보증금·월임대료 칸이 "공고문 확인"으로만 표시되고 실제 금액은 첨부 공고문에 있다). 수집기는
그 파일의 다운로드 주소만 raw에 보존하고 파일을 받지는 않는다.

- `src/collectors/housing/lh_apply/collector.py` — `attachments`에 `{file_name, url}`만 담는다.
- 저장소 전체에서 외부 URL의 파일 내용을 받아 저장하는 코드는 없다.
- 막힌 이유: 받으려면 세 가지가 먼저 있어야 한다 — (1) 수집기가 받는 주소가 내부망·사설 IP로
  새지 않게 막는 장치, (2) 받은 파일을 어디에 얼마나 보관할지의 정책(지금 저장소에는 문서 저장소
  밖의 파일 저장 경로 자체가 없다), (3) 파일 크기·형식 상한. 수집기 하나의 범위가 아니라 저장소
  차원의 결정이다.
- 풀리는 조건: 위 셋이 정해지면 수집기는 이미 들고 있는 `url`을 그대로 쓸 수 있다.

### `eligibility_description` — 자연어 자격 서술은 저장하지 않는다

정제 파이프라인의 구조화 추출은 자격조건을 자연어 서술(`eligibility_description`)로 한 번 뽑지만,
그 문자열은 `CommonActivity`에 남지 않는다. 같은 배치 안에서 규칙 트리(`eligibility_rule`)로
바꿔 소비하고, 판단 근거는 각 `EligibilityCondition.evidence`에 남기기 때문이다 — 같은 사실을 두
벌로 저장하면 어느 쪽이 최신인지 코드가 보장하지 못한다.

- `src/core/types/persistence/common_activity.py` — `eligibility_rule`은 있고
  `eligibility_description` 필드는 없다.
- `src/core/services/refinement/refinement_runner.py` — 추출 결과를 받아 규칙 트리 변환에만 쓴다.
- 풀리는 조건: 원문 서술 자체를 화면에 그대로 보여줘야 한다는 요구가 생기면 필드를 추가한다.
  각 단계가 무엇을 채우는지는 [`data-refinement.md`](./data-refinement.md)가 소유한다.

### 그 밖의 미구현 항목을 찾는 법

이 저장소는 "나중에 하자"는 표시를 코드 주석의 `TODO`로만 남긴다 — 별도 이슈 추적기를 쓰지
않는다. 그래서 미구현 항목의 전수 목록은 항상 코드가 소유한다.

```bash
grep -rn "TODO" src/
```

이 문서의 §2에는 그중 **저장소의 현재 능력을 이해하는 데 필요한 것**만 절로 올린다 — 한 함수
안에서 끝나는 국소적인 개선 여지는 코드 주석에 두고 여기로 올리지 않는다.

`collector-integration.md` §6 끝의 "확장 후보"(추가하지 않기로 한 사이트)는 미구현이 아니라
**범위 밖 판단**이라 그 문서가 소유한다 — 여기서 중복해 적지 않는다.
