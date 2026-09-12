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
// configure({ baseUrl: "http://34.59.75.165:8000" });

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

모든 non-2xx 응답은 `src/errors.ts`의 타입 에러 클래스(`ApiNotFoundError`, `ApiValidationError`,
`ApiConflictError`, `ApiServerError`, `ApiNetworkError`)로 던져진다. 각 함수의 TSDoc `@throws`가
어떤 상태코드에서 어떤 에러가 왜 나는지 설명한다(백엔드 FastAPI `responses=`에서 그대로 옮겨옴).
네트워크 실패와 5xx는 SDK 내부에서 최대 2회까지 지수 백오프로 자동 재시도한 뒤에만 에러를 던진다.

## 알려진 한계

- 동일한 실제 활동이 서로 다른 source(사이트)에 등록돼 있어도 자동으로 병합되지 않는다.
  `ActivityRead.also_available_on`은 항상 빈 배열이며, 교차 출처 의미적 중복 판정 알고리즘은
  아직 구현되어 있지 않다(백엔드 `src/common/dto/common_activity.py` 참고). 같은 활동이 여러
  source로 중복 노출될 수 있음을 FE에서 감안해야 한다.

## 엔드포인트 레퍼런스

| HTTP | 함수 | 설명 | non-2xx 상태코드 |
| --- | --- | --- | --- |
| `GET /activities` | `listActivities()` | List Activities | 422 |
| `PUT /activities` | `upsertActivity()` | Upsert Activity | 422 |
| `DELETE /activities/{activity_id}` | `deleteActivity()` | Delete Activity | 404, 422 |
| `GET /activities/{activity_id}` | `getActivity()` | Get Activity | 404, 422 |
| `POST /activities/{activity_id}/unmerge` | `unmergeActivity()` | Unmerge Activity | 404, 409, 422 |
| `POST /crawl-jobs` | `triggerCrawl()` | Trigger Crawl | 409, 422 |
| `GET /crawl-jobs/{job_id}` | `getCrawlJob()` | Get Crawl Job | 404, 422 |
| `GET /health` | `getHealth()` | Health | - |
| `GET /raw/{source}` | `listRawItems()` | List Raw Items | 422 |
| `DELETE /raw/{source}/{native_id}` | `deleteRawItem()` | Delete Raw Item | 404, 422 |
| `GET /raw/{source}/{native_id}` | `getRawItem()` | Get Raw Item | 404, 422 |
| `GET /source-configs` | `listSourceConfigs()` | List Source Configs | - |
| `GET /source-configs/{source_id}` | `getSourceConfig()` | Get Source Config | 404, 422 |
| `PUT /source-configs/{source_id}` | `upsertSourceConfig()` | Upsert Source Config | 422 |
| `POST /source-configs/{source_id}/activate` | `activateSourceConfig()` | Activate Source | 404, 409, 422 |
| `POST /source-configs/{source_id}/deactivate` | `deactivateSourceConfig()` | Deactivate Source | 404, 422 |
| `PUT /source-configs/{source_id}/policy-status` | `updateSourceConfigPolicyStatus()` | Update Policy Status | 404, 422 |
