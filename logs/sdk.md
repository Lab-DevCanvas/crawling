# `docs/sdk.md` 변경 이력

> 대응 문서: [`../docs/sdk.md`](../docs/sdk.md). 이 파일은 로그다 — 현재 파이프라인 구조/설계는
> 대응 문서를 본다.

## 2026-10-06 — v1.6 배포 판정에 파괴적 변경이 새던 구멍 다섯을 막았다

점검에서 드러난 것들이다. 전부 **조용히 일어나는** 종류라 사람이 알아챌 방법이 없었다.

| 무엇이 | 어떻게 드러났나 |
|---|---|
| 응답을 **아예 비교하지 않았다** | 성공 응답 스키마를 갈아치워도 `patch`. 호출부 반환 타입이 다른 것으로 바뀌는데 버전만 보면 안전한 패치다 |
| 새 **required 필드**가 `minor` | 기존 호출부가 절대 채울 수 없다 — 전부 컴파일 에러가 되는 변경이 안전한 버전으로 나갔다. 같은 상황을 쿼리 파라미터 쪽은 제대로 `major`로 잡고 있어 **기준이 비대칭**이었다 |
| `package.json`·잠금 파일 변경이 **영원히 배포 안 됨** | 진입점 매핑, 실행 의존성 추가, `files`에서 빠진 파일 추가 — "패키지가 설치되는 모양" 자체의 수정이 전부 빠졌다 |
| `npm version`이 **앞으로 터질 자리** | 그 명령은 트리가 깨끗해야 도는데 바로 앞 빌드가 README를 다시 만든다. 지금까지 안 터진 것은 스펙이 바뀌어도 **엔드포인트 목록이 그대로였기 때문**이다 — 엔드포인트가 하나만 늘면 실패한다 |
| 스냅샷 푸시 거부 시 **영구 정지** | 배포는 이미 끝난 뒤라, 스냅샷이 못 올라가면 다음 실행이 같은 버전을 또 올리려다 거부당한다. 사람이 손으로 올릴 때까지 계속 빨간불이다 |

docstring은 "새 응답 상태코드 추가 → minor"라고 적어 두었는데 **그 규칙이 구현돼 있지 않았다.**
문서가 코드보다 앞서 있던 것이고, 그 간격을 아무도 못 봤다.

### 왜 테스트가 없었는가, 그리고 어떻게 고쳤는가

판정 함수가 파일 경로에 묶여 있어(`../openapi.json`과 스냅샷을 직접 읽었다) **테스트로 고정할 수
없었다.** 그래서 순수 함수로 분리하고 `sdk/tests/`에 18건을 붙였다. SDK에 테스트 체계가 없었으므로
`node --test`(내장)로 돌려 새 의존성을 들이지 않았다.

고치면서 **과잉 판정도 함께 막았다** — 새 옵셔널 필드와 새 응답 상태코드는 `minor`로 남는다.
전부 `major`로 올리면 FE가 매번 수동 확인을 하게 되고, 그러면 버전 번호를 믿지 않기 시작한다.

### 동시성 주석이 설정과 반대였다

"최신 커밋 것만 돈다"고 적혀 있었지만 설정은 큐에 쌓인 것을 **전부 차례로** 돌린다. 배포용으로는
그쪽이 맞다 — 배포와 스냅샷 커밋 사이에서 취소되면 npm에는 올라갔는데 저장소는 모르는 상태가
된다. 설정을 유지하고 주석을 고쳤다. 남아 있는 경쟁(스펙 변경 커밋이 둘 연속 들어오는 경우)도
증상과 해소법을 함께 적었다.

## 2026-10-02 — v1.5 FE를 깨뜨리는 클라이언트 결함 다섯과 배포 경로의 구멍을 고쳤다

SDK를 세 방향으로 검증했다 — 코드젠 체인에 **일부러 결함을 심어** 게이트가 실제로 잡는지,
문서의 주장이 실제 패키지와 맞는지, 손으로 쓴 부분이 실제로 올바르게 도는지.

**코드젠 체인 자체는 튼튼했다.** 라우트 24개가 스펙·SDK 함수와 정확히 일치하고, 스펙을 한 글자
고치거나 엔드포인트를 추가하고 재생성을 빠뜨린 결함은 둘 다 잡혔다. 문서의 핵심 사실관계(함수명
24개, 재시도 서술, 코드젠 파이프라인)도 실제와 일치했고 예시는 전부 컴파일됐다.

**구멍은 손으로 쓴 쪽에 있었다.** 전부 실제로 재현해 확인한 것이다.

| 무엇이 | FE에서 어떻게 보이나 |
|---|---|
| 쓰기 요청도 재시도했다 | 서버가 처리한 뒤 응답만 유실돼도 같은 일을 세 번 시켰다. 1차가 성공했는데 2차가 받은 409를 "이미 실행 중"이라는 실패로 보여주면서 작업은 돌고 있었다 |
| 타임아웃이 없었다 | 응답이 오지 않으면 Promise가 영구히 pending — 그 화면은 복구되지 않는다 |
| `fetchOptions`가 SDK 설정보다 뒤에 펼쳐졌다 | 추적 헤더 하나를 넣으면 Content-Type이 사라져 **모든 쓰기 요청이 원인 불명의 422로 전멸**했다. 읽기는 멀쩡해서 원인 추적이 어렵다 |
| 2xx인데 JSON이 아닌 응답을 그대로 돌려줬다 | 프록시가 200에 HTML을 끼얹으면 문자열을 응답 객체라고 반환 — 한참 뒤 엉뚱한 자리에서 터진다 |
| 경로 파라미터를 인코딩하지 않았다 | 값에 `/`나 `..`가 있으면 **다른 엔드포인트로** 요청이 나갔다. 빈 문자열이면 단건 경로가 목록 경로가 되어 404가 아니라 목록이 돌아왔다 |

에러 종류를 둘 더해 "다시 보내면 될 일"(망)과 "고쳐야 할 일"(설정·직렬화·형식 위반)과 "이미
그만두기로 한 일"(취소·타임아웃)을 갈랐다. 서버가 주는 에러 코드도 `code`로 바로 꺼내 준다 —
상태코드만으로는 같은 400 안의 여러 사유를 가를 수 없다. **없을 수 있다는 사실도 타입에 담았다**:
경로가 매칭되지 않은 404에는 그 형식이 담기지 않는다.

### 배포 경로에서 드러난 둘

- **npm 배포가 CI 성공과 무관하게 돌고 있었다.** 테스트가 깨진 커밋의 SDK가 그대로 배포될 수 있었고,
  한번 올라간 버전은 설치한 FE로 곧장 번진다. 배포 서버 쪽과 같은 방식으로 CI 뒤에 세웠다.
- **버전 판정이 스펙 차이만 봤다.** 그래서 위에 적은 수정들처럼 손으로 쓴 코드를 고쳐도 `skip`이
  나와 **영원히 배포되지 않았다.** 소스 해시 스냅샷을 더해 그 변경도 patch로 나가게 했다.

## 2026-09-20 — v1.4 인증 한계의 근거를 소유 문서로 돌림

두 곳(FE 빠른 시작, 알려진 한계)이 인증이 없다는 사실의 근거로 `docs/deployment-gcp.md`의
"다음 단계" 절을 가리키고 있었다. 그 문서에 그런 절이 없고, 인증 사실의 소유 문서는
`docs/limitations.md` §1이다. 두 곳 모두 `limitations.md` §1 "인증·권한"으로 고쳤다. 경로 검사기는
파일 경로만 보므로 이런 절 이름 인용은 잡지 못한다.

## 2026-09-19 — v1.3 본문의 인라인 날짜 제거

- `copy-schema-dts.mjs` 설명에 남아 있던 "(2026-09-08 발견)"을 뺐다 — 본문은 현재 상태만 서술한다.

## 2026-09-19 — v1.2 배포 주소 하드코딩 제거

`configure()` 예시의 override 값에 배포 서버 IP가 그대로 박혀 있었다(주소를 바꿀 때 고쳐야 할 곳이
하나 늘어난다). 기본값의 출처가 `sdk/src/config.ts`의 `DEFAULT_BASE_URL`이라는 점과 주소의 단일
출처가 `docs/deployment-gcp.md`라는 점을 명시하고, override 예시는 로컬 주소로 바꿨다. "에러 처리"
절에서 `src/errors.ts`/`src/client.ts`로 적혀 있던 경로도 저장소 루트 기준(`sdk/src/...`)으로 고쳤다.
## 2026-09-18 — 경로 표기 갱신 (src/common/{dto,repositories,refinement,generated} 재배치)

`src/common/dto/`·`repositories/`·`refinement/`·`generated/`를 헥사고날 아키텍처
컨벤션에 맞춰 `src/core/{types/persistence,services,ports}/`·`src/infra/repositories/`·
`src/shared/generated/`로 재배치하는 대규모 아키텍처 리팩터(상세 이력은 `logs/migration.md` 같은
날짜 절, 설계 근거는 신규 `docs/architecture.md` 참고)의 일환으로 이 문서의 경로 참조를 전부
갱신했다 — 여기서 서술하는 스키마/동작 자체는 바뀌지 않았다(순수 경로 이동).

## 2026-09-18 — `responses=` 설명의 출처 경로 갱신

`/activities` 라우터의 에러 응답 문서화 상수가 `src/api/responses/activities.py`로 옮겨져 본문의
예시 참조(`_NOT_FOUND_RESPONSE` → `NOT_FOUND_RESPONSE`)를 고쳤다. openapi.json의 에러 응답 설명
자체는 그대로다.

## 2026-09-18 — 워크플로 서술을 `ci-cd.md`로 이관

`sdk-publish.yml`·`server-verify.yml`이 언제 돌고 무엇을 검사하는지를 이 문서가 직접 갖고
있었는데, 저장소의 워크플로 4개를 한곳에서 볼 수 있도록 [`ci-cd.md`](../docs/ci-cd.md)로 옮겼다.
이 문서에는 링크와, 워크플로가 아니라 사람이 1회 해야 하는 npm 쪽 사전 준비(최초 수동 publish,
Trusted Publisher 등록, 계정 2FA)만 남겼다.

## 2026-09-18 — v1.1 코드젠 근거를 저장소 안 사실로 재서술

"왜 완전 코드젠인가" 절이 다른 저장소의 손수 짠 SDK와 비교하는 방식으로 근거를 대고 있었다 — 비교 대상 없이 "손으로 맞추면 동기화를 빠뜨려 SDK가 조용히 서버와 어긋난다"는 문제 자체로 다시 썼다. 저장소 밖 자료를 가리키는 서술(요구사항 관리 티켓 코드, 저장소 밖 문서, 저장소 밖 인터뷰 기록, 다른 저장소 이름, 외부 협업 도구 페이지, clone하면 성립하지 않는 상위 경로 표기)을 전부 저장소 안의 사실로 다시 썼다. 같은 종류의 참조가 다시 들어오면 `scripts/check_external_refs.py`가 CI와 pre-commit에서 막는다.

## 2026-09-08 — FE SDK 전면 재검토: 배포된 패키지의 타입이 전부 깨져 있던 blocking 버그 발견·수정

주석/문서 상세도, 자동연동 코드젠, CI/CD, 실제 npm 배포 상태,
FE 편의성 구조(단일 진입점, `.d.ts`, baseUrl 자동 기본값)를 앞선 맥락 없이 저장소만 보고
실측으로 재검토했다. 실제로 `npm run build`를 돌리고, 배포된 tarball을 내려받아 파일 목록을 대조하고,
빌드 산출물을 임시 프로젝트에서 import해 `tsc`로 스모크 테스트하는 방식으로 검증했다.

**Blocking 발견 3건, 전부 수정 완료**:

1. **`tsc`가 `dist/generated/schema.d.ts`를 생성하지 않음**: `openapi-typescript`가 만든
   `src/generated/schema.d.ts`는 이미 선언 파일이라 `tsc`가 "컴파일 대상"으로 보지 않아
   outDir로 복사하지 않는다 — `sdk/src/index.ts`/`generated/endpoints/*.ts`가 참조하는
   `components`/`paths` 타입이 SDK를 쓰는 모든 TypeScript 소비자 쪽에서 `Cannot find module`로
   깨지는 상태였다(빌드 자체는 "성공"으로 보여서 그동안 못 잡았다). `sdk/scripts/copy-schema-dts.mjs`를
   추가해 `npm run build` 마지막 단계에서 그 파일 하나를 `dist/generated/`로 복사하도록 수정.
   임시 프로젝트에서 `dist`를 가리켜 전체 export를 import하고 `tsc --strict`로 재검증 — 에러 0건.
2. **npm에 배포된 `0.1.0`에 `source-configs` 엔드포인트 6개(`listSourceConfigs` 등)가 전부
   빠져 있었음**: 최초 수동 publish가 `source-configs` 라우터 추가([`mongodb-schema.md`](./mongodb-schema.md)
   "수집·저장 기반 잔여 격차 해소" 참고) 이전 시점의 소스로 이루어졌기 때문. 위 1번 수정 후 재빌드한
   현재 소스에는 정상적으로 5개 그룹 16개 함수가 전부 생성됨을 확인.
3. **`configure()` 없이는 항상 예외를 던짐** — "baseUrl을 안 넣으면 자동으로 현재 배포 서버로
   동작해야 한다"는 요구사항이 반영돼 있지 않았다. `sdk/src/config.ts`에 `DEFAULT_BASE_URL`
   상수(현재 배포 서버 IP)를 추가하고 `CrawlingSdkConfig.baseUrl`을 optional로 바꿔,
   `configure()`를 아예 안 불러도 기본값으로 동작하되 언제든 override 가능하게 수정(배포 IP가
   ephemeral이라 나중에 바뀌면 SDK 재배포로 갱신하는 방식을 채택 — 별도 인프라 디스커버리 없이
   최대한 단순하게 유지하는 쪽을 우선함). `docs/sdk.md`/`sdk/scripts/gen-sdk.mjs`의
   README 템플릿 예시도 함께 갱신.

**Should-fix 2건**: (1) GitHub Actions 실제 실행 이력을 이 세션에서도 확인 못함 — 저장소가
비공개라 인증 없는 API 조회는 여전히 404, `gh` CLI도 설치돼 있지 않음(2026-09-04 로그와 동일한
제약이 계속됨). `git ls-remote`로 저장소 자체는 정상 접근 가능함만 재확인. (2)
`client.ts`/`config.ts`의 "왜 이렇게 짰는지" 인라인 설계 근거 주석이 부족한
지점(재시도 백오프 계수 산식, `configure`/`getConfig` 함수 JSDoc) 보강.

수정 후 `npm run build`/`typecheck` 재검증 통과, 버전을 `0.2.0`으로 올림(기존 필수였던
`baseUrl`을 optional로 바꾸는 하위호환 변경 + 기능 추가 + 버그 수정 조합이라 minor).
**npm 재배포는 아직 안 함** — 이 환경에 npm 로그인 자격이 없어(`npm whoami` 401) 발행은
사용자가 직접 `cd sdk && npm publish` 실행해야 한다.

## 2026-09-08 — CI 자동배포 첫 실전 실행에서 404로 실패: npm 버전 문제였음

사용자가 `sdk-publish.yml`을 실제로 처음 실행시켜본 결과 `npm publish --provenance`가
provenance(sigstore) 서명까지는 성공하고 실제 레지스트리 `PUT`에서 `404 Not Found`로 실패했다.
이미 npm 배포가 도는 다른 워크플로와 나란히 비교해 원인을 특정: 그쪽에는 `npm ci` 직전에
`npm install -g npm@latest`가 있는데 이 저장소엔 없었다. `setup-node@v4`+Node 20이 기본
번들하는 npm(10.x)은 OIDC Trusted Publisher 인증 교환(npm 11.5+에서 지원)을 모른다 — 그래서
provenance는 GitHub Actions OIDC→Sigstore 경로로 별도로 성공하지만, 실제 npm 레지스트리 인증은
비어 있는 채로 PUT을 보내 404가 난 것으로 판단된다. `sdk-publish.yml`에 동일한 "Upgrade npm to
latest" 단계를 추가해 수정했다.
`gh` CLI로 GitHub Actions 실행 이력을 조회해달라는 요청도 있었으나, 이 환경(Claude Code 세션이
도는 머신)에는 `gh`가 실제로 설치돼 있지 않음을 재확인했다(PATH 전체 탐색, PowerShell
`Get-Command`, 일반적인 설치 경로 모두 확인) — 사용자가 이전에 설치했다고 알고 있는 환경과 이
세션의 환경이 다른 것으로 보인다.

## 2026-09-08 — 위 수정의 재실행이 다른 이유로 또 실패: `npm@latest`가 node 20과 호환 안 됨

위에서 추가한 `npm install -g npm@latest`가 실제로 돌자 `EBADENGINE`로 또 실패했다: npm이
그 사이 12.0.2를 냈는데 `engines`가 `node: "^22.22.2 || ^24.15.0 || >=26.0.0"`을 요구해서,
워크플로가 쓰는 node 20(`v20.20.2`) 러너에서는 **설치 자체가** 거부된다(`npm error notsup`).
`npm@latest`처럼 버전을 고정하지 않고 뜨는 참조를 쓰면 npm 쪽 메이저 업그레이드로 언제든
다시 깨질 수 있다는 걸 보여준 사례 — OIDC Trusted Publisher를 지원하는 첫 버전(11.5+)이면서
node 20과도 호환되는 `npm@11`로 명시 고정하도록 수정.
아직 실제 GitHub Actions 재실행으로 이 수정 자체를 검증하지는 못했다 — 다음 push 결과 확인 필요.

## 2026-09-08 — 세 번째 실패: provenance는 비공개 저장소에서 지원 안 됨 → 비활성화

npm 버전(11 고정)과 node 호환성을 고친 뒤 다시 돌려보니 이번엔 `422 Unprocessable Entity —
Error verifying sigstore provenance bundle: Unsupported GitHub Actions source repository
visibility: "private"`로 실패했다. npm 공식 문서(`docs.npmjs.com/trusted-publishers/`)를
직접 확인해 원인을 구조적으로 확정: OIDC Trusted Publishing(인증)과 provenance(sigstore 서명)는
서로 다른 메커니즘이고, **OIDC 인증 자체는 비공개 저장소에서도 되지만 provenance 생성은 npm이
공개 저장소에만 지원**한다(의도된 정책, 버그 아님). `Lab-DevCanvas/crawling`이 비공개인 이상
`--provenance`를 켠 채로는 npm/node 버전을 아무리 맞춰도 항상 이 단계에서 실패할 수밖에 없었다.

결정: 저장소를 공개로 전환(코드/이력 전체 노출이라는 별개의 큰 결정)하는 대신, **provenance만
비활성화(`npm publish --provenance=false`)하고 OIDC 인증(장기 시크릿 없음)은 그대로 유지**하는
쪽으로 결정. `sdk-publish.yml` 수정 후 아직 실제 재실행으로 최종 성공까지는 확인 못 함(다음
push에서 확인 필요) — 지금까지 이 파이프라인의 "첫 실전 실행"에서만 3가지 서로 다른 원인(OIDC
미지원 npm 버전 → npm@latest의 EBADENGINE → provenance 비공개 저장소 제약)이 순차로 나온 것.

## 2026-09-04 — 파이프라인 실전 가동 상태 점검

코드/워크플로 자체는 위 작업에서 빌드·타입체크·독립 재검토까지 마쳤지만, **파이프라인이
실제로 한 번도 안 돌려진(또는 최종 성공하지 못했을) 상태**임을 점검을 통해 확인했다:

- npm 패키지가 아직 npm 레지스트리에 존재하지 않았다(`registry.npmjs.org` 조회 결과 404) — 최초
  수동 publish + Trusted Publisher 등록(사람이 해야 하는 사전조건, `docs/sdk.md` 참고)이 아직
  수행되지 않은 상태였다.
- GitHub Actions 실제 실행 결과를 이 세션에서 직접 확인하지 못했다 — 저장소가 비공개라 인증
  없는 조회(`api.github.com`, 저장소 페이지)가 모두 404였고, 당시 이 환경에는 `gh` CLI가 설치돼
  있지 않았다. 이후 사용자가 `gh` CLI를 설치·인증하는 절차를 안내받아 진행 중.

## 2026-09-04 — 최초 수동 publish 시도: 403 (2FA 필요)

사용자가 최초 수동 `npm publish`를 시도하다 `403 E403`을 만났다: npm이 계정에 2FA(또는
"Bypass 2FA" 권한의 Granular Access Token)를 요구하는 정책 때문이었다(스코프/계정과 무관한
npm 공통 정책) — 해결법(2FA 활성화 또는 Granular Access Token 발급)을 대응 문서에 추가했다.

## 2026-09-04 — FE 빠른 시작 절 추가

`docs/sdk.md`가 그동안 파이프라인 내부(코드젠·npm 자동배포·서버검증) 위주였고 FE가 바로 설치해
쓰는 방법이 없어서, npm publish가 실제로 완료된 시점에 맞춰 "FE 빠른 시작" 절을 추가했다(설치
명령·기본 사용 예시·npm 패키지 링크). 함수 목록/상태코드는 자동 생성되는 `sdk/README.md`를
유일 진실로 유지하기 위해 여기서 다시 나열하지 않고 그쪽을 가리키게 했다.

## 2026-09-04 — npm 스코프를 `@taco_tsinghua` → `@kang_the_conquoror`로 변경

`@taco_tsinghua`는 조직 공용 스코프라서, 이 SDK는 개인 npm
계정(`kang_the_conquoror`)으로 발행하기로 결정해, 패키지명을
`@kang_the_conquoror/crawling-sdk`로 전면 변경했다: `sdk/package.json`, `sdk/package-lock.json`
(`npm install`로 재생성), `.github/workflows/sdk-publish.yml` 주석, `docs/sdk.md`. 이 과정에서
`sdk/scripts/gen-sdk.mjs`가 README 템플릿에 패키지명을 하드코딩하고 있던 것을 발견해
`package.json`의 `name`을 실행 시점에 읽어 쓰도록 고쳤다(다음에 또 스코프가 바뀌어도 코드 수정
없이 README가 따라감). `npm run build`로 재생성된 `sdk/README.md`에 새 이름이 정확히 반영됨을
확인, `pytest -q`/`mypy src/`/SDK `npm run build`/`tsc --noEmit` 전부 재검증 통과.


## 2026-09-01 ~ 2026-09-03 — SDK 코드젠·npm 자동배포·상시 서버 검증 파이프라인 구축

`sdk/`(TypeScript SDK 코드젠), `.github/workflows/sdk-publish.yml`(npm 자동 배포),
`.github/workflows/server-verify.yml` + `scripts/verify_deployment.py`(상시 서버 검증)를
요구 정리 → 작업 계획 → 실행 → 두 차례 적대적 재검토(10개 항목 발견·수정, 이어서
재검증에서 2개 항목 추가 발견·수정) 과정을 거쳐 처음 구축했다. 실제 배포 서버(34.59.75.165)와
실제 MongoDB Atlas 대상으로 `scripts/verify_deployment.py`를 라이브 실행해 검증까지 마쳤다
(health 200, 데이터 정상 적재, 저장 레벨 중복 0건, 교차 출처 의미적 중복 후보 다수 확인 —
이 결과의 최신 실측치는 [`mongodb-schema.md`](./mongodb-schema.md) 로그 참고).

