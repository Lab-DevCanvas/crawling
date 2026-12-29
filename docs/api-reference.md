# taco-infocroll-api — API 레퍼런스

> **이 문서는 자동 생성됩니다.** `openapi.json`(저장소 루트)으로부터 `scripts/gen_api_docs.py`가 만든 파일이다 — 손으로 고치지 않는다. 코드가 바뀌면 `python scripts/gen_openapi_spec.py && python scripts/gen_api_docs.py`로 재생성한다(`tests/unit/test_openapi_spec.py`가 `openapi.json`과 실제 코드의 드리프트를 감지한다).

버전: `0.1.0`

## 엔드포인트

### `GET /accounts/fit-stats`

태그: accounts

운영자 전용 한국 날짜 기준 최근 30일 추천 집계.

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`FitStats`](#fitstats) |
| 401 | [`ProblemDetail`](#problemdetail) |
| 403 | [`ProblemDetail`](#problemdetail) |
| 503 | [`ProblemDetail`](#problemdetail) |

### `GET /accounts/me`

태그: accounts

지금 로그인한 계정. 역할도 여기서 읽는다.

토큰에 역할을 싣지 않는 이유: 싣으면 권한을 뺏어도 만료까지 그 토큰이 운영자로 남는다.

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`AccountRead`](#accountread) |
| 401 | [`ProblemDetail`](#problemdetail) |
| 404 | [`ProblemDetail`](#problemdetail) |
| 503 | [`ProblemDetail`](#problemdetail) |

### `PATCH /accounts/me`

태그: accounts

본인의 표시용 닉네임을 변경한다.

**요청 바디**: [`AccountUpdate`](#accountupdate)

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`AccountRead`](#accountread) |
| 400 | [`ProblemDetail`](#problemdetail) |
| 401 | [`ProblemDetail`](#problemdetail) |
| 409 | [`ProblemDetail`](#problemdetail) |
| 422 | [`ProblemDetail`](#problemdetail) |
| 503 | [`ProblemDetail`](#problemdetail) |

### `DELETE /accounts/me`

태그: accounts

본인의 계정·프로필·스냅샷·작업공간과 모든 세션을 삭제한다.

**응답**

| 상태 코드 | 응답 |
|---|---|
| 204 | - |
| 401 | [`ProblemDetail`](#problemdetail) |
| 404 | [`ProblemDetail`](#problemdetail) |
| 503 | [`ProblemDetail`](#problemdetail) |

### `POST /accounts/me/fit-counts`

태그: accounts

인증 후 공고와 계정 식별자 없이 추천 화면의 일별 합계를 갱신한다.

**요청 바디**: [`FitCounts`](#fitcounts)

**응답**

| 상태 코드 | 응답 |
|---|---|
| 204 | - |
| 401 | [`ProblemDetail`](#problemdetail) |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |
| 503 | [`ProblemDetail`](#problemdetail) |

### `GET /accounts/me/fit-history`

태그: accounts

본인의 최근 추천 행동과 저장 시각을 반환한다.

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`FitHistory`](#fithistory) |
| 401 | [`ProblemDetail`](#problemdetail) |
| 409 | [`ProblemDetail`](#problemdetail) |
| 422 | [`ProblemDetail`](#problemdetail) |
| 503 | [`ProblemDetail`](#problemdetail) |

### `POST /accounts/me/fit-history`

태그: accounts

본인의 공고 행동 한 건을 서버 시각으로 반영한다.

**요청 바디**: [`FitAction`](#fitaction)

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`FitHistory`](#fithistory) |
| 401 | [`ProblemDetail`](#problemdetail) |
| 409 | [`ProblemDetail`](#problemdetail) |
| 422 | [`ProblemDetail`](#problemdetail) |
| 503 | [`ProblemDetail`](#problemdetail) |

### `GET /accounts/me/home`

태그: accounts

홈 초기화에 필요한 본인 정보와 추천 후보를 한 번에 읽는다.

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`MemberHomeRead`](#memberhomeread) |
| 401 | [`ProblemDetail`](#problemdetail) |
| 503 | [`ProblemDetail`](#problemdetail) |

### `GET /accounts/me/profile`

태그: accounts

프로필을 읽는다. 아직 만들지 않았으면 **빈 프로필**이 나온다(없음도 정상 상태다).

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`ProfileRead`](#profileread) |
| 401 | [`ProblemDetail`](#problemdetail) |
| 503 | [`ProblemDetail`](#problemdetail) |

### `PUT /accounts/me/profile`

태그: accounts

프로필을 **통째로** 바꾼다.

부분 수정이 아닌 이유: 부분 수정은 "비운 것"과 "안 보낸 것"을 가릴 수 없고, 그러면 사용자가
지운 값이 남는다. 보내지 않은 묶음은 빈 값으로 저장된다.

**요청 바디**: [`ProfileUpdate`](#profileupdate)

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`ProfileRead`](#profileread) |
| 400 | [`ProblemDetail`](#problemdetail) |
| 401 | [`ProblemDetail`](#problemdetail) |
| 409 | [`ProblemDetail`](#problemdetail) |
| 422 | [`ProblemDetail`](#problemdetail) |
| 503 | [`ProblemDetail`](#problemdetail) |

### `DELETE /accounts/me/profile`

태그: accounts

프로필만 지운다 — 계정과 세션은 남는다(탈퇴는 아직 범위 밖이다).

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`ProfileDeleteResponse`](#profiledeleteresponse) |
| 401 | [`ProblemDetail`](#problemdetail) |
| 503 | [`ProblemDetail`](#problemdetail) |

### `GET /accounts/me/workspace`

태그: accounts

로그인한 계정의 저장 목록·지원 계획·채팅을 읽는다.

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`WorkspaceRead`](#workspaceread) |
| 401 | [`ProblemDetail`](#problemdetail) |
| 503 | [`ProblemDetail`](#problemdetail) |

### `PUT /accounts/me/workspace`

태그: accounts

다른 탭의 변경을 덮어쓰지 않고 본인 작업공간을 저장한다.

**요청 바디**: [`WorkspaceUpdate`](#workspaceupdate)

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`WorkspaceRead`](#workspaceread) |
| 401 | [`ProblemDetail`](#problemdetail) |
| 409 | [`ProblemDetail`](#problemdetail) |
| 422 | [`ProblemDetail`](#problemdetail) |
| 503 | [`ProblemDetail`](#problemdetail) |

### `GET /activities`

태그: activities

List Activities

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `source` | query | 아니오 | `string` 또는 `null` | 예: 'linkareer', 'bokjiro' |
| `category` | query | 아니오 | `string` 또는 `null` | 예: 'contest', 'youth-policy'(8종 카테고리 체계) |
| `main_category` | query | 아니오 | [`MainCategory`](#maincategory) 또는 `null` | 탐색 대분류 |
| `sub_categories` | query | 아니오 | array of `string` 또는 `null` | 중분류 코드 반복 지정 시 하나 이상 일치 |
| `period_status` | query | 아니오 | `string` 또는 `null` | ongoing | upcoming | always_open | unknown |
| `include_merged` | query | 아니오 | `boolean` | 기본값 False는 다른 문서에 흡수된 복제본을 목록에서 숨긴다(병합의 목적). True로 주면 복제본까지 전부 보여준다(운영자가 병합 현황을 점검하거나 원복 대상을 찾을 때 사용 — 기존 API 소비자 입장에서는 동작 변화 없음, 기본값이 False라 명시적으로 켜야만 보임). |
| `include_unpublished` | query | 아니오 | `boolean` | 기본값 False는 publish_status가 PUBLISHED인 문서만 보여준다(정제 신뢰도가 임계값 미만이거나 정제할 원문이 없어 REVIEW_REQUIRED로 표시된 문서, 관리자가 수동으로 HIDDEN 지정한 문서는 숨김). **동작 변경 주의**: 정제 배치가 실행된 이후에는 이 필터로 GET /activities의 노출 건수가 이전보다 줄어들 수 있다(REVIEW_REQUIRED 판정을 받은 문서만큼). True로 주면 관리자가 전체(REVIEW_REQUIRED/HIDDEN 포함)를 본다. |
| `page` | query | 아니오 | `integer` | - |
| `page_size` | query | 아니오 | `integer` | - |

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`ActivityListResponse`](#activitylistresponse) |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |

### `PUT /activities`

태그: activities

생성/수정을 겸하는 upsert. (source, source_native_id)가 같으면 기존 문서를 갱신한다.

**요청 바디**: [`ActivityCreate`](#activitycreate)

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`ActivityRead`](#activityread) |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |

### `GET /activities/browse`

태그: activities

공개 공고 카드와 분류명. 제목·기관·요약에서 검색어를 찾는다. 기본은 마감 제외, 오늘 신규는 최초 수집일 기준.

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `main_category` | query | 아니오 | [`MainCategory`](#maincategory) 또는 `null` | 탐색 대분류 |
| `sub_categories` | query | 아니오 | array of `string` 또는 `null` | 중분류 코드 반복 지정 시 하나 이상 일치 |
| `page` | query | 아니오 | `integer` | - |
| `page_size` | query | 아니오 | `integer` | - |
| `include_expired` | query | 아니오 | `boolean` | - |
| `today_only` | query | 아니오 | `boolean` | - |
| `keyword` | query | 아니오 | `string` 또는 `null` | 제목·기관·요약 부분 일치 |

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`BrowseResponse`](#browseresponse) |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |

### `GET /activities/calendar`

태그: activities

달력용 공개 공고를 공모전·정책·대외활동·채용별 최대 25건씩 제공한다.

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`ActivityListResponse`](#activitylistresponse) |

### `GET /activities/home`

태그: activities

최근 공고 100건과 오늘 신규 공고 첫 20건 및 각 전체 건수.

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`HomeResponse`](#homeresponse) |

### `GET /activities/review-queue`

태그: activities

publish_status가 REVIEW_REQUIRED인 문서만 모은 관리자 품질 검토 큐. 이
라우트는 `/{activity_id}`보다 먼저 등록해야 한다 — 안 그러면 FastAPI가 "review-queue"
문자열을 `activity_id` 경로 파라미터로 매칭해버린다(경로 순서에 의존하는 부분이라 실수로
옮기지 않도록 주의).

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `page` | query | 아니오 | `integer` | - |
| `page_size` | query | 아니오 | `integer` | - |

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`ActivityListResponse`](#activitylistresponse) |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |

### `GET /activities/search`

태그: activities

웹 화면과 AI Agent가 함께 쓰는 공개 검색 API. `GET /activities`(오프셋
페이지네이션, FE SDK가 이미 코드젠으로 소비 중)와 별개 엔드포인트다 — 커서 페이지네이션으로
전환하면 기존 `page`/`page_size` 계약이 깨지므로 검색 전용 경로를 따로 둔다
(`docs/mongodb-schema.md`의 "`GET /activities/search` — `GET /activities`와 별개의
엔드포인트" 절 참고). `/{activity_id}`보다
먼저 등록해야 한다 — 안 그러면 FastAPI가 "search" 문자열을 activity_id 경로 파라미터로
매칭해버린다(`review-queue`와 동일한 이유). `InvalidCursorError`(400)는 여기서 잡지 않는다 —
`AppError` 서브클래스라 중앙 핸들러(src/api/errors/handlers.py)가 자동으로 변환한다.

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `query` | query | 아니오 | `string` 또는 `null` | 검색어 — 제목/기관명/요약 대상(검색용 텍스트 색인 사용) |
| `category` | query | 아니오 | `string` 또는 `null` | 예: 'contest', 'youth-policy'(8종 카테고리 체계) |
| `main_category` | query | 아니오 | [`MainCategory`](#maincategory) 또는 `null` | 탐색 대분류 |
| `sub_categories` | query | 아니오 | array of `string` 또는 `null` | 중분류 코드 반복 지정 시 하나 이상 일치 |
| `region` | query | 아니오 | `string` 또는 `null` | 표준 지역 코드, 예: 'SEOUL' |
| `deadline_before` | query | 아니오 | `string` 또는 `null` | ISO 날짜(YYYY-MM-DD) — 이 날짜 이전(포함)에 마감하는 공고만 |
| `deadline_after` | query | 아니오 | `string` 또는 `null` | ISO 날짜(YYYY-MM-DD) — 이 날짜 이후(포함)에 마감하는 공고만 |
| `eligibility` | query | 아니오 | `string` 또는 `null` | 자격조건 필드 유형(age|region|education|employment|income|date) — 해당 유형의 구조화된 조건을 가진 공고만 걸러낸다. 실제 자격 충족 여부 판정은 이 API의 범위가 아니다. |
| `include_unpublished` | query | 아니오 | `boolean` | 기본값 False는 PUBLISHED만 노출한다. True(미게시 문서 포함)는 관리자 전용. |
| `cursor` | query | 아니오 | `string` 또는 `null` | 이전 응답의 next_cursor 값. 없으면 첫 페이지. |
| `limit` | query | 아니오 | `integer` | - |

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`ActivitySearchResponse`](#activitysearchresponse) |
| 400 | [`ProblemDetail`](#problemdetail) |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |

### `GET /activities/{activity_id}`

태그: activities

Get Activity

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `activity_id` | path | 예 | `string` | - |

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`ActivityRead`](#activityread) |
| 404 | [`ProblemDetail`](#problemdetail) |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |

### `DELETE /activities/{activity_id}`

태그: activities

Delete Activity

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `activity_id` | path | 예 | `string` | - |

**응답**

| 상태 코드 | 응답 |
|---|---|
| 204 | - |
| 404 | [`ProblemDetail`](#problemdetail) |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |

### `PATCH /activities/{activity_id}/publish-status`

태그: activities

관리자가 품질 검토 화면에서 publish_status를 수동으로 지정한다. 품질 게이트
(정제 배치)는 PUBLISHED/REVIEW_REQUIRED만 자동으로 매기므로, HIDDEN 지정과 REVIEW_REQUIRED ->
PUBLISHED 승인은 이 경로로만 가능하다.

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `activity_id` | path | 예 | `string` | - |

**요청 바디**: [`ActivityPublishStatusUpdate`](#activitypublishstatusupdate)

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`ActivityRead`](#activityread) |
| 400 | [`ProblemDetail`](#problemdetail) |
| 404 | [`ProblemDetail`](#problemdetail) |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |

### `POST /activities/{activity_id}/unmerge`

태그: activities

자동 병합(다른 문서에 흡수됨)이 잘못됐을 때 운영자가 분리한다(원복). 원복 후 이 문서는
`merged_into`가 사라져 일반 `GET /activities`(기본값)에도 다시 나타난다.

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `activity_id` | path | 예 | `string` | - |

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`ActivityRead`](#activityread) |
| 404 | [`ProblemDetail`](#problemdetail) |
| 409 | [`ProblemDetail`](#problemdetail) |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |

### `POST /ai/interest-similarities`

태그: ai

공개 공고와 사전 생성 관심사 벡터의 유사도를 조회한다.

**요청 바디**: [`InterestSimilarityRequest`](#interestsimilarityrequest)

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`InterestSimilarityResponse`](#interestsimilarityresponse) |
| 422 | [`ProblemDetail`](#problemdetail) |
| 429 | [`ProblemDetail`](#problemdetail) |
| 503 | [`ProblemDetail`](#problemdetail) |

### `POST /ai/search`

태그: ai

공개 공고를 검색하여 근거 있는 추천·비교·지원 계획을 반환한다.

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `accept` | header | 아니오 | `string` | - |

**요청 바디**: [`AISearchRequest`](#aisearchrequest)

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`AISearchResponse`](#aisearchresponse) |
| 422 | [`ProblemDetail`](#problemdetail) |
| 429 | [`ProblemDetail`](#problemdetail) |
| 503 | [`ProblemDetail`](#problemdetail) |

### `POST /auth/logout`

태그: auth

이 기기의 로그인만 끊는다. 다른 기기는 그대로 남는다.

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`LogoutResponse`](#logoutresponse) |
| 401 | [`ProblemDetail`](#problemdetail) |
| 503 | [`ProblemDetail`](#problemdetail) |

### `POST /auth/logout-all`

태그: auth

모든 기기의 로그인을 끊는다 — 토큰이 샜다고 판단했을 때 쓰는 통로다.

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`LogoutResponse`](#logoutresponse) |
| 401 | [`ProblemDetail`](#problemdetail) |
| 503 | [`ProblemDetail`](#problemdetail) |

### `POST /auth/refresh`

태그: auth

Refresh 토큰으로 새 토큰 두 개를 받는다.

갱신을 별도 엔드포인트로 둔 이유: 요청 처리 중에 토큰을 응답에 끼워 주면 **모든 응답이**
토큰을 실을 수 있게 되어 생성되는 클라이언트 타입이 지저분해지고, 브라우저가 매 응답마다
토큰이 왔는지 확인해야 한다.

Refresh 토큰을 **쿠키에서 먼저** 찾고, 없으면 바디에서 받는다. 바디를 계속 받는 이유:
브라우저가 아닌 호출자는 쿠키를 갖지 않으므로, 쿠키만 받으면 그쪽의 갱신 경로가 사라진다.
어디서 찾는지는 `transport.py`가 소유한다 — 그 자리가 하나여야 실어 오는 방식을 바꿀 때
한 곳만 고친다.

**요청 바디**: [`RefreshRequest`](#refreshrequest)

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`TokenPairResponse`](#tokenpairresponse) |
| 401 | [`ProblemDetail`](#problemdetail) |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |
| 503 | [`ProblemDetail`](#problemdetail) |

### `GET /auth/{provider}/callback`

태그: auth

제공자가 돌려준 코드를 ID 토큰으로 바꿔 로그인을 끝낸다.

바꾼 뒤에는 **ID 토큰을 받는 길과 같은 경로**를 쓴다 — 검증·계정 생성·토큰 발급을 두 벌로
만들지 않는다.

토큰을 **몸통으로 돌려주지 않고 쿠키로만** 준다. 이 응답은 브라우저가 받는 리다이렉트이고,
주소나 화면에 토큰을 담으면 주소창·이력·리퍼러에 남는다.

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `provider` | path | 예 | [`ProviderPath`](#providerpath) | - |
| `code` | query | 예 | `string` | - |
| `state` | query | 예 | `string` | - |

**응답**

| 상태 코드 | 응답 |
|---|---|
| 307 | - |
| 401 | [`ProblemDetail`](#problemdetail) |
| 409 | [`ProblemDetail`](#problemdetail) |
| 422 | [`ProblemDetail`](#problemdetail) |
| 503 | [`ProblemDetail`](#problemdetail) |

### `POST /auth/{provider}/login`

태그: auth

제공자가 발급한 증명을 검증해 계정을 열고 토큰 두 개를 발급한다.

계정이 없으면 이 요청에서 만들어진다 — 회원가입은 별도 절차가 아니다.

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `provider` | path | 예 | [`ProviderPath`](#providerpath) | - |

**요청 바디**: [`LoginRequest`](#loginrequest)

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`TokenPairResponse`](#tokenpairresponse) |
| 401 | [`ProblemDetail`](#problemdetail) |
| 409 | [`ProblemDetail`](#problemdetail) |
| 422 | [`ProblemDetail`](#problemdetail) |
| 503 | [`ProblemDetail`](#problemdetail) |

### `GET /auth/{provider}/start`

태그: auth

사용자를 제공자의 로그인 화면으로 보낸다.

이 경로가 필요한 이유는 머리말의 표에 있다 — 프런트가 스스로 로그인하지 않는 동안 사용자를
제공자로 보내는 주체가 없다.

설정이 비면 **503으로 거절한다.** 조용히 넘기면 사용자가 제공자 화면에서 "잘못된 요청"을
보게 되고, 그 화면은 우리 설정이 비었다는 사실을 말해 주지 않는다.

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `provider` | path | 예 | [`ProviderPath`](#providerpath) | - |

**응답**

| 상태 코드 | 응답 |
|---|---|
| 307 | - |
| 422 | [`ProblemDetail`](#problemdetail) |
| 503 | [`ProblemDetail`](#problemdetail) |

### `GET /categories`

태그: activities

대분류별 공개 공고 수와 중분류별 건수. 한 공고가 여러 중분류에 포함될 수 있다.

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`CategoriesResponse`](#categoriesresponse) |

### `POST /crawl-jobs`

태그: crawl-jobs

수동 수집 트리거. **쓰지 않는다 — 오케스트레이터가 같은 일을 한다.**

## 왜 이 경로가 더 위험한가

수집을 **API 컨테이너 안에서** 돌린다. 수집이 쓰는 메모리가 그 컨테이너의 몫에서 나가므로,
큰 소스 하나가 사용자 API를 함께 죽일 수 있다. 지금 쓰는 수집은 그것을 막으려고 소스마다
컨테이너를 따로 띄우고 상한을 준다 — 이 저장소에는 수집이 기계 메모리를 모두 먹어 **기계가
통째로 응답 불능이 된** 기록이 있고, 그 분리가 그 사고의 결과다.

인증도 없다. 아무나 수집을 돌릴 수 있고, 그것은 대상 사이트에 요청을 보내는 일이다.

## 왜 지금 지우지 않는가

오케스트레이터의 DAG는 아직 **멈춘 상태로 태어난다**(전환 중에 수집이 두 번 도는 것을 막기
위해서다). 그 사이에 이 경로까지 없으면 손으로 수집을 돌릴 수단이 하나도 남지 않는다.
DAG를 켜는 커밋에서 함께 지운다 — 그 짝은 설계 문서 8절이 소유한다.

**요청 바디**: [`CrawlJobCreate`](#crawljobcreate)

**응답**

| 상태 코드 | 응답 |
|---|---|
| 202 | [`CrawlJobRead`](#crawljobread) |
| 409 | [`ProblemDetail`](#problemdetail) |
| 422 | [`ProblemDetail`](#problemdetail) |

### `GET /crawl-jobs/failures`

태그: crawl-jobs

수집 회차에서 저장되지 못한 항목의 기록을 최신순으로 돌려준다(보관 30일).

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `source` | query | 아니오 | `string` 또는 `null` | 이 소스의 기록만. 생략하면 전체 |
| `limit` | query | 아니오 | `integer` | 최대 건수 |

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`CollectionFailureListResponse`](#collectionfailurelistresponse) |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |

### `GET /crawl-jobs/{job_id}`

태그: crawl-jobs

Get Crawl Job

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `job_id` | path | 예 | `string` | - |

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`CrawlJobRead`](#crawljobread) |
| 404 | [`ProblemDetail`](#problemdetail) |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |

### `GET /dashboard/sources`

태그: dashboard

등록된 전체 소스의 운영 상태 요약을 한 번에 반환한다(소스별 상태를 한눈에 보는 운영
대시보드용).

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`DashboardSourcesResponse`](#dashboardsourcesresponse) |

### `GET /health`

태그: meta

서버가 요청을 처리할 수 있는 상태인지와 실행 환경 이름을 반환한다.

**검색 조합을 조립할 수 없으면 실패한다.** 그 확인은 기동 때 한 번 돌고 결과만 여기서 읽는다
(이 경로는 여전히 데이터베이스·외부 API를 건드리지 않는다). 이 자리에서 실패시키는 이유:
배포 판정이 health를 보기 때문이다 — 설정이 깨진 배포가 "성공"으로 남으면 아무도 모른다.
프로세스를 죽이지 않는 이유는 그 반대쪽이다(`src/api/main.py`의 수명 훅 주석).

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`HealthResponse`](#healthresponse) |

### `GET /marketing/cards/{name}`

태그: marketing

카드 한 장. 없으면 없다고 답한다 — 만들어 주지 않는다.

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `name` | path | 예 | `string` | - |

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | - |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |

### `GET /metrics/summary`

태그: metrics

Get Metrics Summary

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`MetricsSummaryResponse`](#metricssummaryresponse) |

### `GET /raw/{source}`

태그: raw

List Raw Items

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `source` | path | 예 | [`RawSource`](#rawsource) | - |
| `page` | query | 아니오 | `integer` | - |
| `page_size` | query | 아니오 | `integer` | - |

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`RawListResponse`](#rawlistresponse) |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |

### `GET /raw/{source}/{native_id}`

태그: raw

`native_id`의 현재(최신) 원본 문서를 그 소스의 응답 모델로 반환한다 — 응답 스키마는
`source` 값으로 갈라지는 판별 유니온이라 소스별 필드가 openapi에 그대로 드러난다.

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `source` | path | 예 | [`RawSource`](#rawsource) | - |
| `native_id` | path | 예 | `string` | - |

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | `any` |
| 404 | [`ProblemDetail`](#problemdetail) |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |

### `DELETE /raw/{source}/{native_id}`

태그: raw

잘못 수집된 원본 항목 하나를 수동으로 삭제한다(생성/수정 API는 없음 — 위 모듈 docstring 참고).

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `source` | path | 예 | [`RawSource`](#rawsource) | - |
| `native_id` | path | 예 | `string` | - |

**응답**

| 상태 코드 | 응답 |
|---|---|
| 204 | - |
| 404 | [`ProblemDetail`](#problemdetail) |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |

### `POST /raw/{source}/{native_id}/restore/{version}`

태그: raw

롤백 — `native_id`를 과거 `version`의 내용으로 되돌린다. 되돌리기 전 현재(최신)
상태는 자동으로 버전 이력에 보관되므로 이 복원 자체도 되돌릴 수 있다(RawRepository.
restore_version() 설계 참고). 존재하지 않는 native_id/version 조합이면 404.

**주의**: raw를 되돌려도 `common_activities`의 정제 결과는 자동으로 재계산되지 않는다 —
다음 정제 배치 실행 시 content_hash 변경이 감지되어 자동으로 재추출된다
(docs/mongodb-schema.md 참고).

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `source` | path | 예 | [`RawSource`](#rawsource) | - |
| `native_id` | path | 예 | `string` | - |
| `version` | path | 예 | `integer` | - |

**응답**

| 상태 코드 | 응답 |
|---|---|
| 204 | - |
| 404 | [`ProblemDetail`](#problemdetail) |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |

### `GET /raw/{source}/{native_id}/versions`

태그: raw

롤백 지원 API — `native_id`의 과거 버전 이력을 오래된 순으로 반환한다(현재 최신
버전은 `GET /raw/{source}/{native_id}`로 따로 조회). 관리자가 여기서 되돌릴 `version` 번호를
골라 아래 restore 엔드포인트를 호출한다.

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `source` | path | 예 | [`RawSource`](#rawsource) | - |
| `native_id` | path | 예 | `string` | - |

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`RawVersionListResponse`](#rawversionlistresponse) |
| 404 | [`ProblemDetail`](#problemdetail) |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |

### `GET /source-configs`

태그: source-configs

List Source Configs

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`SourceConfigListResponse`](#sourceconfiglistresponse) |

### `GET /source-configs/{source_id}`

태그: source-configs

Get Source Config

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `source_id` | path | 예 | `string` | - |

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`SourceConfigRead`](#sourceconfigread) |
| 404 | [`ProblemDetail`](#problemdetail) |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |

### `PUT /source-configs/{source_id}`

태그: source-configs

등록·수정 공통. 신규 소스면 `policy_status=PENDING`/`enabled=false`로 생성된다 —
승인·활성화는 별도 엔드포인트(POST .../activate)로만 가능하다.

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `source_id` | path | 예 | `string` | - |

**요청 바디**: [`SourceConfigCreate`](#sourceconfigcreate)

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`SourceConfigRead`](#sourceconfigread) |
| 422 | [`ProblemDetail`](#problemdetail) |

### `POST /source-configs/{source_id}/activate`

태그: source-configs

`enabled=true`로 전환한다 — `policy_status`가 `APPROVED`일 때만 허용된다(그 외는 409).

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `source_id` | path | 예 | `string` | - |

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`SourceConfigRead`](#sourceconfigread) |
| 404 | [`ProblemDetail`](#problemdetail) |
| 409 | [`ProblemDetail`](#problemdetail) |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |

### `POST /source-configs/{source_id}/deactivate`

태그: source-configs

`enabled=false`로 전환한다 — 정책 상태와 무관하게 언제든 가능하다.

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `source_id` | path | 예 | `string` | - |

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`SourceConfigRead`](#sourceconfigread) |
| 404 | [`ProblemDetail`](#problemdetail) |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |

### `PUT /source-configs/{source_id}/policy-status`

태그: source-configs

Update Policy Status

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `source_id` | path | 예 | `string` | - |

**요청 바디**: [`PolicyStatusUpdate`](#policystatusupdate)

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | [`SourceConfigRead`](#sourceconfigread) |
| 404 | [`ProblemDetail`](#problemdetail) |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |

## 스키마

### `AISearchRequest`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `conversation_id` | `string` 또는 `null` | 아니오 | - |
| `filters` | [`SearchFilters`](#searchfilters) | 아니오 | - |
| `history` | array of [`SearchHistory`](#searchhistory) | 아니오 | - |
| `limit` | `integer` | 아니오 | - |
| `message` | `string` | 예 | - |
| `message_id` | `string` 또는 `null` | 아니오 | - |
| `previous_result_ids` | array of `string` | 아니오 | - |
| `profile` | [`SearchProfile`](#searchprofile) 또는 `null` | 아니오 | - |

### `AISearchResponse`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `answer` | `string` | 예 | - |
| `as_of` | `string` | 예 | - |
| `citations` | array of [`Evidence`](#evidence) | 예 | - |
| `claims` | array of [`GroundedClaim`](#groundedclaim) | 예 | - |
| `clarifying_question` | `string` 또는 `null` | 예 | - |
| `comparisons` | array of [`Comparison`](#comparison) | 예 | - |
| `interpreted_filters` | [`SearchFilters`](#searchfilters) | 예 | - |
| `mode` | `string` | 예 | - |
| `plan` | array of [`PlanStep`](#planstep) | 예 | - |
| `request_id` | `string` | 예 | - |
| `results` | array of [`SearchCard`](#searchcard) | 예 | - |
| `retrieval_mode` | `string` | 예 | - |
| `status` | `string` | 예 | - |
| `warnings` | array of `string` | 예 | - |

### `AccountRead`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `account_id` | `string` | 예 | - |
| `created_at` | `string` | 예 | - |
| `email` | `string` 또는 `null` | 예 | - |
| `last_login_at` | `string` 또는 `null` | 예 | - |
| `nickname` | `string` 또는 `null` | 아니오 | - |
| `provider` | [`IdentityProvider`](#identityprovider) | 예 | - |
| `role` | [`Role`](#role) | 예 | - |

### `AccountUpdate`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `nickname` | `string` | 예 | - |

### `ActivityCard`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `also_available_on` | array of [`CrossSourceRef`](#crosssourceref) | 아니오 | 이 활동을 볼 수 있는 다른 출처 목록(교차 출처 병합용 필드). src/core/services/refinement/dedup.py의 find_duplicate_candidates()가 자동으로 중복을 판정해 흡수하는 쪽(primary) 문서에 채운다 — src/core/types/persistence/common_activity.py의 also_available_on 설명 참고. 병합된 적 없는 활동은 기본값인 빈 리스트다. |
| `application_url` | `string` 또는 `null` | 아니오 | - |
| `category` | `string` | 예 | 대분류 — 허용값의 유일 진실은 src/core/services/refinement/categorization.py의 CATEGORY_CHOICES다(contest/activity/job/internship/scholarship/youth-policy/housing/startup-support). 재분류 배치가 아직 닿지 않은 문서에는 그 이전 체계의 값('government-policy' 등)이 남아 있을 수 있다. |
| `collected_content` | [`CollectedContent`](#collectedcontent) 또는 `null` | 아니오 | - |
| `detail_url` | `string` 또는 `null` | 아니오 | 원본 상세 페이지 URL |
| `eligibility_confidence` | `number` 또는 `null` | 아니오 | - |
| `eligibility_rule` | [`EligibilityRule`](#eligibilityrule) 또는 `null` | 아니오 | - |
| `first_collected_at` | `string` | 예 | - |
| `id` | `string` | 예 | - |
| `last_seen_at` | `string` | 예 | - |
| `main_category` | [`MainCategory`](#maincategory) 또는 `null` | 아니오 | - |
| `period_end` | `string` 또는 `null` | 아니오 | 종료일(ISO), 없으면 None |
| `period_start` | `string` 또는 `null` | 아니오 | 시작일(ISO), 없으면 None |
| `period_status` | `string` | 예 | ongoing | upcoming | always_open | unknown | expired |
| `raw_period_text` | `string` 또는 `null` | 아니오 | 원본 기간 텍스트(검증용 원본 보존) |
| `regions` | array of `string` | 아니오 | - |
| `source` | `string` | 예 | 데이터 출처(collector의 source 값, 예: 'linkareer', 'bokjiro') |
| `source_native_id` | `string` | 예 | 출처 사이트 원본 ID(문자열로 통일 보관) |
| `sub_categories` | array of `string` | 아니오 | - |
| `summary` | `string` 또는 `null` | 아니오 | 내용 요약(각 소스의 설명/요약 필드에서 매핑) |
| `title` | `string` | 예 | 활동/공고 이름 |

### `ActivityCreate`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `also_available_on` | array of [`CrossSourceRef`](#crosssourceref) | 아니오 | 이 활동을 볼 수 있는 다른 출처 목록(교차 출처 병합용 필드). src/core/services/refinement/dedup.py의 find_duplicate_candidates()가 자동으로 중복을 판정해 흡수하는 쪽(primary) 문서에 채운다 — src/core/types/persistence/common_activity.py의 also_available_on 설명 참고. 병합된 적 없는 활동은 기본값인 빈 리스트다. |
| `category` | `string` | 예 | 대분류 — 허용값의 유일 진실은 src/core/services/refinement/categorization.py의 CATEGORY_CHOICES다(contest/activity/job/internship/scholarship/youth-policy/housing/startup-support). 재분류 배치가 아직 닿지 않은 문서에는 그 이전 체계의 값('government-policy' 등)이 남아 있을 수 있다. |
| `detail_url` | `string` 또는 `null` | 아니오 | 원본 상세 페이지 URL |
| `period_end` | `string` 또는 `null` | 아니오 | 종료일(ISO), 없으면 None |
| `period_start` | `string` 또는 `null` | 아니오 | 시작일(ISO), 없으면 None |
| `period_status` | `string` | 예 | ongoing | upcoming | always_open | unknown | expired |
| `raw_period_text` | `string` 또는 `null` | 아니오 | 원본 기간 텍스트(검증용 원본 보존) |
| `source` | `string` | 예 | 데이터 출처(collector의 source 값, 예: 'linkareer', 'bokjiro') |
| `source_native_id` | `string` | 예 | 출처 사이트 원본 ID(문자열로 통일 보관) |
| `summary` | `string` 또는 `null` | 아니오 | 내용 요약(각 소스의 설명/요약 필드에서 매핑) |
| `title` | `string` | 예 | 활동/공고 이름 |

### `ActivityListResponse`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `items` | array of [`ActivityRead`](#activityread) | 예 | - |
| `total` | `integer` | 예 | - |

### `ActivityMode`

_필드 없음_

### `ActivityPublishStatusUpdate`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `publish_status` | `string` | 예 | PUBLISHED | REVIEW_REQUIRED | HIDDEN 중 하나. 그 외 값은 400으로 거부된다. |

### `ActivityRead`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `also_available_on` | array of [`CrossSourceRef`](#crosssourceref) | 아니오 | 이 활동을 볼 수 있는 다른 출처 목록(교차 출처 병합용 필드). src/core/services/refinement/dedup.py의 find_duplicate_candidates()가 자동으로 중복을 판정해 흡수하는 쪽(primary) 문서에 채운다 — src/core/types/persistence/common_activity.py의 also_available_on 설명 참고. 병합된 적 없는 활동은 기본값인 빈 리스트다. |
| `application` | [`ApplicationInfo`](#applicationinfo) 또는 `null` | 아니오 | AI가 추출한 지원 정보 |
| `application_url` | `string` 또는 `null` | 아니오 | 수집 시점에 확인한 홈페이지 지원 URL(없거나 미확인이면 null) |
| `benefits` | array of [`BenefitItem`](#benefititem) | 아니오 | AI가 추출한 혜택 목록 |
| `category` | `string` | 예 | 대분류 — 허용값의 유일 진실은 src/core/services/refinement/categorization.py의 CATEGORY_CHOICES다(contest/activity/job/internship/scholarship/youth-policy/housing/startup-support). 재분류 배치가 아직 닿지 않은 문서에는 그 이전 체계의 값('government-policy' 등)이 남아 있을 수 있다. |
| `category_classified_at` | `string` 또는 `null` | 아니오 | 카테고리가 마지막으로 재분류된 시각(UTC) |
| `category_confidence` | `number` 또는 `null` | 아니오 | AI 카테고리 재분류 신뢰도(0~1) |
| `collected_content` | [`CollectedContent`](#collectedcontent) 또는 `null` | 아니오 | 원문에서 직접 수집한 설명과 조건 |
| `detail_url` | `string` 또는 `null` | 아니오 | 원본 상세 페이지 URL |
| `eligibility_classified_at` | `string` 또는 `null` | 아니오 | 자격조건이 마지막으로 구조화된 시각(UTC) |
| `eligibility_confidence` | `number` 또는 `null` | 아니오 | 자격조건 구조화 신뢰도(0~1) |
| `eligibility_rule` | [`EligibilityRule`](#eligibilityrule) 또는 `null` | 아니오 | AI가 구조화한 자격조건 규칙 |
| `embedding` | array of `number` 또는 `null` | 아니오 | 의미 검색용 임베딩 벡터 — 아직 값을 채우는 코드가 없어 항상 null인 예약 필드다. 임베딩 생성은 문서마다 AI 호출 비용이 들기 때문에 별도 결정 전까지 켜지 않는다(src/core/types/persistence/common_activity.py의 'embedding' 설명 참고). |
| `first_collected_at` | `string` | 예 | 이 문서가 최초로 저장된 시각(UTC) |
| `id` | `string` | 예 | Mongo _id를 문자열로 변환한 값 |
| `last_seen_at` | `string` | 예 | 가장 최근 수집에서 이 문서가 갱신된 시각(UTC) |
| `main_category` | [`MainCategory`](#maincategory) 또는 `null` | 아니오 | 탐색 대분류 |
| `merge_confidence` | `number` 또는 `null` | 아니오 | 병합 판정 신뢰도(제목 유사도, 0~1) |
| `merged_at` | `string` 또는 `null` | 아니오 | 병합된 시각(UTC) |
| `merged_into` | `string` 또는 `null` | 아니오 | 이 문서가 흡수된 대상의 opportunity_id — 있으면 이 문서는 복제본 |
| `opportunity_id` | `string` | 예 | f'{source}:{source_native_id}' 형태의 소스 무관 단일 안정 식별자 — 서버가 계산해서 채운다(클라이언트가 PUT으로 값을 보내도 무시되고 항상 source+source_native_id로 재계산된다). first_collected_at/last_seen_at과 같은 이유로 ActivityBase가 아니라 여기에만 있다 — 클라이언트가 직접 입력하는 값이 아니라 서버가 관리하는 값이기 때문. |
| `organization` | [`OrganizationInfo`](#organizationinfo) 또는 `null` | 아니오 | AI가 추출한 주관기관 정보 |
| `period_end` | `string` 또는 `null` | 아니오 | 종료일(ISO), 없으면 None |
| `period_start` | `string` 또는 `null` | 아니오 | 시작일(ISO), 없으면 None |
| `period_status` | `string` | 예 | ongoing | upcoming | always_open | unknown | expired |
| `processing_version` | `integer` | 아니오 | 이 문서를 만든 수집·정규화 파이프라인(normalize_item())의 버전 — 정제 배치 결과 버전인 refinement_version과는 다른 축. |
| `publish_status` | `string` | 아니오 | PUBLISHED | REVIEW_REQUIRED | HIDDEN — src/core/services/refinement/quality_gate.py가 판정한다. 정제 신뢰도가 임계값 미만이거나 정제할 원문 텍스트 자체가 없으면 REVIEW_REQUIRED로 표시되고 일반 GET /activities에서 숨겨진다 — include_unpublished=true로만 볼 수 있다. 정제가 아직 한 번도 안 된 문서는 기본값 PUBLISHED. |
| `quality_issues` | array of `string` | 아니오 | publish_status가 REVIEW_REQUIRED로 판정된 사유 목록(예: low_confidence, no_text) |
| `raw_period_text` | `string` 또는 `null` | 아니오 | 원본 기간 텍스트(검증용 원본 보존) |
| `refined_at` | `string` 또는 `null` | 아니오 | 정제 결과가 마지막으로 계산된 시각(UTC) |
| `refined_by_pipeline_version` | `integer` 또는 `null` | 아니오 | 이 문서를 마지막으로 정제했을 때의 처리 파이프라인 버전. null이면 아직 정제되지 않았거나 이 필드가 생기기 전에 정제된 문서다. 수집마다 갱신되는 processing_version과 다른 축이다. |
| `refined_from_content_hash` | `string` 또는 `null` | 아니오 | 이 정제 결과를 만든 raw content_hash — 다음 배치가 재추출 여부 판단에 씀 |
| `refinement_confidence` | `number` 또는 `null` | 아니오 | 정제 결과 전체 신뢰도(0~1) |
| `refinement_version` | `integer` | 아니오 | 정제 결과가 의미 있게 바뀔 때만 오르는 버전 |
| `regions` | array of `string` | 아니오 | 표준 지역 코드 배열 — 허용값은 src/core/services/refinement/value_normalization.py의 REGION_CODES(시도 17개 + NATIONWIDE) |
| `schema_version` | `integer` | 아니오 | 이 문서가 CommonActivity의 몇 번째 구조 버전으로 저장됐는지. src/core/types/persistence/common_activity.py의 'schema_version/processing_version' 설명 참고. |
| `source` | `string` | 예 | 데이터 출처(collector의 source 값, 예: 'linkareer', 'bokjiro') |
| `source_native_id` | `string` | 예 | 출처 사이트 원본 ID(문자열로 통일 보관) |
| `status` | `string` 또는 `null` | 아니오 | OPEN | CLOSED | CANCELLED | UNKNOWN — period_status와 다른 축 |
| `sub_categories` | array of `string` | 아니오 | 탐색 중분류 코드 목록 |
| `summary` | `string` 또는 `null` | 아니오 | 내용 요약(각 소스의 설명/요약 필드에서 매핑) |
| `tags` | array of `string` | 아니오 | AI가 추출한 검색용 태그 |
| `title` | `string` | 예 | 활동/공고 이름 |

### `ActivitySearchResponse`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `items` | array of [`ActivityRead`](#activityread) | 예 | - |
| `next_cursor` | `string` 또는 `null` | 아니오 | 다음 페이지 요청 시 cursor 쿼리파라미터로 그대로 전달한다. None이면 마지막 페이지. |

### `AgeBand`

_필드 없음_

### `AllconRawItem`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `award` | `string` 또는 `null` | 아니오 | (상세) 시상내역 원문 |
| `category` | `string` 또는 `null` | 아니오 | 분야 |
| `contest_id` | `string` 또는 `null` | 아니오 | 올콘 내부 공모전 ID(cl_srl) |
| `detail_text` | `string` 또는 `null` | 아니오 | 상세페이지 공고 본문(문단 보존) |
| `detail_url` | `string` 또는 `null` | 아니오 | 상세페이지 링크 |
| `extra_fields` | `object` 또는 `null` | 아니오 | - |
| `host` | `string` 또는 `null` | 아니오 | (상세) 주최 기관(들) |
| `organizer` | `string` 또는 `null` | 아니오 | (상세) 주관 기관 |
| `period_basis` | `string` 또는 `null` | 아니오 | - |
| `period_end` | `string` 또는 `null` | 아니오 | - |
| `period_start` | `string` 또는 `null` | 아니오 | - |
| `period_status` | `string` 또는 `null` | 아니오 | ongoing/upcoming/always_open/unknown/expired |
| `raw_period_text` | `string` 또는 `null` | 아니오 | 상세페이지 접수기간 원문(예: "26.08.11 ~ 26.11.25") |
| `source` | `string` | 예 | - |
| `sponsor` | `string` 또는 `null` | 아니오 | (상세) 후원/협찬 기관 |
| `status` | `string` 또는 `null` | 아니오 | 목록 화면의 진행상태("접수중"/"접수예정", D-day 제외) |
| `target` | `string` 또는 `null` | 아니오 | (상세) 응모대상 |
| `title` | `string` 또는 `null` | 아니오 | 공모전 제목 |
| `view_count` | `string` 또는 `null` | 아니오 | 조회수 |

### `AllforyoungRawItem`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `apply_url` | `string` 또는 `null` | 아니오 | (상세) 실제 지원/신청 링크 |
| `description` | `string` 또는 `null` | 아니오 | (상세) 본문 요약(사이트가 이미 요약해서 제공) |
| `detail_url` | `string` 또는 `null` | 아니오 | 상세페이지 링크 |
| `organization` | `string` 또는 `null` | 아니오 | 주최기관명 |
| `period_basis` | `string` 또는 `null` | 아니오 | - |
| `period_end` | `string` 또는 `null` | 아니오 | 상세의 end_at 기반 |
| `period_start` | `string` 또는 `null` | 아니오 | 상세의 start_date 기반 |
| `period_status` | `string` 또는 `null` | 아니오 | ongoing/upcoming/always_open/unknown/expired |
| `post_id` | `string` 또는 `null` | 아니오 | 요즘것들 내부 게시글 ID |
| `raw_dday` | `string` 또는 `null` | 아니오 | 목록의 원본 D-day 텍스트("D-7", "상시" 등, 참고용 원본 보존) |
| `raw_period_text` | `string` 또는 `null` | 아니오 | - |
| `source` | `string` | 예 | - |
| `tags` | array of `string` 또는 `null` | 아니오 | 목록/상세 공통 — 사이트가 부여한 태그명 목록 |
| `title` | `string` 또는 `null` | 아니오 | 활동 제목 |

### `ApplicationInfo`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `deadline` | `string` 또는 `null` | 아니오 | 지원 마감일(ISO), 불확실하면 None |
| `evidence` | `string` 또는 `null` | 아니오 | 원문에서 이 값의 근거가 된 문장 |
| `start_date` | `string` 또는 `null` | 아니오 | 지원 시작일(ISO), 불확실하면 None |
| `url` | `string` 또는 `null` | 아니오 | 실제 지원 페이지 URL |

### `ApplyhomeRawItem`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `application_period` | `string` 또는 `null` | 아니오 | 청약기간 원문("시작 ~ 종료" 한 문자열) |
| `constructor` | `string` 또는 `null` | 아니오 | 시공사 |
| `contact` | `string` 또는 `null` | 아니오 | 문의처 전화번호 |
| `detail_url` | `string` 또는 `null` | 아니오 | 공고번호로 만든 상세 주소(collector docstring 참고) |
| `house_kind` | `string` 또는 `null` | 아니오 | 주택구분 원문(민영/국민) |
| `notice_date` | `string` 또는 `null` | 아니오 | 모집공고일 원문 |
| `pblanc_no` | `string` 또는 `null` | 아니오 | 사이트가 공고에 부여한 번호(목록 행의 data-pbno) — dedup 키 |
| `period_basis` | `string` 또는 `null` | 아니오 | - |
| `period_end` | `string` 또는 `null` | 아니오 | 청약기간 종료일 |
| `period_start` | `string` 또는 `null` | 아니오 | 청약기간 시작일 |
| `period_status` | `string` 또는 `null` | 아니오 | ongoing/upcoming/always_open/unknown/expired (expired는 저장에서 제외) |
| `raw_period_text` | `string` 또는 `null` | 아니오 | application_period와 동일 |
| `region` | `string` 또는 `null` | 아니오 | 지역 |
| `source` | `string` | 예 | - |
| `supply_type` | `string` 또는 `null` | 아니오 | 분양/임대 구분 원문(분양주택/임대주택 등) |
| `title` | `string` 또는 `null` | 아니오 | 주택명 |
| `winner_announce_date` | `string` 또는 `null` | 아니오 | 당첨자발표 원문 |

### `BandCounts`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `clicked` | `integer` | 예 | - |
| `saved` | `integer` | 예 | - |
| `viewed` | `integer` | 예 | - |

### `BenefitItem`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `amount` | `string` 또는 `null` | 아니오 | 금액/규모 원문(예: '대상 100만원') |
| `amount_krw` | `integer` 또는 `null` | 아니오 | amount 원문에서 뽑은 원(KRW) 숫자값, 못 뽑으면 None |
| `evidence` | `string` 또는 `null` | 아니오 | 원문에서 이 값의 근거가 된 문장 |
| `type` | `string` 또는 `null` | 아니오 | 혜택 종류(예: '상금', '수료증') |

### `BokjiroRawItem`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `apply_methods` | array of `string` 또는 `null` | 아니오 | (상세) 신청방법 설명 목록 |
| `contact` | `string` 또는 `null` | 아니오 | (상세) 문의처 연락처 |
| `department` | `string` 또는 `null` | 아니오 | 소관부처 |
| `detail_url` | `string` 또는 `null` | 아니오 | 복지로 웹사이트 상세페이지 링크 |
| `first_registered` | `string` 또는 `null` | 아니오 | 최초 등록 일자(YYYYMMDD) — 신청기간 아님 |
| `forms` | array of `object` 또는 `null` | 아니오 | (상세) 관련 서식 목록([{"name","url"}, ...]) |
| `interest_theme` | `string` 또는 `null` | 아니오 | (상세) 관심주제 분류(콤마 구분 원문) |
| `life_cycle` | `string` 또는 `null` | 아니오 | (상세) 대상 생애주기 분류(콤마 구분 원문) |
| `period_basis` | `string` 또는 `null` | 아니오 | - |
| `period_end` | `string` 또는 `null` | 아니오 | - |
| `period_start` | `string` 또는 `null` | 아니오 | - |
| `period_status` | `string` 또는 `null` | 아니오 | ongoing/upcoming/always_open/unknown/expired |
| `provision_method` | `string` 또는 `null` | 아니오 | (상세) 제공방법 분류명 |
| `raw_period_text` | `string` 또는 `null` | 아니오 | - |
| `selection_criteria` | `string` 또는 `null` | 아니오 | (상세) 선정기준 서술 |
| `service_content` | `string` 또는 `null` | 아니오 | (상세) 실제 제공되는 서비스 내용 서술 |
| `service_id` | `string` 또는 `null` | 아니오 | 복지로 내부 서비스 ID(상세 API 조회 키) |
| `source` | `string` | 예 | - |
| `summary` | `string` 또는 `null` | 아니오 | 서비스 한 줄 요약(목록 API 제공) |
| `support_cycle` | `string` 또는 `null` | 아니오 | (상세) 지원주기(예: 수시/월 1회 등) |
| `target_characteristic` | `string` 또는 `null` | 아니오 | (상세) 대상 특성 분류(콤마 구분 원문) |
| `target_detail` | `string` 또는 `null` | 아니오 | (상세) 지원대상 상세조건 서술 |
| `title` | `string` 또는 `null` | 아니오 | 서비스명 |

### `BrowseResponse`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `categories` | `object` | 예 | - |
| `items` | array of [`ActivityCard`](#activitycard) | 예 | - |
| `page` | `integer` | 예 | - |
| `page_size` | `integer` | 예 | - |
| `total` | `integer` | 예 | - |

### `CampuspickActivityRawItem`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `activity_id` | `string` 또는 `null` | 아니오 | 캠퍼스픽 내부 활동 ID |
| `created_at` | `string` 또는 `null` | 아니오 | (상세) 등록일 |
| `detail_text` | `string` 또는 `null` | 아니오 | (상세) 본문 설명 전문(통짜 텍스트로 보존) |
| `detail_url` | `string` 또는 `null` | 아니오 | 상세페이지 링크 |
| `homepage_url` | `string` 또는 `null` | 아니오 | (상세) 지원/홈페이지 링크 |
| `organization` | `string` 또는 `null` | 아니오 | 주최기관명(목록 제공) |
| `period_basis` | `string` 또는 `null` | 아니오 | - |
| `period_end` | `string` 또는 `null` | 아니오 | 상세의 end_date 기반 |
| `period_start` | `string` 또는 `null` | 아니오 | 상세의 start_date 기반 |
| `period_status` | `string` 또는 `null` | 아니오 | ongoing/upcoming/always_open/unknown/expired |
| `raw_period_text` | `string` 또는 `null` | 아니오 | - |
| `source` | `string` | 예 | - |
| `title` | `string` 또는 `null` | 아니오 | 활동 제목 |
| `view_count` | `integer` 또는 `null` | 아니오 | (상세) 조회수 |

### `CampuspickRawItem`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `contest_id` | `string` 또는 `null` | 아니오 | 캠퍼스픽 내부 공모전 ID |
| `created_at` | `string` 또는 `null` | 아니오 | (상세) 공모전 등록일 |
| `detail_text` | `string` 또는 `null` | 아니오 | (상세) 본문 설명 전문(통짜 텍스트로 보존) |
| `detail_url` | `string` 또는 `null` | 아니오 | 상세페이지 링크 |
| `homepage_url` | `string` 또는 `null` | 아니오 | (상세) 주최기관 홈페이지 |
| `organization` | `string` 또는 `null` | 아니오 | 주최기관명(목록 제공) |
| `period_basis` | `string` 또는 `null` | 아니오 | - |
| `period_end` | `string` 또는 `null` | 아니오 | 상세의 end_date 기반 |
| `period_start` | `string` 또는 `null` | 아니오 | 상세의 start_date 기반(목록엔 기간 정보 없음) |
| `period_status` | `string` 또는 `null` | 아니오 | ongoing/upcoming/always_open/unknown/expired |
| `prize_top` | `integer` 또는 `null` | 아니오 | (상세) 최고 상금(원, 정보 없으면 0 또는 null) |
| `prize_total` | `string` 또는 `null` | 아니오 | (상세) 총 상금(원) |
| `raw_period_text` | `string` 또는 `null` | 아니오 | - |
| `source` | `string` | 예 | - |
| `title` | `string` 또는 `null` | 아니오 | 공모전 제목 |
| `view_count` | `string` 또는 `null` | 아니오 | (상세) 조회수 |

### `CardPage`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `items` | array of [`ActivityCard`](#activitycard) | 예 | - |
| `total` | `integer` | 예 | - |

### `CategoriesResponse`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `items` | array of [`CategoryGroup`](#categorygroup) | 예 | - |

### `CategoryCount`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `code` | `string` | 예 | - |
| `count` | `integer` | 예 | - |
| `label` | `string` | 예 | - |

### `CategoryGroup`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `code` | `string` | 예 | - |
| `count` | `integer` | 예 | - |
| `label` | `string` | 예 | - |
| `sub_categories` | array of [`CategoryCount`](#categorycount) | 예 | - |

### `CollectedContent`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `activity_mode` | `string` 또는 `null` | 아니오 | 활동 진행 방식. 미상 또는 상충 시 null |
| `activity_regions` | array of `string` | 아니오 | 수집한 활동·근무 장소의 시도 코드. 거주 자격과 구분한다. |
| `description` | `string` 또는 `null` | 아니오 | - |
| `facts` | array of [`CollectedFact`](#collectedfact) | 아니오 | - |

### `CollectedFact`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `key` | `string` | 예 | - |
| `label` | `string` | 예 | - |
| `value` | `string` | 예 | - |

### `CollectionFailureListResponse`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `items` | array of [`CollectionFailureRead`](#collectionfailureread) | 예 | - |

### `CollectionFailureRead`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `id` | `string` | 예 | Mongo _id를 문자열로 변환한 값 |
| `kind` | `string` | 예 | transient(다음 회차에 나을 수 있음) | permanent(구조 변경 등) |
| `native_id` | `string` | 예 | 출처 사이트의 항목 ID. 목록 전체 실패는 'list:<목록명>' |
| `occurred_at` | `string` | 예 | - |
| `reason` | `string` | 예 | 실패 사유(비밀값 제거됨) |
| `source` | `string` | 예 | 소스명 |

### `Comparison`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `advantages` | `string` | 예 | - |
| `cautions` | `string` | 예 | - |
| `citation_ids` | array of `string` | 예 | - |
| `detail_id` | `string` | 예 | - |

### `CrawlJobCreate`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `source` | `string` 또는 `null` | 아니오 | 특정 소스 하나(예: 'linkareer'). 생략하거나 'all'이면 등록된 전체 소스를 실행한다. |

### `CrawlJobRead`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `created_at` | `string` | 예 | - |
| `error` | `string` 또는 `null` | 아니오 | 실패 시 사유(마지막 예외 메시지) |
| `finished_at` | `string` 또는 `null` | 아니오 | - |
| `id` | `string` | 예 | Mongo _id를 문자열로 변환한 작업 id |
| `result` | `object` 또는 `null` | 아니오 | 완료 시 수집 결과(건수 등). source='all'이면 소스별 결과 맵. |
| `source` | `string` | 예 | 실행 대상 — 소스명 하나 또는 'all' |
| `started_at` | `string` 또는 `null` | 아니오 | - |
| `status` | `string` | 예 | pending | running | completed | partial | failed |
| `updated_at` | `string` | 예 | - |

### `CrossSourceRef`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `detail_url` | `string` 또는 `null` | 아니오 | 그 출처의 상세 페이지 URL(있으면) |
| `source` | `string` | 예 | 그 출처의 collector source 값(예: 'campuspick') |
| `source_native_id` | `string` | 예 | 그 출처 안에서의 원본 ID |

### `DailyFit`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `bands` | `object` | 아니오 | - |
| `clicked` | `integer` | 예 | - |
| `day` | `string` | 예 | - |
| `saved` | `integer` | 예 | - |
| `variants` | `object` | 아니오 | - |
| `viewed` | `integer` | 예 | - |

### `DashboardSourcesResponse`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `sources` | array of [`SourceDashboardSummary`](#sourcedashboardsummary) | 예 | - |

### `DataGoKrRawItem`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `detail_url` | `string` 또는 `null` | 아니오 | 상세페이지 링크(주최기관마다 다른 외부 사이트) |
| `host` | `string` 또는 `null` | 아니오 | 주최기관명 |
| `period_basis` | `string` 또는 `null` | 아니오 | - |
| `period_end` | `string` 또는 `null` | 아니오 | recruit_period 파싱 결과 종료일 |
| `period_start` | `string` 또는 `null` | 아니오 | recruit_period 파싱 결과 시작일 |
| `period_status` | `string` 또는 `null` | 아니오 | - |
| `raw_period_text` | `string` 또는 `null` | 아니오 | recruit_period와 동일 |
| `recruit_period` | `string` 또는 `null` | 아니오 | 목록 카드에 표시된 모집기간 원문("시작 ~ 종료" 한 문자열) |
| `source` | `string` | 예 | - |
| `title` | `string` 또는 `null` | 아니오 | 공모전 제목 |

### `DuplicateSource`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `detail_id` | `string` | 예 | - |
| `source` | `string` | 예 | - |
| `source_url` | `string` 또는 `null` | 예 | - |

### `EducationStage`

_필드 없음_

### `EligibilityCondition`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `evidence` | `string` 또는 `null` | 아니오 | 원문에서 이 조건의 근거가 된 문장 |
| `field` | `string` | 예 | age | region | education | employment | income | date |
| `negate` | `boolean` | 예 | True면 NOT — 이 조건을 만족하면 오히려 부적격 |
| `operator` | `string` | 예 | IN(허용 목록) | BETWEEN([min,max]) | EQ(단일값) |
| `value` | array of - | 예 | operator에 따라 해석되는 값 목록 |

### `EligibilityFactsModel`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `activity_regions` | array of `string` | 아니오 | 활동 가능 지역의 행정구역 코드. 거주 요건과 구분해 따로 받는다. |
| `age_band` | [`AgeBand`](#ageband) 또는 `null` | 아니오 | - |
| `education_stage` | [`EducationStage`](#educationstage) 또는 `null` | 아니오 | - |
| `employment_status` | [`EmploymentStatus`](#employmentstatus) 또는 `null` | 아니오 | - |
| `income_band` | [`IncomeBand`](#incomeband) 또는 `null` | 아니오 | - |
| `residence_regions` | array of `string` | 아니오 | 거주 지역의 행정구역 코드. 상세 주소는 받지 않는다. |

### `EligibilityRule`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `groups` | array of [`EligibilityRuleGroup`](#eligibilityrulegroup) | 아니오 | - |
| `manual_checks` | array of `string` | 아니오 | 자동 판정 불가 조건의 원문 서술 |

### `EligibilityRuleGroup`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `conditions` | array of [`EligibilityCondition`](#eligibilitycondition) | 예 | - |

### `EmploymentStatus`

_필드 없음_

### `Evidence`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `evidence_id` | `string` | 예 | - |
| `kind` | `string` | 아니오 | - |
| `opportunity_id` | `string` | 예 | - |
| `original_quote` | `string` | 예 | - |
| `source_url` | `string` 또는 `null` | 예 | - |
| `source_version` | `string` | 예 | - |
| `verified_at` | `string` | 예 | - |

### `FitAction`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `action` | `string` | 예 | - |
| `id` | `string` | 예 | - |

### `FitCounts`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `band` | `string` 또는 `null` | 아니오 | - |
| `clicked` | `integer` | 예 | - |
| `saved` | `integer` | 예 | - |
| `variant` | `string` 또는 `null` | 아니오 | - |
| `viewed` | `integer` | 예 | - |

### `FitHistory`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `plannedAt` | `object` | 예 | - |
| `rows` | array of [`FitSignal`](#fitsignal) | 예 | - |
| `savedAt` | `object` | 예 | - |

### `FitSignal`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `action` | `string` | 예 | - |
| `at` | `integer` | 예 | - |
| `id` | `string` | 예 | - |

### `FitStats`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `coverage` | [`VectorCoverage`](#vectorcoverage) 또는 `null` | 아니오 | - |
| `days` | array of [`DailyFit`](#dailyfit) | 예 | - |

### `GroundedClaim`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `citation_ids` | array of `string` | 예 | - |
| `text` | `string` | 예 | - |

### `HTTPValidationError`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `detail` | array of [`ValidationError`](#validationerror) | 아니오 | - |

### `HealthResponse`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `env` | `string` | 예 | 실행 환경 이름(`API_ENV` 설정값). |
| `status` | `string` | 예 | 서버가 요청을 처리할 수 있으면 `ok`. |

### `HomeResponse`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `latest` | [`CardPage`](#cardpage) | 예 | - |
| `today` | [`CardPage`](#cardpage) | 예 | - |

### `IdentityProvider`

_필드 없음_

### `IncomeBand`

_필드 없음_

### `InterestSimilarityRequest`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `ids` | array of `string` | 예 | - |
| `interests` | array of `string` | 예 | - |
| `seeds` | array of `string` | 아니오 | - |

### `InterestSimilarityResponse`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `similarities` | `object` | 예 | - |

### `JobkoreaRawItem`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `application_url` | `string` 또는 `null` | 아니오 | 확인된 홈페이지 지원 주소. null은 홈페이지 지원 없음 |
| `company` | `string` 또는 `null` | 아니오 | 회사명(상세페이지 h2, 없으면 달력의 회사명으로 대체) |
| `deadline` | `string` 또는 `null` | 아니오 | 공고 마감일(ISO, 상세페이지에서만 확인 가능) |
| `detail_text` | `string` 또는 `null` | 아니오 | - |
| `detail_url` | `string` 또는 `null` | 아니오 | 상세페이지 링크 |
| `employment_type` | `string` 또는 `null` | 아니오 | 고용형태(상세페이지 RecruitmentItem "고용형태") |
| `experience` | `string` 또는 `null` | 아니오 | 경력 조건(상세페이지 QualificationItem "경력") |
| `job_category` | array of `string` 또는 `null` | 아니오 | - |
| `location` | `string` 또는 `null` | 아니오 | 근무 지역(상세페이지 RecruitmentItem "근무지주소"에서 지역만 추출) |
| `position_count` | `integer` 또는 `null` | 아니오 | 원천 전체 포지션 수. 받은 목록보다 많을 수 있다 |
| `positions` | array of `object` 또는 `null` | 아니오 | 원천 포지션별 경력·근무지·업무·자격조건 |
| `source` | `string` | 예 | - |
| `source_job_id` | `string` 또는 `null` | 아니오 | 잡코리아 내부 공고 ID(GI_Read/{id}) |
| `start_date` | `string` 또는 `null` | 아니오 | 공고 시작일(ISO, 상세 없으면 달력 조회일로 대체) |
| `title` | `string` 또는 `null` | 아니오 | 공고 제목(상세페이지에서만 확인 가능) |

### `JsonValue`

_필드 없음_

### `LhApplyRawItem`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `attachments` | array of `object` 또는 `null` | 아니오 | 첨부파일 — file_name, url(내려받지는 않는다) |
| `deadline` | `string` 또는 `null` | 아니오 | 마감일 원문 |
| `detail_url` | `string` 또는 `null` | 아니오 | 상세 페이지 링크(공고 ID + 유형 코드 3종으로 조립) |
| `house_types` | array of `object` 또는 `null` | 아니오 | 주택형별 공급 조건 — 아래 키 구성 |
| `menu_id` | `string` 또는 `null` | 아니오 | 목록 메뉴 번호 — 임대 공고와 분양 공고가 다른 번호로 노출된다 |
| `notice_board` | `string` 또는 `null` | 아니오 | 그 메뉴가 담는 공고 묶음의 화면상 이름(임대주택 공고/분양주택 공고) |
| `notice_type` | `string` 또는 `null` | 아니오 | 유형 원문(국민임대·행복주택·매입임대·분양주택 등) |
| `pan_id` | `string` 또는 `null` | 아니오 | LH가 공고에 부여한 ID(목록 제목 링크의 data-id1) — dedup 키 |
| `period_basis` | `string` 또는 `null` | 아니오 | - |
| `period_end` | `string` 또는 `null` | 아니오 | 마감일 파싱 결과 |
| `period_start` | `string` 또는 `null` | 아니오 | 게시일 파싱 결과 |
| `period_status` | `string` 또는 `null` | 아니오 | ongoing/upcoming/always_open/unknown/expired (expired는 저장에서 제외) |
| `posted_date` | `string` 또는 `null` | 아니오 | 게시일 원문 |
| `raw_period_text` | `string` 또는 `null` | 아니오 | 판정 근거가 된 "게시일 ~ 마감일" 원문 |
| `region` | `string` 또는 `null` | 아니오 | 지역 |
| `source` | `string` | 예 | - |
| `status` | `string` 또는 `null` | 아니오 | 공고상태 원문(공고중 등) |
| `title` | `string` 또는 `null` | 아니오 | 공고명 |
| `view_count` | `string` 또는 `null` | 아니오 | 조회수 원문(천 단위 구분 기호 포함) |

### `LinkareerActivityRawItem`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `activity_id` | `string` 또는 `null` | 아니오 | 링커리어 내부 활동 ID |
| `benefits` | array of `string` 또는 `null` | 아니오 | (상세) 혜택 내역 목록 |
| `categories` | array of `string` 또는 `null` | 아니오 | (상세) 분야 목록 |
| `detail_text` | `string` 또는 `null` | 아니오 | 상세 공고 본문(문단 보존) |
| `detail_url` | `string` 또는 `null` | 아니오 | 상세페이지 링크 |
| `homepage_url` | `string` 또는 `null` | 아니오 | (상세) 주최기관 홈페이지 |
| `manager_email` | `string` 또는 `null` | 아니오 | (상세) 담당자 이메일 |
| `manager_name` | `string` 또는 `null` | 아니오 | (상세) 담당자명 |
| `manager_phone` | `string` 또는 `null` | 아니오 | (상세) 담당자 전화번호 |
| `organization` | `string` 또는 `null` | 아니오 | 주최기관명 |
| `period_basis` | `string` 또는 `null` | 아니오 | - |
| `period_end` | `string` 또는 `null` | 아니오 | - |
| `period_start` | `string` 또는 `null` | 아니오 | - |
| `period_status` | `string` 또는 `null` | 아니오 | ongoing/upcoming/always_open/unknown/expired |
| `raw_period_text` | `string` 또는 `null` | 아니오 | - |
| `regions` | array of `string` 또는 `null` | 아니오 | (상세) 지역 제한 목록 |
| `source` | `string` | 예 | - |
| `sub_category` | `string` 또는 `null` | 아니오 | "activity"(대외활동) | "education"(교육) | "club"(동아리) |
| `targets` | array of `string` 또는 `null` | 아니오 | (상세) 응모대상 목록 |
| `title` | `string` 또는 `null` | 아니오 | 활동/프로그램 제목 |
| `view_count` | `integer` 또는 `null` | 아니오 | 조회수 |

### `LinkareerRawItem`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `activity_end_at` | `string` 또는 `null` | 아니오 | (상세) 대회 자체 종료일시 |
| `activity_id` | `string` 또는 `null` | 아니오 | 링커리어 내부 공모전 ID |
| `activity_start_at` | `string` 또는 `null` | 아니오 | (상세) 대회 자체 시작일시(접수기간과 다름) |
| `benefits` | array of `string` 또는 `null` | 아니오 | (상세) 시상/혜택 내역 목록 |
| `categories` | array of `string` 또는 `null` | 아니오 | (상세) 분야 목록 |
| `detail_text` | `string` 또는 `null` | 아니오 | 상세페이지 공고 본문(문단 보존) |
| `detail_url` | `string` 또는 `null` | 아니오 | 상세페이지 링크 |
| `homepage_url` | `string` 또는 `null` | 아니오 | (상세) 주최기관 홈페이지 |
| `manager_email` | `string` 또는 `null` | 아니오 | (상세) 담당자 이메일 |
| `manager_name` | `string` 또는 `null` | 아니오 | (상세) 담당자명 |
| `manager_phone` | `string` 또는 `null` | 아니오 | (상세) 담당자 전화번호 |
| `organization` | `string` 또는 `null` | 아니오 | 주최기관명 |
| `period_basis` | `string` 또는 `null` | 아니오 | - |
| `period_end` | `string` 또는 `null` | 아니오 | recruitCloseAt 기반 |
| `period_start` | `string` 또는 `null` | 아니오 | recruitStartAt 기반 |
| `period_status` | `string` 또는 `null` | 아니오 | ongoing/upcoming/always_open/unknown/expired |
| `raw_period_text` | `string` 또는 `null` | 아니오 | - |
| `recruit_scale` | `string` 또는 `null` | 아니오 | (상세) 모집규모 |
| `regions` | array of `string` 또는 `null` | 아니오 | (상세) 지역 제한 목록 |
| `source` | `string` | 예 | - |
| `targets` | array of `string` 또는 `null` | 아니오 | (상세) 응모대상 목록 |
| `title` | `string` 또는 `null` | 아니오 | 공모전 제목 |
| `view_count` | `integer` 또는 `null` | 아니오 | 조회수 |

### `LoginRequest`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `client_label` | `string` 또는 `null` | 아니오 | 사용자가 '어느 기기에서 로그인했는지' 보기 위한 설명. 식별이 목적이 아니므로 정밀하게 받지 않는다. |
| `credential` | `string` | 예 | 제공자가 발급한 ID 토큰. 서버가 제공자의 공개 키로 직접 검증한다. |

### `LogoutResponse`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `revoked_sessions` | `integer` | 예 | - |

### `MainCategory`

_필드 없음_

### `MemberHomeRead`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `account` | [`AccountRead`](#accountread) | 예 | - |
| `items` | array of [`ActivityCard`](#activitycard) | 예 | - |
| `prepared` | array of `string` | 예 | - |
| `profile` | [`ProfileRead`](#profileread) | 예 | - |
| `similarities` | `object` | 예 | - |

### `MetricsSummaryResponse`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `by_category` | `object` | 예 | category 값별 문서 수(null/누락 문서는 제외) — 예: {'contest': 400, 'youth-policy': 300} |
| `by_period_status` | `object` | 예 | period_status 값별 문서 수(null/누락 문서는 제외) — 예: {'ongoing': 900, 'expired': 50} |
| `by_source` | `object` | 예 | source 값별 문서 수(null/누락 문서는 제외) — 예: {'linkareer': 200, 'bokjiro': 100} |
| `merged_duplicates` | `integer` | 예 | 교차 출처 자동 병합으로 다른 문서에 흡수된(merged_into가 채워진) 문서 수 |
| `refinement_coverage` | `object` | 예 | AI 데이터 정제 진행률 — {'refined': N, 'not_yet_refined': N} 형태로, refinement_confidence가 채워졌는지 기준으로 나눈다 |
| `total_activities` | `integer` | 예 | common_activities 컬렉션 전체 문서 수 |

### `OrganizationInfo`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `evidence` | `string` 또는 `null` | 아니오 | 원문에서 이 값의 근거가 된 문장 |
| `name` | `string` 또는 `null` | 아니오 | 주관기관명 |

### `PlanStep`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `action` | `string` | 예 | - |
| `citation_ids` | array of `string` | 예 | - |
| `detail_id` | `string` | 예 | - |
| `kind` | `string` | 아니오 | - |
| `suggested_date` | `string` 또는 `null` | 아니오 | - |

### `PolicyStatusUpdate`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `policy_status` | `string` | 예 | PENDING | APPROVED | REJECTED 중 하나로 변경 |

### `PreferencesModel`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `activity_mode` | [`ActivityMode`](#activitymode) 또는 `null` | 아니오 | - |
| `interest_categories` | array of `string` | 아니오 | - |
| `interest_regions` | array of `string` | 아니오 | - |

### `ProblemDetail`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `code` | `string` | 예 | 머신 판별용 에러 코드(SCREAMING_SNAKE_CASE). 예: 'NOT_FOUND', 'CONFLICT' |
| `correlationId` | `string` | 예 | 요청별 상관관계 ID(uuid4) — 서버 로그와 대조해 원인을 추적할 때 쓴다. |
| `detail` | `string` | 예 | 사람이 읽는 에러 메시지 |
| `details` | `object` 또는 `null` | 아니오 | 추가 구조화된 컨텍스트(선택 — 대부분의 에러는 비어 있다) |
| `instance` | `string` | 예 | 에러가 발생한 요청 경로(request.url.path) |
| `status` | `integer` | 예 | HTTP 상태 코드(응답 상태 코드와 동일) |
| `title` | `string` | 예 | code에서 파생된 사람이 읽는 제목. 예: 'NOT_FOUND' -> 'Not Found' |
| `type` | `string` | 아니오 | 문제 유형 URI. 이 프로젝트는 배포된 공개 문서 도메인이 없어 RFC 9457 기본값 'about:blank'를 모든 에러에 그대로 쓴다. |

### `ProfileCompletenessModel`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `filled` | `integer` | 예 | - |
| `missing` | array of `string` | 예 | - |
| `ratio` | `number` | 예 | - |
| `total` | `integer` | 예 | - |

### `ProfileDeleteResponse`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `deleted` | `boolean` | 예 | - |

### `ProfileRead`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `account_id` | `string` | 예 | - |
| `completeness` | [`ProfileCompletenessModel`](#profilecompletenessmodel) | 예 | - |
| `eligibility_facts` | [`EligibilityFactsModel`](#eligibilityfactsmodel) | 예 | - |
| `preferences` | [`PreferencesModel`](#preferencesmodel) | 예 | - |
| `profile_id` | `string` | 예 | - |
| `updated_at` | `string` | 예 | - |

### `ProfileUpdate`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `eligibility_facts` | [`EligibilityFactsModel`](#eligibilityfactsmodel) | 아니오 | - |
| `preferences` | [`PreferencesModel`](#preferencesmodel) | 아니오 | - |

### `ProviderPath`

_필드 없음_

### `RawListResponse`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `items` | array of `any` | 예 | - |
| `total` | `integer` | 예 | - |

### `RawSource`

_필드 없음_

### `RawVersionListResponse`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `native_id` | `string` | 예 | - |
| `versions` | array of `object` | 예 | - |

### `RefreshRequest`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `refresh_token` | `string` 또는 `null` | 아니오 | - |

### `Role`

_필드 없음_

### `SaraminRawItem`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `application_url` | `string` 또는 `null` | 아니오 | 외부 홈페이지 지원 목적지(대표 홈페이지와 별개) |
| `company` | `string` 또는 `null` | 아니오 | 회사명 |
| `deadline` | `string` 또는 `null` | 아니오 | 공고 마감일(ISO) |
| `detail_url` | `string` 또는 `null` | 아니오 | 상세페이지 링크 |
| `employment_type` | `string` 또는 `null` | 아니오 | 고용형태(사람인 달력 API는 제공 안 함 — 항상 null) |
| `experience` | `string` 또는 `null` | 아니오 | 경력 조건 |
| `homepage_url` | `string` 또는 `null` | 아니오 | 기업 자체 주소(상세 페이지의 메타 설명에서. 없으면 null) |
| `job_category` | array of `string` 또는 `null` | 아니오 | 직무 분류(사람인 달력 API에 필드 없음 — 항상 빈 리스트) |
| `location` | `string` 또는 `null` | 아니오 | 근무 지역 |
| `source` | `string` | 예 | - |
| `source_job_id` | `string` 또는 `null` | 아니오 | 사람인 내부 공고 ID(rec_idx) |
| `start_date` | `string` 또는 `null` | 아니오 | 공고 시작일(ISO) |
| `title` | `string` 또는 `null` | 아니오 | 공고 제목 |

### `SavedConversation`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `id` | `string` | 예 | - |
| `isPinned` | `boolean` | 아니오 | - |
| `messages` | array of [`SavedMessage`](#savedmessage) | 아니오 | - |
| `title` | `string` | 예 | - |
| `updatedAt` | `string` | 예 | - |

### `SavedMessage`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `aiResult` | `object` 또는 `null` | 아니오 | - |
| `comparisonTargetIds` | array of `string` | 아니오 | - |
| `createdAt` | `string` | 예 | - |
| `error` | `boolean` | 아니오 | - |
| `errorCode` | `string` 또는 `null` | 아니오 | - |
| `id` | `string` | 예 | - |
| `isPinned` | `boolean` | 아니오 | - |
| `requestId` | `string` 또는 `null` | 아니오 | - |
| `resultIds` | array of `string` | 아니오 | - |
| `retryable` | `boolean` 또는 `null` | 아니오 | - |
| `role` | `string` | 예 | - |
| `text` | `string` | 예 | - |

### `SearchCard`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `benefits` | array of `string` | 예 | - |
| `citation_ids` | array of `string` | 아니오 | - |
| `detail_id` | `string` | 예 | - |
| `duplicate_sources` | array of [`DuplicateSource`](#duplicatesource) | 아니오 | - |
| `eligibility_description` | `string` 또는 `null` | 아니오 | - |
| `eligibility_status` | `string` | 예 | - |
| `organization` | `string` 또는 `null` | 예 | - |
| `period_end` | `string` 또는 `null` | 예 | - |
| `period_start` | `string` 또는 `null` | 예 | - |
| `recommendation_reason` | `string` | 예 | - |
| `regions` | array of `string` | 아니오 | - |
| `source_url` | `string` 또는 `null` | 예 | - |
| `title` | `string` | 예 | - |

### `SearchFilters`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `category` | `string` 또는 `null` | 아니오 | - |
| `deadline_after` | `string` 또는 `null` | 아니오 | - |
| `deadline_before` | `string` 또는 `null` | 아니오 | - |
| `include_expired` | `boolean` | 아니오 | - |
| `max_benefit` | `integer` 또는 `null` | 아니오 | - |
| `min_benefit` | `integer` 또는 `null` | 아니오 | - |
| `region` | `string` 또는 `null` | 아니오 | - |

### `SearchHistory`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `role` | `string` | 예 | - |
| `text` | `string` | 예 | - |

### `SearchProfile`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `age` | `integer` 또는 `null` | 아니오 | - |
| `education` | `string` 또는 `null` | 아니오 | - |
| `employment` | `string` 또는 `null` | 아니오 | - |
| `income` | `number` 또는 `null` | 아니오 | - |
| `region` | `string` 또는 `null` | 아니오 | - |

### `SourceConfigCreate`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `base_url` | `string` | 예 | 공식 출처 URL |
| `collection_type` | `string` | 예 | API | STATIC_WEB | DYNAMIC_WEB | FILE 중 하나 |
| `name` | `string` | 예 | 운영자 표시명 |
| `rate_limit` | `number` | 예 | 초당 최대 요청 수 |
| `schedule` | `string` | 예 | 소스별 갱신주기 설명(예: '0 3,9 * * *') |

### `SourceConfigListResponse`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `items` | array of [`SourceConfigRead`](#sourceconfigread) | 예 | - |

### `SourceConfigRead`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `base_url` | `string` | 예 | - |
| `collection_type` | `string` | 예 | - |
| `created_at` | `string` | 예 | - |
| `enabled` | `boolean` | 예 | true면 크롤링 대상(crawl_runner가 실행 직전 확인) |
| `name` | `string` | 예 | - |
| `policy_status` | `string` | 예 | PENDING | APPROVED | REJECTED 중 하나 |
| `rate_limit` | `number` | 예 | - |
| `schedule` | `string` | 예 | - |
| `source_id` | `string` | 예 | 변경되지 않는 소스 고유 ID |
| `updated_at` | `string` | 예 | - |

### `SourceDashboardSummary`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `common_count` | `integer` | 예 | common_activities에서 source가 이 소스인 문서 수(병합된 복제본 포함) |
| `enabled` | `boolean` | 예 | SourceConfigRepository.is_enabled() 결과 — source_configs에 레코드가 없으면 true(기존 원칙) |
| `last_collected_at` | `string` 또는 `null` | 아니오 | raw_<source>에서 last_seen_at 최댓값 — 문서가 없으면 null |
| `last_crawl_job_status` | `string` 또는 `null` | 아니오 | 이 소스가 포함된(source가 이 소스명이거나 'all') 가장 최근 crawl job의 상태 — 없으면 null |
| `policy_status` | `string` 또는 `null` | 아니오 | SourceConfig가 있으면 그 policy_status, 없으면 null |
| `raw_count` | `integer` | 예 | raw_<source> 컬렉션 문서 수 |
| `source` | `string` | 예 | 소스명(SOURCE_REGISTRY 키, 예: 'linkareer') |

### `TokenPairResponse`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `access_expires_at` | `string` | 예 | - |
| `access_token` | `string` | 예 | - |
| `refresh_expires_at` | `string` | 예 | - |
| `refresh_token` | `string` | 예 | - |

### `ValidationError`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `ctx` | `object` | 아니오 | - |
| `input` | `any` | 아니오 | - |
| `loc` | array of `string` 또는 `integer` | 예 | - |
| `msg` | `string` | 예 | - |
| `type` | `string` | 예 | - |

### `VectorCoverage`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `checked_at` | `string` | 예 | - |
| `limit` | `integer` | 예 | - |
| `sources` | array of [`VectorSource`](#vectorsource) | 예 | - |
| `used` | `integer` | 예 | - |

### `VectorSource`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `dead` | `integer` | 예 | - |
| `indexed` | `integer` | 예 | - |
| `missing` | `integer` | 예 | - |
| `pending` | `integer` | 예 | - |
| `source` | `string` | 예 | - |

### `WorkspaceData`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `applyPlanIds` | array of `string` | 아니오 | - |
| `conversations` | array of [`SavedConversation`](#savedconversation) | 아니오 | - |
| `savedIds` | array of `string` | 아니오 | - |

### `WorkspaceRead`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `data` | [`WorkspaceData`](#workspacedata) | 예 | - |
| `revision` | `integer` | 예 | - |

### `WorkspaceUpdate`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `data` | [`WorkspaceData`](#workspacedata) | 예 | - |
| `revision` | `integer` | 예 | - |

### `YouthcenterRawItem`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `additional_qualification` | `string` 또는 `null` | 아니오 | 추가 자격조건 서술 |
| `apply_method` | `string` 또는 `null` | 아니오 | 신청 방법 서술 |
| `apply_period_code` | `string` 또는 `null` | 아니오 | 신청기간 구분 코드(특정기간/상시/마감) |
| `apply_period_text` | `string` 또는 `null` | 아니오 | 신청기간 원문("YYYYMMDD ~ YYYYMMDD", 여러 회차 가능) |
| `apply_url` | `string` 또는 `null` | 아니오 | 실제 신청 페이지 링크 |
| `business_period_code` | `string` 또는 `null` | 아니오 | 사업기간 구분 코드 |
| `business_period_end` | `string` 또는 `null` | 아니오 | 사업 종료일 원문 |
| `business_period_start` | `string` 또는 `null` | 아니오 | 사업 시작일 원문 |
| `business_period_text` | `string` 또는 `null` | 아니오 | 기타 사업기간 원문 |
| `category_large` | `string` 또는 `null` | 아니오 | 대분류 |
| `category_medium` | `string` 또는 `null` | 아니오 | 중분류 |
| `description` | `string` 또는 `null` | 아니오 | 정책 설명 전문 |
| `etc_notes` | `string` 또는 `null` | 아니오 | 기타 안내 서술 |
| `excluded_target` | `string` 또는 `null` | 아니오 | 참여 제한 대상 서술 |
| `first_registered_at` | `string` 또는 `null` | 아니오 | 정책 최초 등록 일시 |
| `income_code` | `string` 또는 `null` | 아니오 | 소득 조건 구분 코드 |
| `income_max` | `string` 또는 `null` | 아니오 | 최대 연소득(만원) |
| `income_min` | `string` 또는 `null` | 아니오 | 최소 연소득(만원) |
| `income_text` | `string` 또는 `null` | 아니오 | 소득 조건 기타 서술 |
| `job_codes` | `string` 또는 `null` | 아니오 | 취업상태 조건 코드(쉼표 구분) |
| `keyword` | `string` 또는 `null` | 아니오 | 정책 키워드(사이트 분류 태그) |
| `last_modified_at` | `string` 또는 `null` | 아니오 | 정책 최종 수정 일시 |
| `major_codes` | `string` 또는 `null` | 아니오 | 전공 조건 코드(쉼표 구분) |
| `marriage_code` | `string` 또는 `null` | 아니오 | 혼인상태 조건 코드 |
| `operating_org` | `string` 또는 `null` | 아니오 | 운영기관명 |
| `period_basis` | `string` 또는 `null` | 아니오 | - |
| `period_end` | `string` 또는 `null` | 아니오 | 판정에 쓴 기간(신청기간 우선)의 종료일 |
| `period_start` | `string` 또는 `null` | 아니오 | 판정에 쓴 기간(신청기간 우선)의 시작일 |
| `period_status` | `string` 또는 `null` | 아니오 | ongoing/upcoming/always_open/unknown/expired |
| `policy_id` | `string` 또는 `null` | 아니오 | 온통청년 내부 정책 번호 |
| `provision_code` | `string` 또는 `null` | 아니오 | 정책 제공 방법 코드 |
| `raw_period_text` | `string` 또는 `null` | 아니오 | 판정 근거가 된 원문 |
| `ref_url` | `string` 또는 `null` | 아니오 | 참고(공고 원문 등) 링크 |
| `ref_url_2` | `string` 또는 `null` | 아니오 | 두 번째 참고 링크 |
| `region_codes` | `string` 또는 `null` | 아니오 | 거주지역 법정동 코드(쉼표 구분) |
| `registrant_org` | `string` 또는 `null` | 아니오 | 등록기관명 |
| `registrant_top_org` | `string` 또는 `null` | 아니오 | 등록기관이 속한 최상위 기관명(시도 등) |
| `registrant_top_org_code` | `string` 또는 `null` | 아니오 | 등록기관이 속한 최상위 기관 코드 |
| `school_codes` | `string` 또는 `null` | 아니오 | 학력 조건 코드(쉼표 구분) |
| `screening_method` | `string` 또는 `null` | 아니오 | 심사(선정) 방법 서술 |
| `source` | `string` | 예 | - |
| `special_codes` | `string` 또는 `null` | 아니오 | 특화분야 조건 코드(쉼표 구분) |
| `submit_documents` | `string` 또는 `null` | 아니오 | 제출서류 안내 |
| `supervising_org` | `string` 또는 `null` | 아니오 | 소관기관명 |
| `support_content` | `string` 또는 `null` | 아니오 | 지원 내용 상세 서술 |
| `support_scale_count` | `string` 또는 `null` | 아니오 | 지원 규모(인원/건수 등) |
| `target_max_age` | `string` 또는 `null` | 아니오 | 지원대상 최대연령 |
| `target_min_age` | `string` 또는 `null` | 아니오 | 지원대상 최소연령 |
| `title` | `string` 또는 `null` | 아니오 | 정책명 |
| `view_count` | `string` 또는 `null` | 아니오 | 조회수 |

