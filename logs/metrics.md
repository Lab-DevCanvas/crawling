# `docs/metrics.md` 변경 이력

> 대응 문서: [`../docs/metrics.md`](../docs/metrics.md). 이 파일은 로그다 — 현재 API 계약은
> 대응 문서를 본다.

## 2026-09-17 — REQ-F-029 서비스 지표(KPI) 측정 API 신설

4단계(운영 MVP) 요구사항정의서 갭 분석에서 빠져 있던 "서비스 지표(KPI) 측정"을 `GET
/metrics/summary` 집계 API로 구현했다. 백엔드 전용 저장소(FE는 별도 프로젝트)라 "측정"을 화면이
아니라 API로 해석했다.

- `src/infra/repositories/metrics_repository.py`(신규): `common_activities` 컬렉션에 직접
  접근하는 독립 집계 리포지토리(`ActivityRepository`를 상속/재사용하지 않음 — 동시 작업 중이던
  다른 에이전트와의 충돌 회피).
- `src/api/services/metrics_service.py`, `src/api/routers/metrics.py`(신규).
- 응답 필드: `total_activities`/`by_category`/`by_period_status`/`by_source`/
  `refinement_coverage`/`merged_duplicates`. `publish_status`(REQ-F-014)별 집계는 구현 시점에
  `CommonActivity`에 그 필드가 아직 없어 제외했다.


## 2026-09-18 — 경로 표기 갱신 (src/common/{dto,repositories,refinement,generated} 재배치)

`src/common/dto/`·`repositories/`·`refinement/`·`generated/`를 GraphNode(sibling 프로젝트) 팀
컨벤션에 맞춰 `src/core/{types/persistence,services,ports}/`·`src/infra/repositories/`·
`src/shared/generated/`로 재배치하는 대규모 아키텍처 리팩터(상세 이력은 `logs/migration.md` 같은
날짜 절, 설계 근거는 신규 `docs/architecture.md` 참고)의 일환으로 이 문서의 경로 참조를 전부
갱신했다 — 여기서 서술하는 스키마/동작 자체는 바뀌지 않았다(순수 경로 이동).
