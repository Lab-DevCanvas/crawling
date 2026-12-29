# 운영 조회 API — `/dashboard` · `/metrics`

> 버전: 1.6 · 최종 갱신: 2026-12-29
> 역할/범위: 운영자가 "지금 수집 파이프라인이 어떤 상태인가"를 보기 위해 쓰는 집계 엔드포인트
> 세 개가 왜 존재하고 각 필드가 무엇을 근거로
> 계산되는지를 다룬다. 요청/응답 스키마와 예시 바디는 자동 생성 문서
> [`api-reference.md`](./api-reference.md)가 소유하므로 여기에 다시 적지 않는다. 레이어 분리
> 원칙은 [`layer-responsibilities.md`](./layer-responsibilities.md), 집계 대상 컬렉션의 필드
> 정의는 [`mongodb-schema.md`](./mongodb-schema.md)를 본다.

이 저장소는 백엔드 전용이라 "대시보드"와 "지표 측정"은 화면이 아니라 **집계 API**를 뜻한다 —
프론트엔드가 이 응답을 받아 화면을 그린다. 기존 소스·측정 API는 운영자 보호 설정을 따른다.

추천 집계의 variants 필드는 A와 B 각각의 노출·클릭·저장 합계다. 구버전 요청은 실험 비교에서 제외한다. 클라이언트가 보낸 그룹 기준으로 사용자별 중복을 제거하지 않는다.

운영자 추천 통계의 coverage는 마지막 색인 점검 시각과 출처별 상태를 담는다. 생성률은 마감되지 않은 공개 대상 중 현재 세대에 청크가 하나 이상 있는 비율이다. 모든 청크의 최신성을 보장하지 않는다. 측정 전에는 null이다.

## `GET /accounts/fit-stats` — 추천 통계

보호 설정과 무관하게 운영자만 조회한다. 오늘을 포함한 한국 날짜 30일을 오름차순으로 반환하고 기록이 없는 날짜는 0으로 채운다. 일별 전체 합계와 `bands`에 담긴 점수 구간별 합계를 제공한다. 구간 키는 0부터 90까지 10 단위의 하한 문자열이며 90 구간은 100점도 포함한다. 구간 정보가 없는 요청은 전체 합계에만 포함한다. 전송 시점의 날짜를 사용하므로 자정을 넘긴 저장은 노출과 날짜가 다를 수 있다. 클릭률과 저장률은 기간별 클릭 또는 저장 합계를 같은 기간 노출 합계로 나눈다. 오늘은 집계 중이며, 집계가 없는 날과 수집이 중단된 날을 구별할 수 없다.

## `GET /dashboard/sources` — 소스별 운영 상태

### 왜 필요한가

`/source-configs`(소스 등록·활성화), `/raw/{source}`(원본 수집 결과), `/crawl-jobs`(수동 크롤링
작업 이력)는 각각 소스 하나 또는 작업 하나 단위로만 조회된다. 운영자가 "등록된 소스가 각각 잘
돌고 있는지"를 보려면 이 세 API를 소스 수만큼 반복 호출해야 한다 — 그 갭을 메우는 게 이
엔드포인트 하나다.

`src/collectors/registry.py`의 `SOURCE_REGISTRY`에 등록된 전체 소스를 이름순으로 순회하며 소스마다
아래 필드를 계산한다.

| 필드 | 계산 근거 |
|---|---|
| `source` | `SOURCE_REGISTRY` 키 |
| `enabled` | `SourceConfigRepository.is_enabled(source)` — `source_configs`에 레코드가 없으면 `true`(이 컬렉션 도입 이전부터 운영 중이던 소스가 갑자기 멈추면 안 되므로) |
| `policy_status` | `source_configs`에 레코드가 있으면 그 `policy_status`, 없으면 `null` |
| `raw_count` | `raw_<source>` 컬렉션 문서 수 |
| `common_count` | `common_activities`에서 `source`가 이 소스인 문서 수. 병합되어 숨겨진 복제본도 포함해서 센다(`include_merged=True`) — 이 값은 "사용자에게 보이는 건수"가 아니라 "정제 파이프라인까지 실제로 도달한 건수"를 보는 운영 지표이기 때문이다 |
| `last_collected_at` | `raw_<source>`에서 `last_seen_at` 최댓값(문서가 없으면 `null`) |
| `last_crawl_job_status` | `crawl_jobs`에서 `source`가 이 소스명이거나 `"all"`(전체 소스 실행)인 문서 중 `created_at`이 가장 최근인 것의 `status`(없으면 `null`) |

### 구현 위치

- `src/infra/repositories/dashboard_repository.py` — 집계 계산. `SourceConfigRepository`/
  `RawRepository`/`ActivityRepository`를 조합하고, 그 셋이 주지 않는 값(raw 최신 수집 시각, 소스별
  최근 crawl job 상태)만 `raw_<source>`/`crawl_jobs`에 직접 쿼리한다.
- `src/api/services/dashboard_service.py` — `SOURCE_REGISTRY` 순회 순서 결정.
- `src/api/routers/dashboard.py` — HTTP 계약.
- `src/api/deps.py` — `get_dashboard_repository`/`get_dashboard_service` provider.

## `GET /crawl-jobs/failures` — 저장되지 못한 항목

수집은 상세까지 받은 항목만 저장하므로, 빠진 항목의 사유는 이 경로로 본다. `source`로 좁히고 `limit`(1~500,
기본 100)으로 건수를 정하며 최신순이다. 보관 기간과 필드는 [`mongodb-schema.md`](./mongodb-schema.md)가 소유한다.
운영자 경로다. 검토·재처리 화면은 없다([`limitations.md`](./limitations.md)).

`last_crawl_job_status`에는 `partial`이 올 수 있다. 수집은 끝났으나 대상 일부를 받지 못했다는 뜻이다.

## `GET /metrics/summary` — 서비스 지표(KPI) 스냅샷

### 왜 필요한가

위 대시보드가 "소스별로 파이프라인이 도는가"를 본다면, 이쪽은 `common_activities` 컬렉션 **전체**를
한 번에 훑어 서비스 차원의 현황(총 건수, 분포, 정제 진행률, 병합 건수)을 숫자로 돌려준다. 시계열
추이나 알림은 범위 밖이다 — 이 API는 "지금 이 순간의 스냅샷"만 제공한다.

| 필드 | 계산 근거 |
|---|---|
| `total_activities` | `common_activities` 전체 문서 수 |
| `by_category` / `by_period_status` / `by_source` | `CommonActivity`의 `category`/`period_status`/`source` 필드 값별 문서 수(`src/core/types/persistence/common_activity.py`). 값이 없는 문서는 세지 않는다. `by_period_status`는 마감일이 지난 문서를 `expired`로 센다 |
| `refinement_coverage` | AI 데이터 정제 진행률 — `refinement_confidence`가 채워진 문서(`refined`)와 아직 정제되지 않은 문서(`not_yet_refined`)로 나눈다 |
| `merged_duplicates` | 교차 출처 자동 병합으로 다른 문서에 흡수된(`merged_into`가 채워진) 문서 수 |

품질 게이트 판정값인 `publish_status`는 `CommonActivity`에 존재하지만(기본값 `PUBLISHED`,
[`data-refinement.md`](./data-refinement.md) "품질 게이트" 절) 이 응답에는 담지 않는다 — 정제 배치가
운영 데이터를 아직 한 건도 처리하지 않아 전 문서가 기본값 하나로 몰려 있어서 집계가 정보를 주지
못하기 때문이다(왜 아직 돌지 않았는지는 [`limitations.md`](./limitations.md)). 정제 배치가 실제로
돌기 시작하면 그때 이 응답에 분포를 추가한다. 그때까지 개별 문서의 판정값은
`GET /activities/review-queue`로 확인한다.

### 구현 위치

`src/infra/repositories/metrics_repository.py`(집계 쿼리) → `src/api/services/metrics_service.py`
(응답 조립) → `src/api/routers/metrics.py`(HTTP 계약).
