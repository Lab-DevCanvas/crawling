# `docs/data-refinement.md` 변경 이력

> 대응 문서: [`../docs/data-refinement.md`](../docs/data-refinement.md). 이 파일은 로그다 —
> 현재 2단계 파이프라인 구조는 대응 문서를 본다.

## 2026-09-12 — 2단계 착수: 텍스트 추출(REQ-F-007) + Claude API 공통 래퍼(REQ-SE-002) 구축

> 이 항목부터 REQ-F-010까지(아래 세 항목)는 별도 작업 라운드로 진행됐지만 실제로는 커밋
> `d7b78e2` 하나로 함께 들어갔다(`git log` 기준 실제 커밋 일시 2026-09-12) — 날짜는 실제
> 커밋 이력에 맞춰 정정했다(정합성 검수에서 지적).

`logs/opportunity-collector.md` "2단계" seed의 첫 배치. 데이터 의존성 순서(텍스트 추출 →
구조화 추출 → ...)에서 가장 먼저 필요한 두 가지를 만들었다 — 이후 모든 하위 작업(REQ-F-008~014)이
이 위에 쌓인다.

- `src/common/refinement/text_extraction.py`: raw 문서에서 자유 서술 필드만 뽑아 AI 입력용
  텍스트로 만드는 `extract_raw_text()`. 소스 11개별 화이트리스트 대신 "식별자/URL/타임스탬프/
  이미 파싱된 기간 필드" 공통 제외 규칙 하나를 전 소스에 적용하기로 결정 — 신규 필드 추가 시
  등록을 깜빡해 텍스트가 누락되는 사고를 막기 위함(엔지니어링 판단, PM 판단 불필요 영역).
- `src/common/refinement/ai_client.py`: `RefinementAIClient` — 이후 모든 Claude API 호출이
  거치는 단일 통로. REQ-SE-002(프롬프트 인젝션 방어)를 seed 제약대로 "나중에 덧붙이지 않고
  처음부터" 구현: 원문을 `<UNTRUSTED_DOCUMENT>` 델리미터로 감싸고, `tool_choice`로 출력 스키마를
  강제해 인젝션이 출력 형식을 바꾸는 걸 API 레벨에서 차단.
- `src/api/core/config.py`에 `anthropic_api_key`/`anthropic_model`/
  `refinement_confidence_threshold`(품질 게이트 임계값 — 보수적으로 시작 후 조정 가능한 설정값,
  인터뷰 결정 #8) 추가. `.env.example`/`requirements.txt`(`anthropic` SDK)도 갱신.
- **ANTHROPIC_API_KEY는 아직 미발급 상태** — PM 지시에 따라 실제 키 없이도 코드 정확성을 검증할
  수 있도록 `anthropic.Anthropic` 클라이언트를 모킹한 유닛테스트로 해피/엣지 케이스(정상 추출,
  tool_choice/델리미터 강제 확인, 인젝션 시도 문자열이 system 프롬프트로 새지 않는지, 응답에
  tool_use가 없을 때, API 에러 래핑, Settings 기본값 사용)를 전부 커버했다. 키가 발급되면 실제
  raw 데이터 기준 실측 검증이 추가로 필요하다(exit_conditions 완전 충족을 위해 남은 부분).
  이 키들은 향후 Infisical 연동 작업으로 관리 방식이 바뀔 수 있음을 인지하고 진행 — `Settings`
  클래스가 유일한 읽기 지점이라 그 전환 자체는 이 코드에 영향을 주지 않는다.

`pytest -q` 기존 160건 → 173건(신규 13건 추가, 기존 160건은 그대로 통과) / `mypy src/` 전부 통과.

**서브에이전트 검수에서 발견·수정한 것**: Blocking 2건 — (1) `_EXCLUDED_FIELD_NAMES`에
`period_start`/`period_end` 자체가 빠져 있어 이미 파싱된 기간값이 그대로 AI 입력에 섞여 들어가는
버그(11개 소스 중 9개에서 재현, jobkorea/saramin은 필드명이 달라 우연히 영향 없었음) — 목록에
추가해 수정. (2) `_count` 접미사를 통째로 제외하는 규칙이 `youthcenter.support_scale_count`
("지원 규모: 100명 내외" 같은 실제 콘텐츠)까지 오삭제하는 버그 — `_count` 접미사 규칙을 없애고
진짜 메타 카운터(`view_count`)만 이름으로 명시하는 쪽으로 뒤집어 수정. 둘 다 재현 확인 후 즉시
반영, `allforyoung.raw_dday`(이미 파싱된 기간의 원문 D-day 표기, `raw_period_text`와 같은 성격)도
같은 논리로 제외 목록에 추가. Should-fix 2건(`__init__.py`의 존재하지 않는 `text_fields.py` 언급,
이 로그의 테스트 건수 표기 모호성)도 함께 수정. Minor 1건(`RefinementAIError` docstring의 재시도
주체 명확화)도 반영. 두 Blocking 버그를 재현하는 회귀 테스트 2건을 추가해 `pytest -q`가 175건으로
늘었다(173 + 회귀 테스트 2건) — `mypy src/`도 재검증 통과.

## 2026-09-12 — REQ-F-008(AI 구조화 추출) + REQ-F-009(값 정규화 확장) 구축

`logs/opportunity-collector.md` "2단계"의 두 번째·세 번째 배치. PM 지시대로 ANTHROPIC_API_KEY
발급 전이라도(여전히 미발급) 코드/테스트 레벨까지 최대한 진행했다.

- `src/common/refinement/structured_extraction.py`(신규): organization/application/
  eligibility_description/benefits/regions/tags/status를 추출하는 `extract_structured_fields()`.
  "근거 없는 확정 금지" 원칙을 `_evidence_completeness_cap()`으로 코드에 강제(evidence 없이
  값만 채우면 confidence를 0.4로 하향).
- `src/common/refinement/normalization.py`(신규): `normalize_regions()`(시도 17개 + NATIONWIDE
  자체 코드 — PM이 ISO/통계청 표준 대신 선택), `parse_krw_amount()`(benefits amount 원문에서
  KRW 숫자 추출). 자격조건 정규화는 REQ-F-011에 전부 위임하기로 PM이 결정(범위 안 겹치게).
  이 세 가지 판단 지점(지역 코드 체계/금액 정규화 범위/자격조건 정규화 범위)은 Path B 방식으로
  AskUserQuestion을 통해 PM에게 직접 확인해 해소했다(Ouroboros MCP는 이번에도 연결 실패).
- `src/common/dto/common_activity.py`: `OrganizationInfo`/`ApplicationInfo`/`BenefitItem`
  dataclass 추가, `CommonActivity`에 organization/application/benefits/regions/tags/status/
  refinement_confidence/refined_at 필드 추가(전부 기본값 있음 — 0단계 교훈대로 레거시 문서
  500 방지). `src/api/schemas/activity.py`에 대응 pydantic 모델 + `ActivityRead` 필드 추가.
- `src/common/repositories/activity_repository.py`: `apply_refinement()` 신규 메서드(정제 결과를
  `opportunity_id` 기준으로 `$set`), `_to_dto()`가 중첩 dataclass(organization/application/
  benefits)와 리스트 필드(regions/tags)를 안전하게 복원하도록 확장.
- `openapi.json`/`docs/api-reference.md` 재생성.

**서브에이전트 검수에서 발견·수정한 것**: Blocking 1건(B1) — `extract_structured_fields()`가
Claude 응답의 중첩 객체를 `OrganizationInfo(**dict)` 식으로 무방비 언패킹해, 모델이 필수 키를
빠뜨리거나(예: `evidence` 생략) 스키마 밖 키를 덧붙이면 `TypeError`가 그대로 전파돼 배치 전체가
죽는 문제를 발견 — `.get()`/`isinstance` 기반 안전 헬퍼(`_safe_organization`/`_safe_application`/
`_safe_benefits`/`_safe_confidence`)로 재작성하고, 그래도 남는 이상 응답은
`skipped_reason="parse_error"`로 REVIEW_REQUIRED 처리하도록 수정. 재현 회귀 테스트 4건 추가
(필수 키 누락, 스키마 밖 키, 타입 불일치, 최상위 응답이 dict가 아닌 경우). Should-fix 2건 —
이 문서(`docs/data-refinement.md`)와 `logs/data-refinement.md`(이 파일)가 REQ-F-008 배치를
전혀 반영 못 하고 있던 것을 이번에 함께 정리(이번 항목 자체가 그 수정). Should-fix로 지적된
"`status`에 evidence 검사가 없는 게 의도인지"는 의도적 설계임을 `_evidence_completeness_cap()`
docstring에 명시해 해소(원문 한 문장 인용이 아니라 문서 전체를 읽는 분류 판단이라 evidence
강제가 부자연스럽다는 근거 — 위 "아직 구현되지 않음" 절과 함께 대응 문서에도 반영).

수정 후 `pytest -q`가 185건(REQ-F-008 배치, 회귀 검증 포함) → 204건(REQ-F-009 정규화 테스트
15건 + B1 회귀 테스트 4건 추가)으로 늘었다. 이후 2차 재검수에서 발견한 `parse_krw_amount()`
수정에 회귀 테스트 1건을 더해 205건 — `mypy src/` 전부 통과.

**아직 남은 것**: `apply_refinement()`를 실제 raw+common 문서 전체에 돌리는 배치 스크립트가
없다(코드/테스트 레벨에서만 검증됨). ANTHROPIC_API_KEY가 여전히 미발급이라 실제 Claude API
호출 기준 실측 검증(seed의 exit_conditions)은 키 발급 후 별도로 필요.

## 2026-09-12(계속) — REQ-F-010(카테고리 8종 전환) + 배치 실행기 구축

같은 라운드에서 이어서 진행. 인터뷰 결정(기존 데이터도 일괄 재분류)을 실제로 실행할 수 있는
코드까지 만들었다.

- `src/common/refinement/categorization.py`(신규): `CATEGORY_CHOICES`(8종 — 공모전/대외활동/
  채용/인턴/장학금/청년정책/주거/창업지원, 요구사항정의서에 이미 정의돼 있던 목록)와
  `classify_category()`. 기존 4종→8종은 규칙 매핑이 아니라 AI 분류(내용을 읽어야 정확한
  세부 카테고리를 알 수 있어서). `status`와 같은 이유로 evidence는 요구하지 않음.
- `src/common/normalize.py`: bokjiro/youthcenter 수집 시점 기본값을 8종 목록에 없는
  `"government-policy"`에서 `"youth-policy"`(잠정값)로 변경 — 재분류 배치가 실제 카테고리로
  다시 채운다.
- `src/common/dto/common_activity.py`/`src/api/schemas/activity.py`: `category_confidence`/
  `category_classified_at` 필드 추가(감사 기록). `ActivityRepository.apply_category()` 신규.
- `src/common/refinement/refinement_runner.py`(신규) + `scripts/run_refinement.py`(신규):
  `common_activities` 전체(또는 `--sources` 지정)를 순회하며 REQ-F-008/009/010을 한 번에
  적용하는 배치 실행기 — `scripts/run_collectors.py`와 동일하게 한 문서 실패가 배치 전체를
  멈추지 않는다(raw 문서 없음/텍스트 없음/파싱 실패 각각 개별 카운트).
- `openapi.json`/`docs/api-reference.md`/SDK 재생성.

`pytest -q`가 205건 → 221건(카테고리화 6건 + repository 3건 + normalize 회귀 1건 + 배치
실행기 6건)으로 늘었다. `mypy src/` 전부 통과(85개 파일).

**아직 남은 것**: `scripts/run_refinement.py`는 코드/테스트 레벨까지만 완성됐고, 실제 운영
데이터(약 1,228건)에는 아직 한 번도 실행되지 않았다(ANTHROPIC_API_KEY 미발급). 8종 카테고리
자체가 PM에게 최종 확정된 건 아니라는 점(`logs/opportunity-collector.md` 참고)도 남아 있는
전제다.

**서브에이전트 검수에서 발견·수정한 것**: Blocking 1건 — `RefinementAIClient.extract_structured()`
가 실제 API 호출 실패(레이트리밋/네트워크/응답에 tool_use 없음)로 `RefinementAIError`를 던지면,
`extract_structured_fields()`/`classify_category()`/`run_refinement_batch()` 어디서도 이걸
잡지 않아 배치 전체가 죽는 문제 — "한 항목의 실패가 배치 전체를 죽여서는 안 된다" 원칙이 파싱
실패(`parse_error`)만 지키고 API 호출 실패는 못 지키고 있었다. 실제로 `RefinementAIError`를
던지는 모킹으로 재현됨. 두 추출 함수에서 `try/except RefinementAIError`로 잡아
`skipped_reason="api_error"`로 변환하도록 수정, `RefinementBatchSummary`에
`skipped_api_error` 카운터 추가, `scripts/run_refinement.py` 출력에도 반영. 재현 회귀 테스트
3건(구조화 추출/카테고리 분류/배치 실행기 각각) 추가. `docs/data-refinement.md`의
`refinement_runner.py` 설명에서 이 네 번째 건너뛰기 사유가 빠져 있던 것도 함께 보완(Should-fix).

수정 후 `pytest -q`가 221건 → 224건(회귀 테스트 3건 추가)으로 늘었다. `mypy src/` 전부 통과
(85개 파일). 이걸로 REQ-F-011(자격조건 구조화) 착수 전 검수를 통과했다.

## 2026-09-12(계속) — REQ-F-011(자격 구조화) 구축

같은 라운드에서 이어서 진행. PM 결정대로 6종 조건 유형(age/region/education/employment/
income/date)을 전부 지원한다.

- `src/common/dto/common_activity.py`: `EligibilityCondition`/`EligibilityRuleGroup`/
  `EligibilityRule` dataclass 추가. seed가 요구하는 AND/OR/NOT/BETWEEN/IN을 완전 재귀 트리
  대신 2단 구조(그룹 간 AND, 그룹 내부 OR, NOT은 `negate` 플래그)로 표현하기로 결정 — 엔지니어링
  판단(실제 자격조건 대부분이 얕은 depth라 표현력 대비 구현 단순성이 낫다고 판단, PM 판단 불필요
  영역). `CommonActivity`에 `eligibility_rule`/`eligibility_confidence`/`eligibility_classified_at`
  추가(전부 기본값 있음).
- `src/common/refinement/eligibility.py`(신규): `structure_eligibility()`. 자동 판정 불가
  조건("심사위원 재량" 등)은 규칙화하지 않고 `manual_checks`에 원문 그대로 남김 — 근거 없이
  규칙을 지어내지 않는다는 원칙. organization/application/benefits와 동일한 evidence
  완전성 검사로 confidence 상한(0.4)을 강제.
- `src/api/schemas/activity.py`: 대응 pydantic 모델(`EligibilityCondition`/`EligibilityRuleGroup`/
  `EligibilityRule`) + `ActivityRead` 필드 추가.
- `src/common/repositories/activity_repository.py`: `apply_eligibility_rule()` 신규(패턴은
  `apply_refinement()`/`apply_category()`와 동일), `_to_dto()`가 중첩 규칙 트리를 복원하도록 확장.
- `src/common/refinement/refinement_runner.py`: REQ-F-008 실행 직후 그 결과의
  `eligibility_description`을 바로 `structure_eligibility()`에 넘겨 같은 배치 안에서 처리하도록
  확장(별도 저장 후 재조회 없이 그 자리에서 이어 처리) — `RefinementBatchSummary`에
  `eligibility_structured` 카운터 추가. `scripts/run_refinement.py` 출력에도 반영.
- `openapi.json`/`docs/api-reference.md`/SDK 재생성.

`pytest -q`가 224건 → 241건(자격 구조화 11건 + repository 4건 + 배치 실행기 통합 2건)으로
늘었다. `mypy src/` 전부 통과(86개 파일).

**아직 남은 것**: 지금까지와 마찬가지로 실제 raw 데이터 기준 실측 검증은 ANTHROPIC_API_KEY
발급 후 별도 필요. REQ-F-012(중복 제거)/REQ-F-013(버전 관리)/REQ-F-014(품질 게이트)는 아직
착수 전.

**서브에이전트 검수에서 발견·수정한 것**: Blocking 없음. Should-fix 2건 — (1) 규칙 트리
구조(2단 AND-of-OR)가 "(대학생이면서 학점 3.0↑) 또는 (일반인이면서 경력 3년↑)" 같은
OR-of-AND("이중 트랙") 자격조건은 표현할 수 없다는 한계가 문서화돼 있지 않았음 —
`eligibility.py`/`common_activity.py` docstring과 이 문서에 명시하고, 모델이 이런 경우
`manual_checks`로 떨어뜨리도록 `_TASK_INSTRUCTIONS`에 지시를 추가(실제로 그렇게 동작하는지는
키 발급 후 실측 필요). (2) `refinement_runner.py`의 `eligibility_structured` 카운터 주석이
부정확했던 것("rule이 None이어도 반영으로 침" → 실제로는 rule이 None이면 애초에 반영 안 됨,
groups가 빈 배열이고 manual_checks만 있는 경우를 말한 것) 수정.

**2차 재검수(같은 라운드)에서 발견·수정**: Should-fix 2건. (1) `parse_krw_amount()`가 억/만
등 서로 다른 패턴 타입이 한 텍스트에 섞이면(예: "3000만원 상당의 1억원") 텍스트상 먼저 나온
금액이 아니라 우선순위가 높은 패턴 타입(억)을 반환하던 버그 — docstring이 주장하는 "처음
매치되는 것 하나만 반환"과 실제 동작이 달랐다. 억/만/원 세 정규식을 우선순위 순서대로 따로
시도하던 방식을 하나의 교대(`|`) 정규식으로 합쳐 `re.search()`가 텍스트상 가장 먼저 나오는
매치를 자연스럽게 고르도록 재작성해서 실제로 고침(문서화만 하고 넘어가지 않음). 회귀 테스트
추가. (2) 이 로그 파일 자체의 항목 순서가 한 번 꼬였던 것(이번 편집으로 바로잡음).
