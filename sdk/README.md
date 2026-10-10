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

## 에러 처리

모든 non-2xx 응답은 타입 에러 클래스로 던져진다 — `ApiBadRequestError`(400),
`ApiNotFoundError`(404), `ApiConflictError`(409), `ApiValidationError`(422),
`ApiServerError`(5xx). 그 밖에 `ApiNetworkError`(응답을 아예 못 받음),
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
| `GET /accounts/me` | `getMyAccount()` | Get My Account | 401, 404, 503 |
| `DELETE /accounts/me/profile` | `deleteMyProfile()` | Delete My Profile | 401, 503 |
| `GET /accounts/me/profile` | `getMyProfile()` | Get My Profile | 401, 503 |
| `PUT /accounts/me/profile` | `saveMyProfile()` | Save My Profile | 400, 401, 422, 503 |
| `GET /activities` | `listActivities()` | List Activities | 422 |
| `PUT /activities` | `upsertActivity()` | Upsert Activity | 422 |
| `GET /activities/review-queue` | `listReviewQueueActivities()` | List Review Queue | 422 |
| `GET /activities/search` | `searchActivities()` | Search Activities | 400, 422 |
| `DELETE /activities/{activity_id}` | `deleteActivity()` | Delete Activity | 404, 422 |
| `GET /activities/{activity_id}` | `getActivity()` | Get Activity | 404, 422 |
| `PATCH /activities/{activity_id}/publish-status` | `updateActivityPublishStatus()` | Update Publish Status | 400, 404, 422 |
| `POST /activities/{activity_id}/unmerge` | `unmergeActivity()` | Unmerge Activity | 404, 409, 422 |
| `POST /ai/search` | `searchAI()` | Search Ai | 422, 429, 503 |
| `POST /auth/logout` | `logOut()` | Log Out | 401, 503 |
| `POST /auth/logout-all` | `logOutEverywhere()` | Log Out Everywhere | 401, 503 |
| `POST /auth/refresh` | `refreshTokens()` | Refresh Tokens | 401, 422, 503 |
| `POST /auth/{provider}/login` | `logIn()` | Log In | 401, 422, 503 |
| `POST /crawl-jobs` | `triggerCrawl()` | Trigger Crawl | 409, 422 |
| `GET /crawl-jobs/{job_id}` | `getCrawlJob()` | Get Crawl Job | 404, 422 |
| `GET /dashboard/sources` | `getDashboardSources()` | Get Dashboard Sources | - |
| `GET /health` | `getHealth()` | Health | - |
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
