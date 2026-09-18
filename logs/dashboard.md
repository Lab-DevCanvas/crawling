# `docs/dashboard.md` 변경 이력

> 대응 문서: [`../docs/dashboard.md`](../docs/dashboard.md). 이 파일은 로그다 — 현재 사양 자체는
> 대응 문서를 본다.

## 2026-09-17 — REQ-F-026 운영 대시보드 API 신규 도입

`logs/opportunity-collector.md`의 0~8단계 실측 갭 분석에서 지적된 "소스별 상태를 한눈에 보는
운영 대시보드" 부재를 메웠다. `GET /dashboard/sources`를 신규 추가 —
`SourceConfigRepository`/`RawRepository`/`ActivityRepository`를 조합해 소스별 활성화 여부,
정책 상태, raw/common 건수, 마지막 수집 시각, 마지막 crawl job 상태를 한 번에 반환한다. 새 컬렉션은
만들지 않았고(기존 컬렉션 조합), 기존 리포지토리 파일은 건드리지 않았다(`DashboardRepository`가
그 클래스들을 인스턴스화해 재사용).


## 2026-09-18 — 경로 표기 갱신 (src/common/{dto,repositories,refinement,generated} 재배치)

`src/common/dto/`·`repositories/`·`refinement/`·`generated/`를 GraphNode(sibling 프로젝트) 팀
컨벤션에 맞춰 `src/core/{types/persistence,services,ports}/`·`src/infra/repositories/`·
`src/shared/generated/`로 재배치하는 대규모 아키텍처 리팩터(상세 이력은 `logs/migration.md` 같은
날짜 절, 설계 근거는 신규 `docs/architecture.md` 참고)의 일환으로 이 문서의 경로 참조를 전부
갱신했다 — 여기서 서술하는 스키마/동작 자체는 바뀌지 않았다(순수 경로 이동).

## 2026-09-18 — 경로 표기 갱신 (잔여 `src/common/` 해체)

`src/common/crawl_runner.py` → `src/core/services/crawl_runner.py`, `src/common/normalize.py` →
`src/core/services/normalize.py`, `src/common/source_registry.py` → `src/collectors/registry.py`
이동(상세 이력은 `logs/migration.md` 같은 날짜 절)에 맞춰 이 문서의 경로 참조를 갱신했다 — 서술하는
동작 자체는 바뀌지 않았다.
