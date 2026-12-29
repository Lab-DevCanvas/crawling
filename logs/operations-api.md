# `docs/operations-api.md` 변경 이력

> 대응 문서: [`../docs/operations-api.md`](../docs/operations-api.md). 이 파일은 로그다 — 현재
> 사양 자체는 대응 문서를 본다. 이 문서는 `docs/dashboard.md`와 `docs/metrics.md`를 하나로 합쳐
> 만들어졌으므로, 아래에는 합치기 전 두 문서의 이력이 함께 들어 있다.

### 합치기 전 `docs/dashboard.md`의 이력

## 2026-12-29 — v1.6 출처별 벡터 생성률 점검 추가

## 2026-12-29 — v1.5 저장 공고 기반 추천 실험 반영

## 2026-12-29 — v1.4 추천 점수 구간별 반응 집계 추가

## 2026-12-29 — v1.3 운영자 전용 추천 일별 지표 추가

## 2026-12-18 — v1.2 기간 상태를 읽는 날 기준으로 센다

마감일이 지난 공고가 진행 중으로 집계되던 것을 고쳤다.

## 2026-11-02 — v1.1 수집 실패 조회 경로

`GET /crawl-jobs/failures`를 더하고, 작업 상태에 `partial`이 생겼음을 적었다.

## 2026-09-19 — v1.0 `docs/dashboard.md` + `docs/metrics.md` 통합 신설

엔드포인트 하나짜리 문서 두 개(`docs/dashboard.md`, `docs/metrics.md`)를 `docs/operations-api.md`
하나로 합치고 원본 두 파일을 삭제했다. 둘 다 "운영자가 파이프라인 상태를 보는 집계 API"라는 같은
목적을 갖고, 각각 "왜 필요한가 + 필드별 계산 근거"라는 같은 구조를 반복하고 있었다. 함께 정리한
것:

- 손으로 쓴 응답 JSON 예시(두 문서 모두 갖고 있었다)를 삭제했다 — 응답 바디는 자동 생성
  `docs/api-reference.md`가 소유하고, 이 문서는 "왜 필요한가 / 각 필드를 무엇으로 계산하는가"만
  갖는다.
- `publish_status`가 `CommonActivity`에 "아직 없다"는 서술을 삭제했다. 실제로는
  `src/core/types/persistence/common_activity.py`에 기본값 `"PUBLISHED"`로 존재한다. 같은 잘못된
  서술이 `src/infra/repositories/metrics_repository.py`의 모듈 docstring에도 있어 함께 고쳤고,
  `/metrics/summary`가 이 필드를 집계하지 않는 진짜 이유(정제 배치가 운영 데이터를 아직 처리하지
  않아 전 문서가 기본값 하나로 몰려 있음)로 대체했다.
- 무인증이라는 사실의 설명 소유권을 `docs/limitations.md`로 넘기고 여기서는 링크만 한다.
- 두 문서의 로그(`logs/dashboard.md`, `logs/metrics.md`)도 이 파일로 합치고 삭제했다 —
  `docs/README.md`가 선언하는 문서:로그 1:1 대응을 유지하기 위해서다.
## 2026-09-18 — 경로 표기 갱신 (src/common/{dto,repositories,refinement,generated} 재배치)

`src/common/dto/`·`repositories/`·`refinement/`·`generated/`를 헥사고날 아키텍처
컨벤션에 맞춰 `src/core/{types/persistence,services,ports}/`·`src/infra/repositories/`·
`src/shared/generated/`로 재배치하는 대규모 아키텍처 리팩터(상세 이력은 `logs/migration.md` 같은
날짜 절, 설계 근거는 신규 `docs/architecture.md` 참고)의 일환으로 이 문서의 경로 참조를 전부
갱신했다 — 여기서 서술하는 스키마/동작 자체는 바뀌지 않았다(순수 경로 이동).

## 2026-09-18 — 경로 표기 갱신 (잔여 `src/common/` 해체)

`src/common/crawl_runner.py` → `src/core/services/crawl_runner.py`, `src/common/normalize.py` →
`src/core/services/normalize.py`, `src/common/source_registry.py` → `src/collectors/registry.py`
이동(상세 이력은 `logs/migration.md` 같은 날짜 절)에 맞춰 이 문서의 경로 참조를 갱신했다 — 서술하는
동작 자체는 바뀌지 않았다.

## 2026-09-18 — v1.1 헤더 규격 정리 + 저장소 밖 참조 제거

저장소 밖 자료를 가리키는 서술(요구사항 관리 티켓 코드, 저장소 밖 문서, 저장소 밖 인터뷰 기록, 다른 저장소 이름, 외부 협업 도구 페이지, clone하면 성립하지 않는 상위 경로 표기)을 전부 저장소 안의 사실로 다시 썼다. 같은 종류의 참조가 다시 들어오면 `scripts/check_external_refs.py`가 CI와 pre-commit에서 막는다.

### 합치기 전 `docs/metrics.md`의 이력

## 2026-09-18 — 경로 표기 갱신 (src/common/{dto,repositories,refinement,generated} 재배치)

`src/common/dto/`·`repositories/`·`refinement/`·`generated/`를 헥사고날 아키텍처
컨벤션에 맞춰 `src/core/{types/persistence,services,ports}/`·`src/infra/repositories/`·
`src/shared/generated/`로 재배치하는 대규모 아키텍처 리팩터(상세 이력은 `logs/migration.md` 같은
날짜 절, 설계 근거는 신규 `docs/architecture.md` 참고)의 일환으로 이 문서의 경로 참조를 전부
갱신했다 — 여기서 서술하는 스키마/동작 자체는 바뀌지 않았다(순수 경로 이동).

## 2026-09-18 — v1.1 헤더 규격 정리 + 저장소 밖 참조 제거

문서 제목도 파일 경로(`docs/metrics.md`)가 아니라 내용("서비스 지표(KPI) 측정 API")을 가리키도록 바꿨다. 저장소 밖 자료를 가리키는 서술(요구사항 관리 티켓 코드, 저장소 밖 문서, 저장소 밖 인터뷰 기록, 다른 저장소 이름, 외부 협업 도구 페이지, clone하면 성립하지 않는 상위 경로 표기)을 전부 저장소 안의 사실로 다시 썼다. 같은 종류의 참조가 다시 들어오면 `scripts/check_external_refs.py`가 CI와 pre-commit에서 막는다.

## 2026-09-17 — 운영 대시보드 API 신규 도입

`logs/opportunity-collector.md`의 0~8단계 실측 갭 분석에서 지적된 "소스별 상태를 한눈에 보는
운영 대시보드" 부재를 메웠다. `GET /dashboard/sources`를 신규 추가 —
`SourceConfigRepository`/`RawRepository`/`ActivityRepository`를 조합해 소스별 활성화 여부,
정책 상태, raw/common 건수, 마지막 수집 시각, 마지막 crawl job 상태를 한 번에 반환한다. 새 컬렉션은
만들지 않았고(기존 컬렉션 조합), 기존 리포지토리 파일은 건드리지 않았다(`DashboardRepository`가
그 클래스들을 인스턴스화해 재사용).


## 2026-09-17 — 서비스 지표(KPI) 측정 API 신설

운영 기능 갭 점검에서 빠져 있던 "서비스 지표(KPI) 측정"을 `GET
/metrics/summary` 집계 API로 구현했다. 백엔드 전용 저장소(FE는 별도 프로젝트)라 "측정"을 화면이
아니라 API로 해석했다.

- `src/infra/repositories/metrics_repository.py`(신규): `common_activities` 컬렉션에 직접
  접근하는 독립 집계 리포지토리(`ActivityRepository`를 상속/재사용하지 않음 — 동시 작업 중이던
  다른 에이전트와의 충돌 회피).
- `src/api/services/metrics_service.py`, `src/api/routers/metrics.py`(신규).
- 응답 필드: `total_activities`/`by_category`/`by_period_status`/`by_source`/
  `refinement_coverage`/`merged_duplicates`. `publish_status`(품질 게이트)별 집계는 구현 시점에
  `CommonActivity`에 그 필드가 아직 없어 제외했다.


