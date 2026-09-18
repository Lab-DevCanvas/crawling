# FE SDK — 사용법 + 코드젠·배포 파이프라인 + 상시 서버 검증

> **이 문서의 역할/범위**: FE가 `sdk/` 패키지(TypeScript SDK)를 설치해서 실제로 쓰는 방법(아래
> "FE 빠른 시작"), 그리고 그 패키지가 `openapi.json`으로부터 어떻게 코드젠되고 npm에 자동
> 배포되는지, 배포된 서버를 상시 검증하는 GitHub Actions 스케줄러가 무엇을 확인하는지를 다룬다.
> `openapi.json` 자체의 drift 검증(코드↔스펙)은 `tests/unit/test_openapi_spec.py`(파이썬 CI,
> `docs/testing.md` 참고)의 몫이다.
>
> **최종 갱신**: 2026-09-08

## FE 빠른 시작

패키지: [`@kang_the_conquoror/crawling-sdk`](https://www.npmjs.com/package/@kang_the_conquoror/crawling-sdk)
(npm, 인증 없이 설치 가능한 public 패키지).

```bash
npm install @kang_the_conquoror/crawling-sdk
```

```ts
import { listActivities, getActivity, ApiNotFoundError } from "@kang_the_conquoror/crawling-sdk";

// configure()는 선택이다 — 안 부르면 SDK에 내장된 기본값(현재 배포 서버, docs/deployment-gcp.md
// "팀원 접속 정보" 참고)으로 바로 동작한다. 다른 서버(로컬 개발/스테이징 등)를 쓰려면 앱 시작 시
// 한 번만 override:
// import { configure } from "@kang_the_conquoror/crawling-sdk";
// configure({ baseUrl: "http://34.59.75.165:8000" });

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
- **인증**: 이 API는 인증이 없다(`docs/deployment-gcp.md` "다음 단계" 참고) — `configure()`에
  토큰/쿠키 옵션이 없다. 인증이 추가되면 이 절과 `configure()` 시그니처가 함께 갱신된다.
- **baseUrl 기본값**: `configure()`를 호출하지 않아도 SDK 소스에 내장된 현재 배포 서버 주소로
  동작한다(`sdk/src/config.ts`의 `DEFAULT_BASE_URL`). 이 값은 배포 서버 IP가 바뀌면(ephemeral IP —
  `docs/deployment-gcp.md` 참고) SDK를 다시 배포해야 갱신된다.
- **버전**: `openapi.json`이 바뀌어 API가 바뀌면 SDK 버전도 자동으로 올라간다(아래 "npm 배포
  자동화" 참고) — FE는 `package.json`에서 원하는 시점에 `npm update`로 최신을 받으면 된다.

## 왜 완전 코드젠인가 (GraphNode `z_npm_sdk`와의 차이)

`GraphNode/z_npm_sdk`는 사람이 손으로 짠 TypeScript SDK다 — API가 바뀌면 사람(또는 에이전트)이
`openapi.yaml`과 SDK 양쪽을 읽고 손으로 맞춰야 했다(`GraphNode/docs/guides/Daily/20260222-openapi-sdk-sync.md`에
그 작업 기록이 남아있다). 이 저장소의 `sdk/`는 그 휴먼 개입을 없애기 위해 **처음부터 100% 코드젠**으로
만든다 — `sdk/src/generated/` 아래는 전부 스크립트 산출물이고 git에도 커밋하지 않는다
(`sdk/.gitignore`). 사람이 유지보수하는 파일은 `sdk/src/client.ts`, `config.ts`, `errors.ts`,
`index.ts`(코어 로직, API가 바뀐다고 바뀔 일이 거의 없는 뼈대)와 `scripts/gen-sdk.mjs`(생성 규칙 자체)뿐이다.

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
`index.ts`/`endpoints/*.ts`가 참조하는 타입이 SDK 소비자 쪽에서 깨지지 않게 한다(2026-09-08 발견).
`sdk/README.md`는 git에 커밋한다(`openapi.json`/`docs/api-reference.md`와 같은 "생성되지만
커밋하는" 관례).

## 에러 처리 · 재시도 (합의된 설계)

- `src/errors.ts`: `ApiNotFoundError`(404) / `ApiValidationError`(422) / `ApiConflictError`(409) /
  `ApiBadRequestError`(400) / `ApiServerError`(5xx) / `ApiNetworkError`(fetch 자체 실패) — 전부
  `ApiError` 베이스를 상속해 `instanceof`로 분기 가능.
- `src/client.ts`의 `request()`가 네트워크 실패와 5xx에 한해 지수 백오프로 최대 2회(기본값,
  `configure({ maxRetries })`로 조정 가능) 재시도한다. 4xx는 재시도해도 결과가 같으므로 즉시 던진다.

## npm 배포 자동화 (`.github/workflows/sdk-publish.yml`)

- 트리거: `main`에 `openapi.json` 또는 `sdk/**` 변경이 push될 때.
- 버전 판단: `sdk/scripts/semver-from-diff.mjs`가 `sdk/.openapi-snapshot.json`(직전 배포 시점의
  `openapi.json` 스냅샷)과 현재 `openapi.json`을 비교해 `major`(경로/필드 제거, optional→required,
  타입 변경) / `minor`(경로·필드 추가) / `patch`(그 외) / `skip`(변경 없음) / `initial`(최초 배포)을
  판단한다 — GraphNode `npm-deploy.yml`의 "항상 patch"보다 정교한 규칙.
- 배포 방식은 **OIDC Trusted Publisher**(`id-token: write` 권한) — `NPM_TOKEN` 같은 장기 시크릿을
  두지 않는다. `npm ci` 전에 `npm install -g npm@11`로 npm을 올린다 — `setup-node@v4`+node 20이
  기본 번들하는 npm(10.x)은 OIDC 인증 교환을 지원하지 않고, `npm@latest`(12.x부터)는 `engines`가
  node `^22.22.2` 이상을 요구해 이 워크플로의 node 20 러너와 맞지 않는다. OIDC를 지원하는 첫
  버전대(11.5+)이면서 node 20과도 호환되는 11 계열로 고정해서 쓴다.
- **provenance(sigstore 서명)는 끈다**(`npm publish --provenance=false`) — OIDC 인증 자체는
  비공개 저장소에서도 되지만, provenance는 npm이 공개 저장소에만 지원한다. `Lab-DevCanvas/crawling`은
  비공개라 provenance를 켠 채로는 인증까지 통과해도 마지막 배포 단계에서 항상 거부된다. 저장소를
  공개로 전환하면 다시 켤 수 있다 — SDK 배포 편의만으로 결정할 사안이 아니라 별도 논의 대상이다.
- **사전 준비(사람이 1회 해야 함)**: npmjs.com에서 `@kang_the_conquoror/crawling-sdk` 패키지에 이
  저장소(`Lab-DevCanvas/crawling`)의 `sdk-publish.yml` 워크플로를 Trusted Publisher로 등록해야
  실제 배포가 성공한다. 최초 1회는 사람이 로컬에서 `cd sdk && npm publish --access public`으로
  수동 배포해 패키지 자체를 만든 뒤, npm 패키지 설정(Settings → Publishing access)에서 Trusted
  Publisher를 추가하는 순서를 권장한다(npm이 아직 존재하지 않는 패키지에 대한 Trusted Publisher
  사전 등록을 항상 지원하지는 않기 때문).
  - **2FA 필수**: npm 계정에 2FA(또는 "Bypass 2FA" 권한이 있는 Granular Access Token)가 없으면
    `npm publish`가 `403 E403`으로 거부된다 — 계정 Settings → Two-Factor Authentication에서
    "Authorization and writes"를 켠 뒤 다시 시도하면 OTP 입력 후 정상 발행된다. GitHub Actions
    쪽 자동 배포(OIDC Trusted Publisher)는 이 제약과 무관 — 최초 수동 publish 1회에만 해당.
- 배포 성공 후 워크플로가 `sdk/.openapi-snapshot.json`과 `sdk/README.md`를 갱신해 다시 커밋한다
  (커밋 메시지에 `[skip ci]`를 붙여 자기 자신을 재트리거하지 않음 — GraphNode `npm-deploy.yml`과
  동일 관례).

## 상시 서버 검증 (`.github/workflows/server-verify.yml`)

- 매일 UTC 10:00(= KST 19:00, 두 번째 crawling cron이 KST 18시에 끝난 뒤) GitHub Actions에서 외부로
  실행된다 — VM 내부 cron이 아니라 외부에서 도는 이유: VM 자체가 죽으면 VM 내부 검증도 함께
  멈추므로 외부에서 감시해야 "서버가 죽었다"는 사실 자체를 알 수 있다.
- `scripts/verify_deployment.py`가 확인하는 것(하드 실패 — 실패 시 워크플로가 실패하고 GitHub
  Issue가 자동 생성됨):
  1. `GET /health` 200 확인
  2. `common_activities`에 최근 30시간 이내 `last_seen_at`을 가진 문서가 있는지(데이터가 계속
     쌓이는지 — cron이 멈췄으면 여기서 잡힌다)
  3. `common_activities`와 모든 `raw_*` 컬렉션에 저장 레벨 중복(동일 upsert 키 2건 이상)이 없는지 —
     `ActivityRepository`/`RawRepository`의 upsert 로직과 DB 유니크 인덱스가 실제로 작동하는지 실측
- 정보성 점검(실패시키지 않음, 로그만 남김): 제목이 같은데 `source`가 다른 문서 그룹을 찾아 보고한다.
  **의미적 교차출처 중복(같은 실제 활동이 여러 source로 중복 노출되는 문제)의 자동 병합 로직은 이
  저장소에 아직 구현돼 있지 않다** — `also_available_on`(`src/core/types/persistence/common_activity.py`)은
  항상 빈 배열이며, 이번 작업 범위는 "이 사실을 검증·문서화"까지다. 병합 알고리즘 자체의 설계/구현은
  별도 작업으로 남아 있다.

## 알려진 한계 (SDK/문서에도 동일하게 명시됨)

- 교차 출처 의미적 중복은 REQ-F-012로 자동 병합이 구현돼 있다(`src/core/services/dedup.py`,
  `docs/mongodb-schema.md` "교차 출처 병합" 절 참고) — `also_available_on`은 병합된 활동에서만
  채워지고, `GET /activities`는 기본적으로 흡수된 문서를 숨긴다(`include_merged=true`로 전체
  조회 가능). `sdk/README.md`의 "알려진 한계" 절에도 동일하게 적혀 있다.
- 이 API는 인증이 없다 — SDK도 토큰/쿠키 설정이 없다(`docs/deployment-gcp.md` "다음 단계"의
  `/crawl-jobs` 인증 항목 참고). 인증이 추가되면 SDK의 `configure()`에 인증 옵션을 추가해야 한다.
