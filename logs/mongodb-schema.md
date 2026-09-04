# `docs/mongodb-schema.md` 변경 이력

> 대응 문서: [`../docs/mongodb-schema.md`](../docs/mongodb-schema.md). 이 파일은 로그다 — 현재
> 스키마/중복 방지 규칙은 대응 문서를 본다.

## 2026-09-04 — 실제 Atlas 운영 DB 데이터 품질 점검

`common_activities` 1,228건(11개 소스) 전체를 스캔해 핵심 필드(title/detail_url/summary/
period_status/period_start/period_end/category)의 null·빈값을 소스별로 집계했다:

- **저장 레벨(같은 소스 내) 중복은 0건** — `common_activities`와 11개 `raw_*` 컬렉션 전부에서
  `(source, source_native_id)` 유니크 upsert가 실제로 잘 작동하고 있음을 재확인.
- **온통청년(`youthcenter`, 112건)**: `period_start`/`period_end`가 80건(71%)에서 null. 원인
  조사 결과 버그가 아니라 의도된 설계였다 — `raw_period_text`가 "연중"(상시 접수)이어도
  `judge_period()`(`src/collectors/period.py`)가 실제 종료일(`period_basis="end_date"`)이
  API 응답에 있으면 그 값을 우선 사용하고, 없으면 `period_status="always_open"` + null 날짜로
  표시한다. `detail_url`이 null인 문서 1건(`20260722005400213280`)만 발견 — 비중이 낮아(112건
  중 1건) 별도 조치는 보류.
- **복지로(`bokjiro`, 100건)**: `period_start`/`period_end`가 100건(100%) null. 이 역시 버그가
  아니라 `raw_period_text`에 "복지로 API에 접수기간(시작/종료일) 필드 없음 — 상시 운영 복지
  서비스로 판단"이라고 명시돼 있는 의도된 정규화 결과(data.go.kr 복지로 API 자체가 접수기간
  필드를 제공하지 않음)였다 — 다른 핵심 필드는 전부 채워져 있었음.
- 그 외 8개 소스는 조사한 모든 핵심 필드에서 null 0건.
- **결론: "중요 정보가 null인 심각한 데이터 품질 문제"는 발견되지 않았다.**

같은 점검에서 `scripts/verify_deployment.py`를 문서화된 방식(`python
scripts/verify_deployment.py`)대로 직접 실행하면 sys.path 문제로 SOURCE_REGISTRY 대조가 항상
조용히 실패하던 버그도 발견해 수정했다(저장소 루트를 `sys.path`에 추가).

## 2026-09-04 — Opportunity Collector 0단계(기반계약) 갭 해소: opportunity_id, content_hash 추가

`Opportunity_Collector_요구사항정의서_역할할당.xlsx`의 데이터 계약(`Opportunity.opportunity_id`,
`RawOpportunity.content_hash`)과 현재 스키마를 갭 분석한 뒤(`logs/opportunity-collector.md`
참고), 안전하게 추가 가능한 두 필드를 반영했다:

- `common_activities.opportunity_id`: `f"{source}:{source_native_id}"` 파생값을
  `normalize_item()`(정규화 경로)과 `ActivityRepository.upsert_one()`(PUT /activities 경로) 양쪽
  모두에서 서버가 재계산해 채운다 — 클라이언트가 다른 값을 보내도 무시된다. `CommonActivity`
  dataclass와 `ActivityRead` pydantic 스키마(단, `ActivityBase`가 아니라 `first_collected_at`/
  `last_seen_at`과 같은 위치)에 추가. **주의**: 이 필드가 실제 DB 문서에 저장되는 건 이 값이
  배포된 이후 upsert되는 문서부터다 — 배포 시점에 이미 있던 기존 문서(예: 운영 Atlas의 기존
  1,228건)에는 다음 재수집 전까지 없다. `GET /activities`/`GET /activities/{id}`가 그런 기존
  문서에서 500을 내던 회귀를 서브에이전트 검수가 발견해, 라우터 조회 경로(`_to_read_model()`)에서
  없으면 같은 규칙으로 즉석 계산하는 폴백을 추가해 수정했다(아래 "서브에이전트 검수" 절 참고).
- `raw_<source>.content_hash`: collector가 반환한 item 전체의 sha256(`RawRepository._content_hash()`).
  지금은 계산·저장만 한다 — "내용이 같으면 새 버전을 안 만든다"는 완전한 버전 관리(raw 문서 자체의
  이력 보존)는 여전히 없다(upsert가 매번 덮어씀). 그 부분은 아키텍처 변경이 필요해 별도 라운드로
  남겨뒀다.

`openapi.json`/`docs/api-reference.md` 재생성, SDK `npm run build`/`tsc --noEmit` 재빌드,
`pytest -q`(133건, opportunity_id/content_hash 신규 테스트 4건 포함)·`mypy src/` 전부 통과 확인.
