# FE SDK — 사용법 + 코드젠·배포 파이프라인 + 상시 서버 검증

> 버전: 1.10 · 최종 갱신: 2026-11-01
> 역할/범위: FE가 `sdk/` 패키지(TypeScript SDK)를 설치해서 실제로 쓰는 방법(아래 "FE 빠른
> 시작"), 그 패키지가 `openapi.json`으로부터 어떻게 코드젠되고 npm에 자동 배포되는지, 그리고
> npm 배포에 필요한 사람 쪽 사전 준비를 다룬다. 배포/검증 워크플로가 언제 돌고 무엇을
> 검사하는지는 [`ci-cd.md`](./ci-cd.md)에 모여 있다. `openapi.json` 자체의 drift 검증(코드↔스펙)은
> `tests/unit/test_openapi_spec.py`([`testing.md`](./testing.md) 참고)의 몫이다.

## FE 빠른 시작

패키지: [`@kang_the_conquoror/crawling-sdk`](https://www.npmjs.com/package/@kang_the_conquoror/crawling-sdk)
(npm, 인증 없이 설치 가능한 public 패키지).

```bash
npm install @kang_the_conquoror/crawling-sdk
```

```ts
import { listActivities, getActivity, ApiNotFoundError } from "@kang_the_conquoror/crawling-sdk";

// configure()는 선택이다 — 안 부르면 sdk/src/config.ts의 DEFAULT_BASE_URL(현재 배포 서버 주소,
// docs/deployment-gcp.md "배포 상태와 접속 정보" 표가 단일 출처)로 바로 동작한다. 다른 서버
// (로컬 개발/스테이징 등)를 쓰려면 앱 시작 시 한 번만 override:
// import { configure } from "@kang_the_conquoror/crawling-sdk";
// configure({ baseUrl: "http://localhost:8000" });

const { total, items } = await listActivities({ source: "linkareer", page: 1 });

try {
  await getActivity("존재하지-않는-id");
} catch (e) {
  if (e instanceof ApiNotFoundError) {
    // 404 — 해당 activity_id가 없음. 그 외 상태코드별 에러 클래스는 아래 "에러 처리" 참고
  }
}
```

- **전체 함수 목록·상태코드별 에러 의미·알려진 한계**: 패키지에 포함된 `README.md`
  (`sdk/README.md`, npm 패키지 페이지에도 그대로 표시됨)가 항상 최신 소스다 — 새 API 엔드포인트가
  추가되면 이 README도 코드젠으로 자동 갱신되므로, 함수 시그니처 목록은 여기서 다시 나열하지 않는다.
- **인증**: 공개 조회는 인증이 필요 없다. 보호된 경로를 쓰려면 아래 "인증 계층"을 본다
  (설계는 [`accounts-and-auth.md`](./accounts-and-auth.md)가 소유한다). `configure()`에는 토큰
  옵션이 없다 — 토큰을 **언제 받고 어디에 두는가**는 설정이 아니라 정책이고, 그 자리는
  `installAuth()`다.
- **baseUrl 기본값**: `configure()`를 호출하지 않아도 SDK 소스에 내장된 배포 서버 주소로
  동작한다(`sdk/src/config.ts`의 `DEFAULT_BASE_URL`). 그 값은 **이 SDK가 게시된 시점의 주소**라서
  서버 주소가 바뀌면 SDK를 다시 배포해야 갱신된다 — 주소의 단일 출처는
  [`deployment-gcp.md`](./deployment-gcp.md)이고, 자리마다 같은 값인지는
  `scripts/check_server_address.py`가 본다. 다른 주소를 쓰는 환경에서는 `configure()`로 덮는다.
- **버전**: `openapi.json`이 바뀌어 API가 바뀌면 SDK 버전도 자동으로 올라간다(아래 "npm 배포
  자동화" 참고) — FE는 `package.json`에서 원하는 시점에 `npm update`로 최신을 받으면 된다.

## 왜 완전 코드젠인가

손으로 짠 TypeScript SDK는 API가 바뀔 때마다 사람(또는 에이전트)이 스펙과 SDK 양쪽을 읽고
손으로 맞춰야 하고, 그 동기화를 빠뜨리면 SDK가 조용히 서버와 어긋난다. 이 저장소의 `sdk/`는
그 휴먼 개입을 없애기 위해 **처음부터 100% 코드젠**으로
만든다 — `sdk/src/generated/` 아래는 전부 스크립트 산출물이고 git에도 커밋하지 않는다
(`sdk/.gitignore`). 사람이 유지보수하는 파일은 두 갈래다 — `sdk/src/`의 `client.ts`, `config.ts`,
`errors.ts`, `auth.ts`, `auth-state.ts`, `index.ts`(요청 실행·재시도·타임아웃·에러 변환·인증의
뼈대. API가 바뀐다고 바뀌지 않지만 **FE 동작에 가장 직접 영향을 주는 쪽**이다)와
`sdk/scripts/`의 빌드·배포 스크립트들
(`gen-sdk.mjs` 생성 규칙, `copy-schema-dts.mjs`, `semver-from-diff.mjs` 버전 판정,
`sources-hash.mjs`·`write-sources-snapshot.mjs` 소스 스냅샷)와 `sdk/tests/`의 판정 테스트.
여기에 `tsconfig.json`과 `package.json`이 더해진다.

`sdk/tests/`는 **배포 판정만** 고정한다 — 버전 증가 폭과 해시 대상이다. 그 판정이 틀리면 파괴적
변경이 안전한 버전으로 나가거나 FE 동작을 바꾸는 수정이 영원히 배포되지 않는데, 둘 다 조용히
일어나서 사람이 알아채지 못한다. `node --test`로 돌아 새 의존성이 없고, npm 패키지에는 실리지
않는다(`package.json`의 `files`가 `dist`·`src`·`README.md`만 싣는다).

그 목록을 손으로 세지 않아도 되게 `sources-hash.mjs`가 **같은 기준으로 파일을 모아** 해시한다 —
배포 여부 판정이 그 해시를 쓰므로, 손-작성 파일이 늘어나면 자동으로 포함된다.

## 코드젠 파이프라인

1. **`npm run codegen:types`** (`openapi-typescript`) — `../openapi.json` → `src/generated/schema.d.ts`
   (요청/응답 스키마의 순수 TS 타입만).
2. **`npm run codegen:endpoints`** (`sdk/scripts/gen-sdk.mjs`, 자체 제작) — 같은 `openapi.json`의
   `paths`를 순회하며 `src/generated/endpoints/<tag>.ts`를 만든다. 각 함수의 TSDoc에는
   `summary`/`description`과 **상태코드별 `responses[].description`**이 그대로 옮겨진다 — 이 설명은
   백엔드 라우터의 FastAPI `responses=`(예: `src/api/responses/activities.py`의 `NOT_FOUND_RESPONSE`)에서
   나온다. 즉 "이 엔드포인트가 왜 404를 던지는지"는 백엔드 코드 한 곳에만 적으면 SDK 문서까지
   자동으로 따라간다.
   - `operationId` → 함수명 매핑은 `gen-sdk.mjs`의 `OPERATION_NAMES`에 명시적으로 등록해야 한다.
     새 엔드포인트를 추가했는데 매핑이 없으면 스크립트가 즉시 에러로 멈춘다(추측 방지).
3. **README 재생성** — 별도 스크립트가 아니라 `npm run codegen:endpoints`(`gen-sdk.mjs`) 실행 안에
   묶여서, endpoints 코드젠과 같은 실행에서 `sdk/README.md`의 "엔드포인트 레퍼런스" 표가 함께
   재생성된다. README 상단 설치/사용법/에러 처리/알려진 한계 절은 `gen-sdk.mjs`에 고정 템플릿으로
   박혀 있다 — 손으로 README를 고치고 싶으면 그 템플릿 문자열을 고친다.

`npm run build`(= `codegen` + `tsc` + `scripts/copy-schema-dts.mjs`)가 전체 파이프라인을 한 번에
돈다 — 마지막 `copy-schema-dts.mjs`는 tsc가 컴파일 대상으로 보지 않는 `src/generated/schema.d.ts`
(이미 `.d.ts`라 tsc가 "생성"하지 않고 outDir로도 복사하지 않는다)를 `dist/generated/`로 직접 복사해,
`index.ts`/`endpoints/*.ts`가 참조하는 타입이 SDK 소비자 쪽에서 깨지지 않게 한다.
`sdk/README.md`는 git에 커밋한다(`openapi.json`/`docs/api-reference.md`와 같은 "생성되지만
커밋하는" 관례).

## 인증 계층 (손으로 쓴다)

설계와 그 근거 전체는 [`accounts-and-auth.md`](./accounts-and-auth.md)가 소유한다. 여기서는
**SDK 쪽 경계**만 적는다.

| 무엇 | 어디 | 생성되는가 |
|---|---|---|
| 인증 엔드포인트를 **부르는** 함수 | `sdk/src/generated/` 아래 endpoints 모듈의 `auth.ts`·`accounts.ts` | 생성된다 |
| 토큰을 **언제** 받고 어디에 두고 언제 버리는가 | `sdk/src/auth.ts` | 손으로 쓴다 |
| 토큰이 사는 자리와 저장소 교체 지점 | `sdk/src/auth-state.ts` | 손으로 쓴다 |
| 요청에 토큰을 붙이고 401을 다루는 자리 | `sdk/src/client.ts` | 손으로 쓴다 |

**정책을 생성하지 않는 이유**: `openapi.json`에는 "401이면 갱신하고 다시 보낸다", "Refresh는
저장소에 두고 Access는 메모리에 둔다" 같은 결정이 없다. 생성기에 넣으면 스펙이 바뀔 때마다
정책이 함께 흔들리고, 정책을 바꾸고 싶을 때 생성 규칙을 고치게 된다.

### 로그인에 들어오는 길이 둘이고, SDK에서의 모양이 다르다

| 길 | SDK에서 | 왜 그 모양인가 |
|---|---|---|
| 서버가 브라우저를 직접 상대한다 | `startSignIn("google")` — **이동**한다. 돌아오지 않는다 | 제공자 동의 화면을 사람이 봐야 한다. `fetch`로 부르면 리다이렉트를 따라가 제공자 도메인으로 요청이 나가고 반드시 실패한다 |
| 제공자 증명을 들고 온다 | `signIn("google", idToken)` — 보통의 호출 | 이미 증명을 들고 있는 호출자용이다 |

**돌아온 뒤 세션을 집어 오는 일은 `restoreSession()`이 한다.** 서버가 심는 쿠키는 `httpOnly`라
이 코드가 읽을 수 없어서, 묻지 않으면 프런트는 **멀쩡한 세션 위에 로그아웃 화면을 그린다.**

주소를 만드는 함수(`signInUrl`)는 **생성물**이다 — 경로가 `openapi.json`에 묶여 있어야 서버가
경로를 바꿀 때 생성물 드리프트 검사가 잡는다. 이동하는 함수(`startSignIn`)는 손으로 쓴다:
브라우저 밖에서 쓸 자리를 주입받는 것은 전송이 아니라 **환경에 대한 정책**이다.

### 인증을 켜지 않은 앱은 그대로 동작한다

`installAuth()`를 부르지 않으면 토큰도 갱신도 없고 `Authorization` 헤더도 붙지 않는다. 인증을
들이면서 팀원의 기존 FE 호출이 깨지지 않아야 한다는 것이 이 계층의 첫 조건이다.

### 토큰을 받기 전에 부르는 경로는 인증 처리에서 뺀다

`OPERATION_NAMES`의 `withoutAuth: true`가 그 표시다. 지금 붙어 있는 것은 로그인과 갱신 둘이다.

- **갱신**이 인증 처리를 타면 401을 받았을 때 자기를 다시 부른다. 그 재귀는 콜스택이 아니라
  **네트워크에서** 돌아 외부 호출을 무한히 만든다.
- **로그인**이 타면 증명이 틀려 난 401에 갱신이 일어나, "로그인 실패"가 "세션 만료"로 둔갑하고
  저장소의 멀쩡한 토큰까지 교체를 시도한다.
- **로그아웃은 빼지 않는다** — 어느 세션을 끊을지 서버가 토큰으로 판단한다.

### 갱신은 하나로 묶는다

화면 하나가 보호된 호출 다섯 개를 동시에 보내면 401이 다섯 개 온다. 각자 갱신하면 같은 일을
다섯 번 하고, 마지막에 도착한 응답의 토큰만 남아 그 사이 다른 넷이 받은 토큰은 버려진다 —
외부 호출 네 번이 그냥 낭비다.

서버가 **쓰인 Refresh 토큰을 아직 폐기하지 않으므로** 지금은 그 다섯이 모두 성공한다
([계정·인증·인가](./accounts-and-auth.md)의 "지금 없는 것"). 그 동작이 바뀌면 묶지 않은 쪽은
뒤의 넷이 실패해 사용자가 아무 잘못 없이 로그아웃되므로, 그때를 대비해 묶어 둔다.

### 401 재시도는 쓰기 요청에도 한다

아래 "재시도는 읽기 요청만"과 다른 규칙이다. 401은 서버가 요청을 **거부한** 것이므로 그 일은
일어나지 않았다 — 네트워크 실패·5xx에 있는 "했는데 응답만 유실됐을 수 있다"는 위험이 없다.

### 망 장애를 세션 종료로 다루지 않는다

갱신이 401로 거부되면 토큰을 버리고 `onSignedOut`을 부른다. 망이나 서버 장애로 실패하면
**버리지 않는다** — 잠깐의 장애가 로그인 상실이 되면 사용자는 다시 로그인해야 하는 이유를 알 수
없다. 토큰을 남기면 다음 시도에서 되살아난다.

### 저장소 접근은 실패할 수 있다고 본다

`localStorage`는 **읽기만 해도 던진다**(차단된 사이트 데이터, 일부 시크릿 모드, 서버 사이드
렌더링에서는 객체 자체가 없다). 그 예외가 새면 로그인과 무관한 첫 렌더가 통째로 깨지므로, 모든
접근을 감싸고 실패하면 메모리로 떨어뜨린다 — 그 탭에서는 로그인이 동작하고 탭을 닫으면 사라진다.

### `sdk/tests/`가 배포 판정만 고정한다는 규칙의 예외

이 계층은 **동작**을 테스트한다(`sdk/tests/auth.test.mjs`). 여기서 틀리면 증상이 "로그인이 안
된다"가 아니라 더 나쁜 쪽으로 나타나고, 전부 사람이 재현하기 어렵다 — 동시 요청마다 갱신하면
멀쩡한 사용자가 로그아웃되고, 갱신이 자기 처리를 타면 외부 호출이 무한히 돈다. 백엔드 동작을
이쪽에서 테스트하지 않는다는 규칙은 그대로다.

## 에러 처리 · 재시도 (합의된 설계)

- `sdk/src/errors.ts`: `ApiUnauthenticatedError`(401) / `ApiForbiddenError`(403) /
  `ApiNotFoundError`(404) / `ApiValidationError`(422) / `ApiConflictError`(409) /
  `ApiBadRequestError`(400) / `ApiServerError`(5xx), 그리고 응답을 받지 못한 경우를 가르는
  `ApiNetworkError`(망 실패) / `ApiAbortError`(취소·타임아웃) / `ApiRequestError`(보내기 전 실패
  또는 응답이 약속된 모양이 아님) — 전부 `ApiError`를 상속해 `instanceof`로 분기 가능.
  **뒤의 셋을 가른 이유**: 재시도하면 될 일(망)과 고쳐야 할 일(설정·직렬화·형식 위반)과 이미
  그만두기로 한 일(취소)은 FE가 다르게 다뤄야 한다.
  **401과 403을 가른 이유**: 401은 "다시 로그인하면 될 수 있다"이고 403은 "다시 로그인해도 안
  된다"다. 섞으면 클라이언트가 갱신을 무한히 시도한다.
- `ApiError`는 서버가 준 에러 코드를 `code`와 `correlationId`로 바로 꺼내 준다(바디 전체는
  `problem`). 상태코드만으로는 같은 400 안의 여러 사유를 가를 수 없어서다. **없을 수 있다** —
  경로가 매칭되지 않은 404·405나 프록시의 오류 응답에는 그 형식이 담기지 않는다.

### 재시도는 읽기 요청만

`request()`는 네트워크 실패와 5xx에 한해 지수 백오프로 최대 2회(기본값,
`configure({ maxRetries })`로 조정) 재시도한다. 4xx는 결과가 같으므로 즉시 던진다.

**쓰기 요청(POST/PUT/PATCH/DELETE)은 재시도하지 않는다.** 서버가 요청을 처리한 뒤 응답만 유실돼도
재시도는 그 일을 한 번 더 시킨다 — 작업이 중복 생성되거나, 1차가 성공했는데 2차가 받은 409/404가
사용자에게 "실패"로 보고된다. 둘 다 재시도가 없을 때보다 나쁘다.

### 타임아웃은 기본 15초

없으면 응답이 오지 않을 때 Promise가 영구히 pending 상태로 남아 그 화면이 복구되지 않는다.
`configure({ timeoutMs })`로 바꾸고 0이면 끈다. 타임아웃·취소는 `ApiAbortError`이고 재시도하지
않는다(이미 그만두기로 한 요청이다).

### 경로 파라미터는 인코딩하고 빈 값을 막는다

`client.ts`의 `pathParam()`을 코드젠된 함수들이 쓴다. 값에 `/`나 `..`가 들어오면 경로 구분자로
읽혀 **다른 엔드포인트로 요청이 나가고**, 빈 문자열이면 단건 경로가 목록 경로가 되어 서버가 404가
아니라 목록을 돌려준다 — FE는 단건을 받은 줄 알고 쓰다가 엉뚱한 자리에서 터진다. 원본 사이트가
준 식별자를 그대로 넣는 호출에서는 실제로 그런 값이 들어올 수 있다.

## npm 배포 · 상시 서버 검증 워크플로

SDK npm 자동 배포(`.github/workflows/sdk-publish.yml`)와 배포 서버 상시 검증
(`.github/workflows/server-verify.yml`)이 각각 언제 돌고 무엇을 검사하는지는
[`ci-cd.md`](./ci-cd.md)에 다른 워크플로와 함께 정리돼 있다.

## npm 배포 사전 준비 (사람이 1회 해야 함)

npmjs.com에서 `@kang_the_conquoror/crawling-sdk` 패키지에 이 저장소의 `sdk-publish.yml`
워크플로를 Trusted Publisher로 등록해야 실제 배포가 성공한다. 최초 1회는 사람이 로컬에서
`cd sdk && npm publish --access public`으로 수동 배포해 패키지 자체를 만든 뒤, npm 패키지 설정
(Settings → Publishing access)에서 Trusted Publisher를 추가하는 순서를 권장한다 — npm이 아직
존재하지 않는 패키지에 대한 Trusted Publisher 사전 등록을 항상 지원하지는 않기 때문이다.

**2FA 필수**: npm 계정에 2FA(또는 "Bypass 2FA" 권한이 있는 Granular Access Token)가 없으면
`npm publish`가 `403 E403`으로 거부된다 — 계정 Settings → Two-Factor Authentication에서
"Authorization and writes"를 켠 뒤 다시 시도하면 OTP 입력 후 정상 발행된다. GitHub Actions 쪽
자동 배포(OIDC Trusted Publisher)는 이 제약과 무관하다 — 최초 수동 publish 1회에만 해당한다.

## 알려진 한계 (SDK/문서에도 동일하게 명시됨)

- 교차 출처 의미적 중복은 자동 병합이 구현돼 있다(`src/core/services/refinement/dedup.py`,
  `docs/mongodb-schema.md` "교차 출처(cross-source) 병합" 절 참고) — `also_available_on`은 병합된 활동에서만
  채워지고, `GET /activities`는 기본적으로 흡수된 문서를 숨긴다(`include_merged=true`로 전체
  조회 가능). `sdk/README.md`의 "알려진 한계" 절에도 동일하게 적혀 있다.
- **`sdk/src/generated/` 아래를 손으로 고치면 경고 없이 사라진다.** 그 폴더는 git이 추적하지 않고
  모든 검사가 코드젠을 먼저 돌려 증거를 지우므로, 고친 사람은 아무 메시지 없이 수정이 없어진 것을
  겪는다. CI와 배포는 생성물이 없는 상태에서 코드젠하므로 **손-수정이 패키지로 흘러갈 길은 없다** —
  로컬 작업의 함정일 뿐이다. 고쳐야 할 것이 있으면 `sdk/scripts/gen-sdk.mjs`(생성 규칙)나
  `sdk/src/`의 손-작성 파일을 고친다.
- 공개 조회에는 토큰이 필요 없다. 토큰 보관·갱신은 `configure()`가 아니라 `installAuth()`가 받는다([`limitations.md`](./limitations.md) §1
  "인증·권한" 참고). 인증이 추가되면 SDK의 `configure()`에 인증 옵션을 추가해야 한다.
