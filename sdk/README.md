# @kang_the_conquoror/crawling-sdk

이 파일 전체가 `npm run build`(codegen 포함) 때마다 이 스크립트(gen-sdk.mjs)의 템플릿 문자열로
완전히 재생성된다 — 손으로 직접 고쳐도 다음 빌드에서 조용히 덮어써진다. 내용을 바꾸려면 이
스크립트의 템플릿 문자열을 고친다.

## 설치

```bash
npm install @kang_the_conquoror/crawling-sdk
```

## 사용법

```ts
import { listActivities, getActivity, ApiNotFoundError } from "@kang_the_conquoror/crawling-sdk";

// configure()는 선택이다 — 안 부르면 현재 배포 서버(DEFAULT_BASE_URL)로 바로 동작한다.
// 다른 서버(로컬/스테이징 등)를 쓰려면 앱 시작 시 한 번만 override:
// import { configure } from "@kang_the_conquoror/crawling-sdk";
// configure({ baseUrl: "http://localhost:8000" });

const { total, items } = await listActivities({ source: "linkareer", page: 1 });

try {
  await getActivity("존재하지-않는-id");
} catch (e) {
  if (e instanceof ApiNotFoundError) {
    // 404 — 해당 activity_id가 없음
  }
}
```

## 인증 — 로그인한 사용자로 호출하기

**인증 계층을 켜지 않으면 지금까지와 똑같이 동작한다.** 공개 조회만 쓰는 앱은 아래를 읽지 않아도
된다. 보호된 경로(`/accounts/me` 계열, 그리고 운영자 보호 스위치가 켜졌을 때의 운영 경로)를
부르려면 켠다.

```ts
import {
  installAuth, restoreSession, signIn, signOut, isSignedIn, startSignIn, ApiUnauthenticatedError,
} from "@kang_the_conquoror/crawling-sdk";

// 1) 앱이 뜰 때 한 번. 갱신이 최종 실패하면 onSignedOut이 불린다.
installAuth({ onSignedOut: () => location.assign("/login") });

// 2) 지난 로그인을 되살린다. Access 토큰은 메모리에만 두므로 새로고침하면 반드시 필요하고,
//    서버가 쿠키로 세션을 심어 준 경우에는 **이것이 그 세션을 집어 오는 유일한 통로**다
//    (그 쿠키는 httpOnly라 이 코드가 읽을 수 없다).
const signedIn = await restoreSession();

// 3) 아직 로그인이 없다면 둘 중 한 길을 쓴다.
//    (a) 서버가 브라우저를 직접 상대하게 한다 — **이동**이므로 돌아오지 않는다.
//        돌아온 화면에서 2)를 다시 부르면 세션이 집어진다.
//        startSignIn("google");
//    (b) 제공자 스크립트로 받은 ID 토큰을 넘긴다.
if (!signedIn) await signIn("google", googleIdToken);

// 4) 이후 호출은 그냥 부른다 — 토큰 부착과 만료 갱신은 SDK가 한다.
const profile = await getMyProfile();

await signOut();
```

### 토큰이 어디에 사는가

| 토큰 | 어디 | 왜 |
| --- | --- | --- |
| Access | 메모리 | 짧게 살고 새로 받을 수 있다 — 디스크에 남기면 유출 면적만 는다 |
| Refresh | `localStorage` | 탭을 닫았다 열어도 로그인이 유지되어야 한다 |

쿠키를 쓰지 않는다. 이 API는 FE와 **다른 출처**이고 서버에 TLS가 없다 — 크로스사이트 쿠키는
`SameSite=None`+`Secure`를 요구하고 `Secure`는 TLS를 요구하며, 시크릿 모드는 서드파티 쿠키를
기본 차단한다.

`localStorage`를 쓸 수 없는 환경(차단된 사이트 데이터, 서버 사이드 렌더링)에서는 **메모리로
떨어진다** — 그 탭에서는 로그인이 동작하고 탭을 닫으면 사라진다. 예외는 새지 않는다.
다른 곳에 두려면 `installAuth({ storage })`에 `TokenStorage`를 넘긴다.

### 401을 받으면 무엇이 일어나는가

갱신을 **한 번** 시도하고 원래 요청을 **한 번** 다시 보낸다. 그래도 401이면 `ApiUnauthenticatedError`가
호출자에게 올라온다 — 갱신도 실패했다는 뜻이므로 재로그인으로 보내야 한다.

- **쓰기 요청도 다시 보낸다.** 401은 서버가 요청을 거부한 것이므로 그 일은 일어나지 않았다
  (네트워크 실패·5xx 재시도를 쓰기에서 금지한 이유가 여기에는 없다).
- **동시에 401을 받은 요청들은 갱신을 공유한다.** 각자 갱신하면 Refresh 토큰이 여러 번 교체를
  시도하고, 서버가 쓰인 토큰을 그 자리에서 무효로 만들기 때문에 뒤의 것들이 실패한다.
- **403에는 갱신하지 않는다.** 토큰을 새로 받아도 역할은 그대로다(`ApiForbiddenError`).
- **망 장애로 갱신이 실패하면 로그아웃시키지 않는다.** 토큰을 남겨 다음 시도에서 되살아나게
  한다 — 잠깐의 장애가 로그인 상실이 되면 사용자는 그 이유를 알 수 없다.

### 손으로 쓴 부분과 생성된 부분

| 무엇 | 어디 | 고치는 법 |
| --- | --- | --- |
| 엔드포인트를 **부르는** 코드 | `src/generated/endpoints/` | 고치지 않는다 — openapi에서 다시 만들어진다 |
| 토큰을 **언제** 받고 어디에 두는가 | `src/auth.ts`, `src/auth-state.ts` | 손으로 고친다 |
| 요청에 토큰을 붙이고 401을 다루는 자리 | `src/client.ts` | 손으로 고친다 |

openapi 문서에는 "401이면 갱신하고 다시 보낸다" 같은 **정책**이 없으므로 그 부분은 생성하지
않는다. 생성기에 넣으면 openapi가 바뀔 때마다 정책이 함께 흔들린다.

## 에러 처리

모든 non-2xx 응답은 타입 에러 클래스로 던져진다 — `ApiBadRequestError`(400),
`ApiUnauthenticatedError`(401), `ApiForbiddenError`(403), `ApiNotFoundError`(404),
`ApiConflictError`(409), `ApiValidationError`(422), `ApiServerError`(5xx). 그 밖에 `ApiNetworkError`(응답을 아예 못 받음),
`ApiAbortError`(취소·타임아웃), `ApiRequestError`(보내기 전에 실패했거나 응답이 약속된 모양이
아님)가 있다. 전부 `ApiError`를 상속하므로 `instanceof ApiError`로 한 번에 걸러도 된다.
각 함수의 TSDoc `@throws`가 어떤 상태코드에서 어떤 에러가 왜 나는지 설명한다.

### 상태코드보다 세밀하게 가르려면 `code`를 본다

같은 400 안에도 사유가 여럿이다. 서버는 에러 바디에 `code`와 `correlationId`를 담고, SDK는
그것을 `e.code` / `e.correlationId`로 바로 꺼내 준다.

```ts
try {
  await searchActivities({ cursor });
} catch (e) {
  if (e instanceof ApiError && e.code === "INVALID_CURSOR") {
    // 커서를 버리고 처음부터 다시 읽는다
  }
}
```

**`code`가 없을 수 있다.** 경로가 아예 매칭되지 않은 404·405나 중간 프록시의 오류 응답에는
그 형식이 담기지 않는다 — `e.code`가 `undefined`인 경우를 함께 처리해야 한다.

### 재시도와 타임아웃

- **읽기 요청만** 재시도한다(네트워크 실패와 5xx, 기본 최대 2회, 지수 백오프).
  쓰기 요청(POST/PUT/PATCH/DELETE)은 재시도하지 않는다 — 서버가 일을 처리한 뒤 응답만 유실돼도
  재시도는 그 일을 한 번 더 시킨다.
- 기본 타임아웃은 15초다. `configure({ timeoutMs })`로 바꾸고, 0이면 끈다(끄면 응답이 없을 때
  영구히 기다린다). 타임아웃과 취소는 `ApiAbortError`로 던져지고 재시도하지 않는다.
- `configure({ fetchOptions })`의 `headers`는 SDK의 것과 합쳐진다(같은 이름이면 이쪽이 이긴다).
  `method`와 `body`는 덮어쓸 수 없다.

## 알려진 한계

- 동일한 실제 활동이 서로 다른 source(사이트)에 등록돼 있으면 백엔드 정제 파이프라인이 자동으로
  병합한다(`src/core/services/refinement/dedup.py`) — 흡수된 쪽 문서는 `GET /activities`
  기본 응답에서 숨겨지고(`include_merged=true`로 조회 가능), 흡수한 쪽(primary) 문서의
  `ActivityRead.also_available_on`에 다른 출처 정보가 채워진다. 병합이 잘못됐을 때는
  `unmergeActivity()`(`POST /activities/{activity_id}/unmerge`)로 원복할 수 있다.

## 엔드포인트 레퍼런스

| HTTP | 함수 | 설명 | non-2xx 상태코드 |
| --- | --- | --- | --- |
| `GET /accounts/fit-stats` | `getFitStats()` | Get Fit Stats | 401, 403, 503 |
| `DELETE /accounts/me` | `deleteMyAccount()` | Delete My Account | 401, 404, 503 |
| `GET /accounts/me` | `getMyAccount()` | Get My Account | 401, 404, 503 |
| `PATCH /accounts/me` | `updateMyAccount()` | Update My Account | 400, 401, 409, 422, 503 |
| `POST /accounts/me/fit-counts` | `countFit()` | Count Fit | 401, 422, 503 |
| `GET /accounts/me/fit-history` | `getFitHistory()` | Get Fit History | 401, 409, 422, 503 |
| `POST /accounts/me/fit-history` | `recordFitAction()` | Record Fit Action | 401, 409, 422, 503 |
| `GET /accounts/me/home` | `getMyHome()` | Get My Home | 401, 503 |
| `DELETE /accounts/me/profile` | `deleteMyProfile()` | Delete My Profile | 401, 503 |
| `GET /accounts/me/profile` | `getMyProfile()` | Get My Profile | 401, 503 |
| `PUT /accounts/me/profile` | `saveMyProfile()` | Save My Profile | 400, 401, 409, 422, 503 |
| `GET /accounts/me/workspace` | `getMyWorkspace()` | Get My Workspace | 401, 503 |
| `PUT /accounts/me/workspace` | `saveMyWorkspace()` | Save My Workspace | 401, 409, 422, 503 |
| `GET /activities` | `listActivities()` | List Activities | 422 |
| `PUT /activities` | `upsertActivity()` | Upsert Activity | 422 |
| `GET /activities/browse` | `browseActivities()` | Browse Activities | 422 |
| `GET /activities/calendar` | `activityCalendar()` | Activity Calendar | - |
| `GET /activities/home` | `activityHome()` | Activity Home | - |
| `GET /activities/review-queue` | `listReviewQueueActivities()` | List Review Queue | 422 |
| `GET /activities/search` | `searchActivities()` | Search Activities | 400, 422 |
| `DELETE /activities/{activity_id}` | `deleteActivity()` | Delete Activity | 404, 422 |
| `GET /activities/{activity_id}` | `getActivity()` | Get Activity | 404, 422 |
| `PATCH /activities/{activity_id}/publish-status` | `updateActivityPublishStatus()` | Update Publish Status | 400, 404, 422 |
| `POST /activities/{activity_id}/unmerge` | `unmergeActivity()` | Unmerge Activity | 404, 409, 422 |
| `POST /ai/interest-similarities` | `interestSimilarities()` | Interest Similarities | 422, 429, 503 |
| `POST /ai/search` | `searchAI()` | Search Ai | 422, 429, 503 |
| `POST /auth/logout` | `logOut()` | Log Out | 401, 503 |
| `POST /auth/logout-all` | `logOutEverywhere()` | Log Out Everywhere | 401, 503 |
| `POST /auth/refresh` | `refreshTokens()` | Refresh Tokens | 401, 422, 503 |
| `GET /auth/{provider}/callback` | `undefined()` | Finish Login | 307, 401, 409, 422, 503 |
| `POST /auth/{provider}/login` | `logIn()` | Log In | 401, 409, 422, 503 |
| `GET /auth/{provider}/start` | `undefined()` | Start Login | 307, 422, 503 |
| `GET /categories` | `listCategories()` | List Categories | - |
| `POST /crawl-jobs` | `triggerCrawl()` | Trigger Crawl | 409, 422 |
| `GET /crawl-jobs/failures` | `listCollectionFailures()` | List Collection Failures | 422 |
| `GET /crawl-jobs/{job_id}` | `getCrawlJob()` | Get Crawl Job | 404, 422 |
| `GET /dashboard/sources` | `getDashboardSources()` | Get Dashboard Sources | - |
| `GET /health` | `getHealth()` | Health | - |
| `GET /marketing/cards/{name}` | `getMarketingCard()` | Card | 422 |
| `GET /metrics/summary` | `getMetricsSummary()` | Get Metrics Summary | - |
| `GET /raw/{source}` | `listRawItems()` | List Raw Items | 422 |
| `DELETE /raw/{source}/{native_id}` | `deleteRawItem()` | Delete Raw Item | 404, 422 |
| `GET /raw/{source}/{native_id}` | `getRawItem()` | Get Raw Item | 404, 422 |
| `POST /raw/{source}/{native_id}/restore/{version}` | `restoreRawItemVersion()` | Restore Raw Item Version | 404, 422 |
| `GET /raw/{source}/{native_id}/versions` | `listRawItemVersions()` | List Raw Item Versions | 404, 422 |
| `GET /source-configs` | `listSourceConfigs()` | List Source Configs | - |
| `GET /source-configs/{source_id}` | `getSourceConfig()` | Get Source Config | 404, 422 |
| `PUT /source-configs/{source_id}` | `upsertSourceConfig()` | Upsert Source Config | 422 |
| `POST /source-configs/{source_id}/activate` | `activateSourceConfig()` | Activate Source | 404, 409, 422 |
| `POST /source-configs/{source_id}/deactivate` | `deactivateSourceConfig()` | Deactivate Source | 404, 422 |
| `PUT /source-configs/{source_id}/policy-status` | `updateSourceConfigPolicyStatus()` | Update Policy Status | 404, 422 |
