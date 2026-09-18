# `docs/metrics.md` 변경 이력

> 대응 문서: [`../docs/metrics.md`](../docs/metrics.md). 이 파일은 로그다 — 현재 API 계약은
> 대응 문서를 본다.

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


## 2026-09-18 — 경로 표기 갱신 (src/common/{dto,repositories,refinement,generated} 재배치)

`src/common/dto/`·`repositories/`·`refinement/`·`generated/`를 헥사고날 아키텍처
컨벤션에 맞춰 `src/core/{types/persistence,services,ports}/`·`src/infra/repositories/`·
`src/shared/generated/`로 재배치하는 대규모 아키텍처 리팩터(상세 이력은 `logs/migration.md` 같은
날짜 절, 설계 근거는 신규 `docs/architecture.md` 참고)의 일환으로 이 문서의 경로 참조를 전부
갱신했다 — 여기서 서술하는 스키마/동작 자체는 바뀌지 않았다(순수 경로 이동).

## 2026-09-18 — v1.1 헤더 규격 정리 + 저장소 밖 참조 제거

문서 제목도 파일 경로(`docs/metrics.md`)가 아니라 내용("서비스 지표(KPI) 측정 API")을 가리키도록 바꿨다. 저장소 밖 자료를 가리키는 서술(요구사항 관리 티켓 코드, 저장소 밖 문서, 인터뷰 회차, 다른 저장소 이름, 외부 협업 도구 페이지, clone하면 성립하지 않는 상위 경로 표기)을 전부 저장소 안의 사실로 다시 썼다. 같은 종류의 참조가 다시 들어오면 `scripts/check_external_refs.py`가 CI와 pre-commit에서 막는다.
