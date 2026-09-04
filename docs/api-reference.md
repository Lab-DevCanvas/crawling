# taco-infocroll-api — API 레퍼런스

> **이 문서는 자동 생성됩니다.** `openapi.json`(저장소 루트)으로부터 `scripts/gen_api_docs.py`가 만든 파일이다 — 손으로 고치지 않는다. 코드가 바뀌면 `python scripts/gen_openapi_spec.py && python scripts/gen_api_docs.py`로 재생성한다(`tests/unit/test_openapi_spec.py`가 `openapi.json`과 실제 코드의 드리프트를 감지한다).

버전: `0.1.0`

## 엔드포인트

### `GET /activities`

태그: activities

List Activities

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `source` | query | 아니오 | `string` 또는 `null` | 예: 'linkareer', 'bokjiro' |
| `category` | query | 아니오 | `string` 또는 `null` | 예: 'contest', 'government-policy' |
| `period_status` | query | 아니오 | `string` 또는 `null` | ongoing | upcoming | always_open | unknown |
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
| 404 | [`ErrorDetail`](#errordetail) |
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
| 404 | [`ErrorDetail`](#errordetail) |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |

### `POST /crawl-jobs`

태그: crawl-jobs

Trigger Crawl

**요청 바디**: [`CrawlJobCreate`](#crawljobcreate)

**응답**

| 상태 코드 | 응답 |
|---|---|
| 202 | [`CrawlJobRead`](#crawljobread) |
| 409 | [`ErrorDetail`](#errordetail) |
| 422 | [`ErrorDetail`](#errordetail) 또는 [`HTTPValidationError`](#httpvalidationerror) |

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
| 404 | [`ErrorDetail`](#errordetail) |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |

### `GET /health`

태그: meta

Health

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | `object` |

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

Get Raw Item

**파라미터**

| 이름 | 위치 | 필수 | 타입 | 설명 |
|---|---|---|---|---|
| `source` | path | 예 | [`RawSource`](#rawsource) | - |
| `native_id` | path | 예 | `string` | - |

**응답**

| 상태 코드 | 응답 |
|---|---|
| 200 | `object` |
| 404 | [`ErrorDetail`](#errordetail) |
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
| 404 | [`ErrorDetail`](#errordetail) |
| 422 | [`HTTPValidationError`](#httpvalidationerror) |

## 스키마

### `ActivityCreate`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `also_available_on` | array of [`CrossSourceRef`](#crosssourceref) | 아니오 | 이 활동을 볼 수 있는 다른 출처 목록(교차 출처 병합용 필드). 매칭/중복 판정 알고리즘은 아직 구현되지 않아 기본값은 빈 리스트다 — src/common/dto/common_activity.py의 also_available_on 설명 참고. |
| `category` | `string` | 예 | 'contest' | 'government-policy' | 'activity' | 'job' 등 대분류 |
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

### `ActivityRead`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `also_available_on` | array of [`CrossSourceRef`](#crosssourceref) | 아니오 | 이 활동을 볼 수 있는 다른 출처 목록(교차 출처 병합용 필드). 매칭/중복 판정 알고리즘은 아직 구현되지 않아 기본값은 빈 리스트다 — src/common/dto/common_activity.py의 also_available_on 설명 참고. |
| `category` | `string` | 예 | 'contest' | 'government-policy' | 'activity' | 'job' 등 대분류 |
| `detail_url` | `string` 또는 `null` | 아니오 | 원본 상세 페이지 URL |
| `first_collected_at` | `string` | 예 | 이 문서가 최초로 저장된 시각(UTC) |
| `id` | `string` | 예 | Mongo _id를 문자열로 변환한 값 |
| `last_seen_at` | `string` | 예 | 가장 최근 수집에서 이 문서가 갱신된 시각(UTC) |
| `opportunity_id` | `string` | 예 | f'{source}:{source_native_id}' 형태의 소스 무관 단일 안정 식별자 — 서버가 계산해서 채운다(클라이언트가 PUT으로 값을 보내도 무시되고 항상 source+source_native_id로 재계산된다). first_collected_at/last_seen_at과 같은 이유로 ActivityBase가 아니라 여기에만 있다 — 클라이언트가 직접 입력하는 값이 아니라 서버가 관리하는 값이기 때문. |
| `period_end` | `string` 또는 `null` | 아니오 | 종료일(ISO), 없으면 None |
| `period_start` | `string` 또는 `null` | 아니오 | 시작일(ISO), 없으면 None |
| `period_status` | `string` | 예 | ongoing | upcoming | always_open | unknown | expired |
| `raw_period_text` | `string` 또는 `null` | 아니오 | 원본 기간 텍스트(검증용 원본 보존) |
| `source` | `string` | 예 | 데이터 출처(collector의 source 값, 예: 'linkareer', 'bokjiro') |
| `source_native_id` | `string` | 예 | 출처 사이트 원본 ID(문자열로 통일 보관) |
| `summary` | `string` 또는 `null` | 아니오 | 내용 요약(각 소스의 설명/요약 필드에서 매핑) |
| `title` | `string` | 예 | 활동/공고 이름 |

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
| `status` | `string` | 예 | pending | running | completed | failed |
| `updated_at` | `string` | 예 | - |

### `CrossSourceRef`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `detail_url` | `string` 또는 `null` | 아니오 | 그 출처의 상세 페이지 URL(있으면) |
| `source` | `string` | 예 | 그 출처의 collector source 값(예: 'campuspick') |
| `source_native_id` | `string` | 예 | 그 출처 안에서의 원본 ID |

### `ErrorDetail`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `detail` | `string` | 예 | 사람이 읽는 에러 메시지 |

### `HTTPValidationError`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `detail` | array of [`ValidationError`](#validationerror) | 아니오 | - |

### `RawListResponse`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `items` | array of `object` | 예 | - |
| `total` | `integer` | 예 | - |

### `RawSource`

_필드 없음_

### `ValidationError`

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `ctx` | `object` | 아니오 | - |
| `input` | `any` | 아니오 | - |
| `loc` | array of `string` 또는 `integer` | 예 | - |
| `msg` | `string` | 예 | - |
| `type` | `string` | 예 | - |

