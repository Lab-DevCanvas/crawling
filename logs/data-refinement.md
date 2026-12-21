# `docs/data-refinement.md` 변경 이력

> 대응 문서: [`../docs/data-refinement.md`](../docs/data-refinement.md). 이 파일은 로그다 —
> 현재 2단계 파이프라인 구조는 대응 문서를 본다.

## 2026-12-21 — v2.12 같은 소스의 재게시를 묶는 규칙의 자리를 가리킨다

같은 파일에 규칙이 둘 있는데 이 문서는 교차 출처 쪽만 다룬다.

## 2026-10-09 — v2.11 문서의 시그니처가 코드와 어긋나 있었다

자체 점검에서 드러났다. 네 함수의 시그니처를 `client=None`으로 적어 두고 있었는데, 공급자를 반드시
넘기게 바꾼 뒤에도 문서를 고치지 않았다 — 문서가 **규칙과 반대되는 사용법**을 안내하고 있었다.
지운 `ai_client.py`를 가리키는 줄도 둘 남아 있었다.

## 2026-10-09 — 정제 AI를 공급자 독립 계약 뒤로 옮겼다

도메인 안에 벤더 SDK가 있었다. `ai_client.py`가 `anthropic`을 직접 import하고 생성자에서 설정까지
읽었다 — 공급자를 바꾸려면 도메인을 고쳐야 했고, 호출부가 "안 넘기면 알아서 만들어 쓰는" 기본값에
의존해 **어느 모델이 돌았는지 코드만 보고는 알 수 없었다**.

계약을 두 겹으로 나눴다. 작업 Port(도메인이 요구하는 일)와 능력 Port(공급자가 할 수 있는 일)다.
한 겹만 두면 방어와 프롬프트 조립이 공급자 구현으로 들어가고, 공급자를 더할 때마다 다시 구현해야
하며 한 번 빠뜨리면 그 경로의 방어만 조용히 사라진다. 나눠 두면 방어는 도메인 한 곳에 남는다.

**동기로 뒀다.** 정제는 배치 전용이라(`scripts/run_refinement.py`) 비동기로 얻을 것이 없는데,
비동기로 만들면 호출부와 테스트 전체를 함께 바꿔야 한다 — 동작 동일성을 증명해야 하는 상황에서
이득 없이 위험만 늘린다. 검색 경로가 비동기인 것은 그쪽이 요청을 받아 응답하는 경로라서다.
사정이 다르면 계약도 다르다.

기본 생성을 없앴다. 공급자를 빠뜨리면 조용히 기본값으로 넘어가는 대신 그 자리에서 실패한다.
옛 동작을 고정하던 테스트가 하나 있었는데, 그 편의가 바로 도메인에 공급자를 박아 두던 원인이라
테스트를 규칙 쪽으로 교체했다.

중간에 함정을 하나 만들었다가 치웠다. 도구 설명에 들어갈 작업 지시를 합친 지시문에서 잘라
복원하려 했는데, 지시문에 빈 줄이 하나 들어가는 순간 값이 조용히 달라진다. 지금은 우연히
맞지만 그런 구조는 두지 않는다 — 따로 받는다.

동작 동일성: 골든 7건을 손대지 않고 통과한다. 공급자에게 가는 요청이 리팩터 전후로 같다.

## 2026-10-07 — v2.9 원격 main과 RAG 문서 통합

신규 수집기·관계형 저장소·비밀값 중앙 관리와 RAG 구현 문서를 함께 보존했다.

## 2026-10-07 — v2.7 Gemini 검색 필드 정제 파일럿

공개 원문 6건에서 지역·자격 서술·혜택을 추출하고 인용 실재·지역 역할·금액 범위 검증을 추가했다.
주관기관과 대상 지역 혼동, 팀 수상액과 개인액 혼동을 발견해 차단했다. 조건 적용 범위 문제는
남아 있어 제안 상태로만 저장하고 운영 DB에는 반영하지 않았다.


## 2026-10-03 — v2.8 소스 수를 숫자로 박아 둔 서술을 걷어냈다

주택청약 두 소스가 추가돼 "소스 11개마다 개별 화이트리스트를 유지하지 않는다"의 숫자가 틀렸다.
그 문장이 말하려는 것은 개수가 아니라 "소스마다 따로 두지 않는다"이므로 숫자를 뺐다 — 숫자를
갱신하면 다음 소스 추가에서 또 틀린다.

## 2026-10-01 — v2.7 정제 결과를 관계형 저장소에 쓰는 경로를 문서에 반영

코드가 먼저 들어가 있었고 문서가 그것을 모르는 상태였다. 네 가지를 적었다 — 담당을 변환·계약·
구현 셋으로 가른 것, 접속 문자열이 없으면 그 경로만 꺼지는 것, 쓰기를 중복 판정 뒤로 미룬 이유,
일시적 실패가 있던 문서를 쓰지 않는 이유. 뒤의 둘은 코드만 봐서는 "왜 여기인가"가 드러나지
않는 판단이라 문서에 남겨야 하는 쪽이다.

## 2026-09-30 — v2.7 재정제 판정의 검증되지 않던 분기 셋 보강

뮤테이션 실험에서 `versioning.py`의 라인 커버리지가 100%인데도 세 변형이 전부 통과했다 —
`or`를 `and`로, `!=`를 `<`로, `==`를 `is`로 바꿔도 아무 테스트도 실패하지 않았다. 커버리지는
"그 줄이 실행됐는가"만 보고 "그 판단이 확인됐는가"는 보지 않는다.

둘은 진짜 구멍이었다. **기록된 파이프라인 버전이 현재보다 큰 경우**(되돌린 뒤에 생긴다)를 아무도
덮지 않아 비교를 "작다"로 바꿔도 통과했고, 해시 비교는 테스트가 같은 리터럴을 두 인자에 넘겨
값 비교와 객체 비교가 구별되지 않았다 — 그 상태로 운영에 나가면 저장소에서 읽어온 문자열은 항상
"바뀌었다"로 판정돼 매번 다시 정제한다(비용이 조용히 새는 형태다).

하나는 **등가 변형**이었다. 해시 조건을 `and`로 바꿔도 한쪽만 없을 때 마지막 비교가 거짓이라
반환값이 같다. 결함이 아니므로 그렇게 기록했다 — 살아남은 변형을 전부 결함으로 세면 판정이
무의미해진다.

테스트를 쓰다 리터럴을 이어 붙였더니 컴파일 시점에 접혀 같은 객체가 되어, 객체 비교 검사가
아무것도 검사하지 않았다. 실행 시점에 만들도록 고쳤다.

## 2026-09-27 — v2.6 재정제 스킵 판정에 처리 파이프라인 버전 추가

스킵 판정이 raw 원문 해시만 봤다. 그래서 정제 결과에 새 필드를 추가해도 **이미 정제된 문서에는
영구히 채워지지 않는 구조**였다 — 원문이 바뀌지 않는 한 그 문서는 영원히 건너뛰어지기 때문이다.
스키마 개편이 정제 필드를 건드리므로 착수 전에 이 경로를 열었다(docs/schema-redesign-plan.md).

판정에 `refined_by_pipeline_version`을 더했다. 이미 있던 `CURRENT_PROCESSING_VERSION`을 판단
근거로 쓰되, 그 값을 비교할 수 있는 필드가 없어서 상수가 사실상 죽어 있던 것을 살린 셈이다
(`processing_version`은 수집마다 덮어써지므로 "언제 정제했는가"를 담지 못한다).

`--force`도 함께 넣었다. 파이프라인 버전이 정공법이고 `--force`는 "AI 응답이 부실했다"처럼
버전으로 표현할 수 없는 경우의 운영자 통로다.

구현 중에 `current_pipeline_version`을 기본 인자로 두었다가 되돌렸다 — 기본 인자는 import 시점에
한 번 평가되므로 상수를 올려도 반영되지 않는다. 단일 출처가 조용히 끊기는 형태라 호출부가 값을
넘기게 바꿨다. 테스트가 이것을 잡아냈다.

## 2026-09-20 — v2.5 중복된 문장 제거

AI 호출 실패 집계를 설명하는 문단에서 한 줄이 통째로 중복돼 있었다. 사실관계는 그대로다.

## 2026-09-20 — v2.4 미구현 항목의 이유 소유권 정리, 범위 밖 항목 분리

"아직 구현되지 않음" 절의 세 항목 중 둘이 이유를 그 자리에서 서술하고 있었다.
`eligibility_description`을 저장하지 않는 이유는 `docs/limitations.md`로 옮기고 링크만 남겼다.
관리 화면 UI는 미구현이 아니라 이 저장소의 범위 밖 판단이므로 별도 절로 분리했다 — 범위 밖
판단은 그것을 설명하는 문서가 소유한다.

## 2026-09-20 — v2.3 값 정규화 절 제목의 파일명 정정

- "지역 코드·금액 값 정규화" 절 제목이 `normalization.py`를 가리키고 있었으나 실제 파일은
  `src/core/services/refinement/value_normalization.py`다. 제목을 실제 파일명으로 고쳤다.
- 같은 오기가 있던 `src/core/services/refinement/structured_extraction.py`의 인라인 주석도
  함께 고쳤다.

## 2026-09-19 — v2.2 본문의 변경 서사·실행 이력 제거

- "재검토에서 재현됐다/지적", "통합 검증에서 발견해 추가", "처음엔 …였는데",
  "이번에 해소했다", "`logs/data-refinement.md` \"2026-09-14\" 참고" 같은 실행 이력·인라인 날짜를
  본문에서 걷어내고, 같은 내용을 "지금 왜 이렇게 동작하는가"의 현재형 근거로 다시 썼다. 판단의
  근거는 남기고 그 판단에 이르게 된 경위만 뺐다.

## 2026-09-19 — v2.1 미실행 사유를 `limitations.md`로 이관

"아직 구현되지 않음" 절에서 `scripts/run_refinement.py`가 운영 데이터에 실행되지 않은 이유를
`ANTHROPIC_API_KEY` 미발급이라고 직접 서술하던 것을, 사실만 남기고 사유는
`docs/limitations.md` 링크로 바꿨다 — 같은 사유가 여러 문서에 흩어지지 않게 하기 위해서다.
## 2026-09-18 — `run_refinement_batch()` 시그니처 갱신 (Port 주입)

정제 배치가 `Database` 핸들 대신 `ActivityRefinementRepositoryPort`와 `RawDocumentReaderPort`를
받도록 바뀌어, `refinement_runner.py` 절의 호출 시그니처 서술을 그에 맞게 고쳤다. 구현체 조립은
`scripts/run_refinement.py`가 한다.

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

## 2026-09-18 — 설정값 출처 서술을 링크로 축약

`ai_client.py` 절의 설정값 문단이 `Settings` 구현 위치와 Infisical 동작을
[`secrets-and-config.md`](../docs/secrets-and-config.md)와 중복 서술하고 있었다. 설정 계층이
`src/shared/config/`로 이동한 김에(배경은 [`secrets-and-config.md`](./secrets-and-config.md) 같은
날짜 항목) 이 문단을 "`get_settings()`로만 읽는다" 한 줄 + 링크로 줄였다.

## 2026-09-18 — v2.0 티켓 단위 목차를 기능 단위로 재편

절 제목이 전부 요구사항 티켓 코드였던 목차를 "무엇을 하는 모듈인가"로 바꿨다(예: "`normalization.py` — 값 정규화 확장"). 카테고리 8종·지역 코드·자격 조건 유형처럼 근거가 저장소 밖 문서였던 목록은 저장소 안의 단일 진실(`CATEGORY_CHOICES`, `REGION_CODES`, `_OPERATORS`)을 지목하도록 고쳤고, "누가 이렇게 결정했다"는 서술은 결정 내용만 현재형으로 남겼다. 목차 구조가 바뀌었으므로 MAJOR. 저장소 밖 자료를 가리키는 서술(요구사항 관리 티켓 코드, 저장소 밖 문서, 저장소 밖 인터뷰 기록, 다른 저장소 이름, 외부 협업 도구 페이지, clone하면 성립하지 않는 상위 경로 표기)을 전부 저장소 안의 사실로 다시 썼다. 같은 종류의 참조가 다시 들어오면 `scripts/check_external_refs.py`가 CI와 pre-commit에서 막는다.

## 2026-09-17 — 품질 게이트 `publish_status` 구축, 2단계 코드 레벨 구현 완료

착수 전에 이미 확정된 품질 게이트 정책을 그대로 구현했다.

- `src/core/services/quality_gate.py`(신규): `evaluate_quality(*, confidence, threshold,
  no_text) -> QualityGateResult`. `no_text`를 최우선으로 검사해 `REVIEW_REQUIRED`, 그다음
  `confidence is None`(정제 자체를 아직 안 함)은 `PUBLISHED`, `confidence < threshold`면
  `REVIEW_REQUIRED`. `HIDDEN`은 자동으로 매기지 않는다(관리자 수동 지정용, 관리자 품질 검토 API 몫). 임계값은
  새로 만들지 않고 기존 `Settings.refinement_confidence_threshold`(기본 0.75)를 그대로 재사용.
- `src/core/types/persistence/common_activity.py`/`src/api/schemas/activity.py`: `publish_status`(기본값
  `"PUBLISHED"`)/`quality_issues`(기본값 `[]`) 필드 추가. `refinement_version` 때와 같은 이유로
  `publish_status`도 `_to_dto()`에서 특별 처리 필요(기본값이 `None`이 아닌 문자열이라
  `doc.get()`의 `None` 결과를 그대로 못 씀) — `_SPECIAL_FIELDS`에 둘 다 추가.
- `src/infra/repositories/activity_repository.py`: `apply_publish_status()` 신규.
  `find_many()`/`find_many_typed()`에 `include_unpublished`(기본 `False`) 파라미터 추가 —
  기본값일 때 `{"$or": [{"publish_status": "PUBLISHED"}, {"publish_status": {"$exists": False}}]}`
  쿼리로 REVIEW_REQUIRED/HIDDEN 문서를 숨긴다. **레거시 문서(publish_status 필드 자체가 없는
  문서) 하위호환을 재현 테스트로 직접 확인** — `$exists: False`를 안 넣으면 구조화 추출 배치를
  아직 안 거친 기존 문서까지 전부 숨겨지는 회귀가 났을 것(수집·저장 기반을 만들 때 겪은 `opportunity_id` 레거시 문서
  500 에러와 같은 종류의 함정).
- `src/api/services/activity_service.py`/`src/api/routers/activities.py`: `GET /activities`에
  `include_unpublished` 쿼리 파라미터 추가(`include_merged`와 같은 패턴). **기존 API 소비자
  대상 동작 변경**임을 쿼리 파라미터 설명에 명시 — 정제 배치 실행 후 기본 목록의 노출 건수가
  줄어들 수 있음.
- `src/core/services/refinement_runner.py`: 구조화 추출 처리 직후 `skipped_reason`에 따라
  품질 판단 여부를 가른다 — `None`(성공)/`"no_text"`일 때만 `evaluate_quality()` 호출,
  `"parse_error"`/`"api_error"`(재시도 가능한 일시적 실패)는 버전/변경 관리의 "재시도 가능한 실패는
  판단을 보류한다" 원칙을 그대로 적용해 기존 `publish_status`를 안 건드림. `RefinementBatchSummary`에
  `published`/`review_required` 카운터 추가. **이 배치 자신의 활동 조회도
  `include_unpublished=True`로 바꿈** — 안 그러면 한 번 REVIEW_REQUIRED로 표시된 문서가 다음
  배치의 기본 필터에 걸려 영원히 재정제 기회를 못 얻는 회귀가 생김(설계 중 스스로 발견해 선제
  수정 — 버전/변경 관리의 "일시적 실패로 영구 스킵되면 안 된다" 회귀와 같은 계열의 함정).
- `scripts/run_refinement.py`: `published`/`review_required` 카운터를 콘솔 출력에 반영.
- `openapi.json`/`docs/api-reference.md` 재생성(경로 수 13개 그대로, 스키마에 필드만 추가).

이걸로 데이터 정제 파이프라인(프롬프트 인젝션 방어 포함) 코드/테스트 레벨 구현이 전부 끝났다. 실제 raw 데이터
기준 실측 검증(정확도/비용 관찰, 임계값 조정)은 `ANTHROPIC_API_KEY` 발급 후 별도로 필요하다.

`pytest -q`가 304건 → 327건(품질 게이트 단위 8건 + 리포지토리 5건 + 배치 실행기 통합 6건 +
API 계약 3건, 그 외 openapi 스키마 회귀 방지는 재생성으로 해결)으로 늘었다. `mypy src/` 전부
통과(90개 파일).

## 2026-09-17 — 관리자 품질 검토 화면 백엔드 구축

품질 게이트가 "HIDDEN은 자동으로 안 매김 — 관리 화면 몫"이라고 남겨둔 부분을 API로 구현. 새
UI(프론트엔드) 자체는 범위 밖 — 그 화면이 호출할 백엔드 엔드포인트 두 개만 만들었다.

- `src/infra/repositories/activity_repository.py`: `find_many()`/`find_many_typed()`에
  `publish_status` 필터 파라미터 추가(지정 시 `include_unpublished` 기반 `$or`/레거시 문서
  자동 포함 로직을 타지 않고 그 값으로 직접 필터링 — "REVIEW_REQUIRED만 정확히" 요구에
  "PUBLISHED 이외 전부"를 재사용하는 대신 새 필터를 추가하는 쪽을 택함). `set_publish_status
  (activity_id, *, publish_status)` 신규 — Mongo `_id` 기준, 기존 `apply_publish_status()`
  (opportunity_id 기준, 정제 배치 전용)와 별개 경로다. `quality_issues`는 건드리지 않는다(감사
  기록 보존 — 관리자가 상태만 바꿔도 게이트가 남긴 판정 사유는 지워지지 않아야 한다는 엔지니어링
  판단으로 결정).
- `src/api/services/activity_service.py`: `list_review_queue(page, page_size)`(REVIEW_REQUIRED
  고정 필터 + 기존과 동일한 MAX_PAGE_SIZE 상한), `set_publish_status(activity_id, publish_status)`
  (`ALLOWED_PUBLISH_STATUSES` = {PUBLISHED, REVIEW_REQUIRED, HIDDEN} 검증 → `InvalidPublishStatusError`,
  값 검증이 대상 존재 확인보다 먼저라 404보다 400이 우선) 추가.
- `src/api/schemas/activity.py`: `ActivityPublishStatusUpdate` 신규(`publish_status: str`).
  `Literal`로 강제하지 않은 이유: 그러면 위반 시 FastAPI가 자동으로 422를 반환하는데, 요구사항이
  "잘못된 값은 400"이라 서비스 계층에서 직접 검증해 400으로 변환하는 경로가 필요했음.
- `src/api/routers/activities.py`: `GET /activities/review-queue`(신규, `/{activity_id}`보다
  먼저 등록 — 안 그러면 FastAPI가 "review-queue" 문자열을 activity_id 경로 파라미터로 매칭해버림),
  `PATCH /activities/{activity_id}/publish-status`(신규, `InvalidPublishStatusError`→400,
  `ActivityNotFoundError`→404).
- `docs/data-refinement.md`에 "관리자 품질 검토 API" 절 추가, "아직 구현되지
  않음"에서 그 항목을 "백엔드는 끝났고 UI만 남음"으로 갱신.
- `openapi.json`/`docs/api-reference.md` 재생성(경로 수 17개 → 19개: `GET /activities/review-queue`,
  `PATCH /activities/{activity_id}/publish-status`).

인증(auth)은 이번에도 붙이지 않았다 — `docs/deployment-gcp.md` "다음 단계"에 이미 명시된 대로
전체 API가 아직 인증 없이 동작하는 데모/1차 구현 범위라, `HIDDEN` 지정처럼 파급력이 큰 조작도
당장은 별도 권한 검사 없이 호출 가능하다(추후 auth 도입 시 함께 다룰 사안 — 이번 작업 범위 밖).

`pytest -q`가 351건 → 369건(리포지토리 단위 6건 + 서비스 단위 6건 + API 계약 6건, 그 외 openapi
스키마 회귀 방지는 재생성으로 해결)으로 늘었다. `mypy src/` 전부 통과(95개 파일).


## 2026-09-14 — 버전/변경 관리 착수 전 통합 검증 + Should-fix 1건 수정

텍스트 추출부터 교차 출처 중복 병합까지가 각각 배치별로는 재검토됐지만, "전체 파이프라인이 하나로 이어져 실제로 동작하는가"
를 통합 관점에서 마지막으로 점검했다(mongomock + 모킹 클라이언트로 다중 소스
8건을 직접 구성해 `run_refinement_batch()`를 실제로 두 번 연속 실행).

**Blocking 없음** — 구조화 추출의 organization이 교차 출처 중복 병합 기관충돌검사에 실제로 쓰이는지,
구조화 추출의 eligibility_description이 자격 구조화에 실제로 전달되는지, 값 정규화의 금액 정규화가
구조화 추출 산출물에 실제로 체이닝되는지, 재실행 시 idempotent한지, 부분 실패 카운터 합이
실제 처리 결과와 정확히 맞아떨어지는지 전부 실행으로 확인됨.

**Should-fix 2건 발견**:
1. **재실행 시 이미 정제된 문서도 raw 변경 여부와 무관하게 매번 전체 AI 호출을 다시 한다** —
   `refined_at`/`category_classified_at`/`eligibility_classified_at`가 이미 있는데도 러너가
   전혀 참조하지 않음(직접 재현: 병합돼 숨겨진 문서만 재처리를 피하고 나머지 대다수는 매번
   재호출됨). **수정하지 않고 버전/변경 diff 엔진 스코프로 명시적으로 넘김** —
   "raw content_hash가 안 바뀌었으면 재추출 생략"이 정확히 버전/변경 관리가 풀어야 할 문제이기
   때문(대응 문서에 한계로 기록해둠).
2. **카테고리 분류 실패가 전혀 집계되지 않음** — `classify_category()`도
   `no_text`/`parse_error`/`api_error`를 반환하지만 러너는 `categorized`에 안 들어가는 것 외엔
   기록을 안 남겼다(구조화 추출 실패는 4종 카운터로 상세 추적되는 것과 비대칭). **즉시 수정**:
   `RefinementBatchSummary`에 `category_skipped_no_text`/`category_skipped_parse_error`/
   `category_skipped_api_error` 3종 추가, `scripts/run_refinement.py` 출력에도 반영. 재현
   회귀 테스트 1건 추가(구조화 추출은 성공, 카테고리 분류만 API 에러로 실패하는 시나리오).

`pytest -q`가 276건 → 277건으로 늘었다. `mypy src/` 전부 통과(87개 파일).

**종합**: 버전/변경 관리 착수 가능 판단. Should-fix #1은 그대로 버전/변경 관리의 요구사항
목록에 반영해 진행한다.

## 2026-09-14 — 버전/변경 관리 구축

같은 작업에서 이어서 진행. 직전 통합 검증에서 버전/변경 관리 스코프로 명시적으로 넘긴 "재실행 시
raw 불변 문서도 매번 재추출" 문제를 정확히 이 요구사항으로 풀었다.

- `src/core/services/versioning.py`(신규): `should_skip_refinement()`(raw content_hash가
  마지막 정제와 같으면 세 AI 호출 전부 건너뜀), `build_signature()`(evidence/confidence를 뺀
  "실제 값"만 비교하는 서명 — 이전과 다를 때만 버전을 올림("의미 있는 변경만 새
  버전으로"). 최초 정제(무→유)도 의미 있는 변경으로 쳐서 버전이 1(정제 전 기본값)→2로 오르는
  것으로 설계 — `refinement_version` 1은 "아직 정제 안 된 원본 상태"를 뜻한다는 해석.
- `src/core/types/persistence/common_activity.py`/`src/api/schemas/activity.py`: `refined_from_content_hash`
  (기본 None)/`refinement_version`(기본 1, `None`이 아닌 정수 기본값이라 `_to_dto()`에서
  regions/tags 때와 같은 클래스의 버그를 미리 방지해 특별 처리 추가) 필드 추가.
- `src/infra/repositories/activity_repository.py`: `apply_refinement_version()` 신규 — 세
  하위 작업(추출/분류/자격구조화)이 각각 다른 시점에 끝나는 것과 무관하게, "이번 정제 사이클이
  끝났다"는 표시(해시+버전)를 한 곳에서 한 번에 남긴다.
- `src/core/services/refinement_runner.py`: raw content_hash 비교로 스킵 여부를 먼저
  판단하고(`skipped_unchanged` 카운터 추가), 스킵 안 한 문서는 정제 전/후 서명을 비교해
  `refinement_version` 갱신 여부를 결정(`version_bumped` 카운터 추가). 카테고리 분류만 실패해도
  "이번에 이 raw 기준으로 시도는 했다"는 사실은 남도록 `apply_refinement_version()`은 개별
  하위 작업의 성공/실패와 무관하게 항상 호출.
- `openapi.json`/`docs/api-reference.md`/SDK 재생성(13개 경로 유지, SDK 0.5.0 — 스키마에 필드만
  추가돼 엔드포인트 수는 그대로).

`pytest -q`가 277건 → 297건(versioning 14건 + repository 3건 + 배치 실행기 통합 3건)으로
늘었다. `mypy src/` 전부 통과(88개 파일).

**아직 남은 것**: 품질 게이트 `publish_status`만 남았다 — 이걸로 데이터 정제 파이프라인
(프롬프트 인젝션 방어 포함) 코드/테스트 레벨 구현이 전부 끝난다. 여전히 실제 raw 데이터 기준 실측 검증은
ANTHROPIC_API_KEY 발급 후 별도 필요.

**재검토에서 발견·수정한 것**: Blocking 1건, Should-fix 2건.

- **Blocking**: `apply_refinement_version()`을 하위 작업(추출/분류/자격구조화)의 성공·실패와
  무관하게 항상 호출해, `parse_error`/`api_error` 같은 일시적 실패가 있어도
  `refined_from_content_hash`가 최신 raw 해시로 갱신돼버리는 문제 — raw가 그대로인 한
  `should_skip_refinement()`가 그 문서를 영원히 건너뛰어 실패를 고칠 기회 자체가 사라짐을
  재현(레이트리밋 실패 → raw 불변 → 재실행해도 영구 스킵). **수정**: 추출/자격구조화/카테고리
  분류 중 하나라도 `parse_error`/`api_error`였으면 해시 갱신을 보류하고(값이 바뀐 다른 작업이
  있으면 버전만 올림) 다음 배치에서 다시 시도되게 함. `no_text`(재시도해도 결과가 같음)만 기존
  동작(해시 갱신) 유지. 재현 회귀 테스트 3건 추가(추출 자체 실패 후 복구, 카테고리만 실패 후
  복구, no_text는 여전히 영구 스킵됨을 확인하는 대조군).
- **Should-fix**: (1) `build_signature()`가 `tags`/`regions`/혜택 목록/자격조건 그룹·조건의
  리스트 순서를 그대로 비교해, Claude가 같은 내용을 다른 순서로 반환하면(LLM 구조화 출력에서
  흔함) "의미 있는 변경"이 아닌데도 버전이 오르는 오탐 위험 — 순서 무관 컬렉션을 전부 `repr()`
  기준 정렬 후 비교하도록 수정, 기존 오도하는 테스트(순서가 다르면 서명도 달라야 한다고 잘못
  주장하던 테스트)를 정정하고 순서 무관성 회귀 테스트 3건 추가. (2)
  `src/core/types/persistence/common_activity.py`가 존재하지 않는 함수명 `_refinement_signature()`를
  언급하던 오타를 실제 함수명 `build_signature()`로 수정.

`pytest -q`가 297건 → 303건(회귀 테스트 6건 추가)으로 늘었다. `mypy src/` 전부 통과(88개 파일).

**재검토(같은 작업)**: Blocking/Should-fix 전부 재현·확인 완료, 문제없음. 커버리지 보강
권고 1건(버전 상승과 해시 갱신 보류가 같은 이터레이션에 동시에 일어나는 조합 — 실제 값이
바뀐 하위 작업과 재시도 가능한 실패가 함께 있는 경우) 반영: 회귀 테스트 1건 추가.
`pytest -q` 303건 → 304건. 이걸로 버전/변경 관리 최종 완료.

## 2026-09-12 — 데이터 정제 착수: 텍스트 추출 + AI 호출 공통 래퍼(프롬프트 인젝션 방어) 구축

> 이 항목부터 카테고리 재분류까지(아래 세 항목)는 별도 작업으로 진행됐지만 실제로는 커밋
> `d7b78e2` 하나로 함께 들어갔다(`git log` 기준 실제 커밋 일시 2026-09-12) — 날짜는 실제
> 커밋 이력에 맞춰 정정했다(정합성 재검토에서 지적).

`logs/opportunity-collector.md` "데이터 정제" 계획의 첫 배치. 데이터 의존성 순서(텍스트 추출 →
구조화 추출 → ...)에서 가장 먼저 필요한 두 가지를 만들었다 — 이후 모든 하위 작업(구조화 추출~품질 게이트)이
이 위에 쌓인다.

- `src/core/services/text_extraction.py`: raw 문서에서 자유 서술 필드만 뽑아 AI 입력용
  텍스트로 만드는 `extract_raw_text()`. 소스 11개별 화이트리스트 대신 "식별자/URL/타임스탬프/
  이미 파싱된 기간 필드" 공통 제외 규칙 하나를 전 소스에 적용하기로 결정 — 신규 필드 추가 시
  등록을 깜빡해 텍스트가 누락되는 사고를 막기 위함(순수 엔지니어링 판단).
- `src/core/services/ai_client.py`: `RefinementAIClient` — 이후 모든 Claude API 호출이
  거치는 단일 통로. 프롬프트 인젝션 방어는 계획 단계의 제약대로 "나중에 덧붙이지 않고
  처음부터" 구현: 원문을 `<UNTRUSTED_DOCUMENT>` 델리미터로 감싸고, `tool_choice`로 출력 스키마를
  강제해 인젝션이 출력 형식을 바꾸는 걸 API 레벨에서 차단.
- `src/api/core/config.py`에 `anthropic_api_key`/`anthropic_model`/
  `refinement_confidence_threshold`(품질 게이트 임계값 — 보수적으로 시작 후 조정 가능한 설정값,
  인터뷰 결정 #8) 추가. `.env.example`/`requirements.txt`(`anthropic` SDK)도 갱신.
- **ANTHROPIC_API_KEY는 아직 미발급 상태** — 실제 키 없이도 코드 정확성을 검증할
  수 있도록 `anthropic.Anthropic` 클라이언트를 모킹한 유닛테스트로 해피/엣지 케이스(정상 추출,
  tool_choice/델리미터 강제 확인, 인젝션 시도 문자열이 system 프롬프트로 새지 않는지, 응답에
  tool_use가 없을 때, API 에러 래핑, Settings 기본값 사용)를 전부 커버했다. 키가 발급되면 실제
  raw 데이터 기준 실측 검증이 추가로 필요하다(exit_conditions 완전 충족을 위해 남은 부분).
  이 키들은 향후 Infisical 연동 작업으로 관리 방식이 바뀔 수 있음을 인지하고 진행 — `Settings`
  클래스가 유일한 읽기 지점이라 그 전환 자체는 이 코드에 영향을 주지 않는다.

`pytest -q` 기존 160건 → 173건(신규 13건 추가, 기존 160건은 그대로 통과) / `mypy src/` 전부 통과.

**재검토에서 발견·수정한 것**: Blocking 2건 — (1) `_EXCLUDED_FIELD_NAMES`에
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

## 2026-09-12 — AI 구조화 추출 + 값 정규화 확장 구축

`logs/opportunity-collector.md` "2단계"의 두 번째·세 번째 배치. ANTHROPIC_API_KEY
발급 전이라도(여전히 미발급) 코드/테스트 레벨까지 최대한 진행했다.

- `src/core/services/structured_extraction.py`(신규): organization/application/
  eligibility_description/benefits/regions/tags/status를 추출하는 `extract_structured_fields()`.
  "근거 없는 확정 금지" 원칙을 `_evidence_completeness_cap()`으로 코드에 강제(evidence 없이
  값만 채우면 confidence를 0.4로 하향).
- `src/core/services/normalization.py`(신규): `normalize_regions()`(시도 17개 + NATIONWIDE
  자체 코드 — PM이 ISO/통계청 표준 대신 선택), `parse_krw_amount()`(benefits amount 원문에서
  KRW 숫자 추출). 자격조건 정규화는 자격 구조화에 전부 위임하기로 결정(범위 안 겹치게).
  이 세 가지 판단 지점(지역 코드 체계/금액 정규화 범위/자격조건 정규화 범위)은 Path B 방식으로
  AskUserQuestion을 통해 PM에게 직접 확인해 해소했다(Ouroboros MCP는 이번에도 연결 실패).
- `src/core/types/persistence/common_activity.py`: `OrganizationInfo`/`ApplicationInfo`/`BenefitItem`
  dataclass 추가, `CommonActivity`에 organization/application/benefits/regions/tags/status/
  refinement_confidence/refined_at 필드 추가(전부 기본값 있음 — 수집·저장 기반을 만들 때의 교훈대로 레거시 문서
  500 방지). `src/api/schemas/activity.py`에 대응 pydantic 모델 + `ActivityRead` 필드 추가.
- `src/infra/repositories/activity_repository.py`: `apply_refinement()` 신규 메서드(정제 결과를
  `opportunity_id` 기준으로 `$set`), `_to_dto()`가 중첩 dataclass(organization/application/
  benefits)와 리스트 필드(regions/tags)를 안전하게 복원하도록 확장.
- `openapi.json`/`docs/api-reference.md` 재생성.

**재검토에서 발견·수정한 것**: Blocking 1건(B1) — `extract_structured_fields()`가
Claude 응답의 중첩 객체를 `OrganizationInfo(**dict)` 식으로 무방비 언패킹해, 모델이 필수 키를
빠뜨리거나(예: `evidence` 생략) 스키마 밖 키를 덧붙이면 `TypeError`가 그대로 전파돼 배치 전체가
죽는 문제를 발견 — `.get()`/`isinstance` 기반 안전 헬퍼(`_safe_organization`/`_safe_application`/
`_safe_benefits`/`_safe_confidence`)로 재작성하고, 그래도 남는 이상 응답은
`skipped_reason="parse_error"`로 REVIEW_REQUIRED 처리하도록 수정. 재현 회귀 테스트 4건 추가
(필수 키 누락, 스키마 밖 키, 타입 불일치, 최상위 응답이 dict가 아닌 경우). Should-fix 2건 —
이 문서(`docs/data-refinement.md`)와 `logs/data-refinement.md`(이 파일)가 구조화 추출 배치를
전혀 반영 못 하고 있던 것을 이번에 함께 정리(이번 항목 자체가 그 수정). Should-fix로 지적된
"`status`에 evidence 검사가 없는 게 의도인지"는 의도적 설계임을 `_evidence_completeness_cap()`
docstring에 명시해 해소(원문 한 문장 인용이 아니라 문서 전체를 읽는 분류 판단이라 evidence
강제가 부자연스럽다는 근거 — 위 "아직 구현되지 않음" 절과 함께 대응 문서에도 반영).

수정 후 `pytest -q`가 185건(구조화 추출 배치, 회귀 검증 포함) → 204건(값 정규화 테스트
15건 + B1 회귀 테스트 4건 추가)으로 늘었다. `mypy src/` 전부 통과.

**2차 재검토(같은 작업)에서 발견·수정**: Should-fix 2건. (1) `parse_krw_amount()`가 억/만
등 서로 다른 패턴 타입이 한 텍스트에 섞이면(예: "3000만원 상당의 1억원") 텍스트상 먼저 나온
금액이 아니라 우선순위가 높은 패턴 타입(억)을 반환하던 버그 — docstring이 주장하는 "처음
매치되는 것 하나만 반환"과 실제 동작이 달랐다. 억/만/원 세 정규식을 우선순위 순서대로 따로
시도하던 방식을 하나의 교대(`|`) 정규식으로 합쳐 `re.search()`가 텍스트상 가장 먼저 나오는
매치를 자연스럽게 고르도록 재작성해서 실제로 고침(문서화만 하고 넘어가지 않음). 회귀 테스트
1건 추가로 `pytest -q` 205건. (2) 이 로그 파일 자체의 항목 순서가 한 번 꼬였던 것(이번 편집으로
바로잡음) — `mypy src/` 전부 통과.

**아직 남은 것**: `apply_refinement()`를 실제 raw+common 문서 전체에 돌리는 배치 스크립트가
없다(코드/테스트 레벨에서만 검증됨). ANTHROPIC_API_KEY가 여전히 미발급이라 실제 Claude API
호출 기준 실측 검증은 키 발급 후 별도로 필요.

## 2026-09-12 — 카테고리 8종 전환 + 배치 실행기 구축

같은 작업에서 이어서 진행. 인터뷰 결정(기존 데이터도 일괄 재분류)을 실제로 실행할 수 있는
코드까지 만들었다.

- `src/core/services/categorization.py`(신규): `CATEGORY_CHOICES`(8종 — 공모전/대외활동/
  채용/인턴/장학금/청년정책/주거/창업지원 — 이후 `CATEGORY_CHOICES`가 유일 진실)와
  `classify_category()`. 기존 4종→8종은 규칙 매핑이 아니라 AI 분류(내용을 읽어야 정확한
  세부 카테고리를 알 수 있어서). `status`와 같은 이유로 evidence는 요구하지 않음.
- `src/common/normalize.py`: bokjiro/youthcenter 수집 시점 기본값을 8종 목록에 없는
  `"government-policy"`에서 `"youth-policy"`(잠정값)로 변경 — 재분류 배치가 실제 카테고리로
  다시 채운다.
- `src/core/types/persistence/common_activity.py`/`src/api/schemas/activity.py`: `category_confidence`/
  `category_classified_at` 필드 추가(감사 기록). `ActivityRepository.apply_category()` 신규.
- `src/core/services/refinement_runner.py`(신규) + `scripts/run_refinement.py`(신규):
  `common_activities` 전체(또는 `--sources` 지정)를 순회하며 구조화 추출·값 정규화·카테고리 재분류를 한 번에
  적용하는 배치 실행기 — `scripts/run_collectors.py`와 동일하게 한 문서 실패가 배치 전체를
  멈추지 않는다(raw 문서 없음/텍스트 없음/파싱 실패 각각 개별 카운트).
- `openapi.json`/`docs/api-reference.md`/SDK 재생성.

`pytest -q`가 205건 → 221건(카테고리화 6건 + repository 3건 + normalize 회귀 1건 + 배치
실행기 6건)으로 늘었다. `mypy src/` 전부 통과(85개 파일).

**아직 남은 것**: `scripts/run_refinement.py`는 코드/테스트 레벨까지만 완성됐고, 실제 운영
데이터(약 1,228건)에는 아직 한 번도 실행되지 않았다(ANTHROPIC_API_KEY 미발급). 8종 카테고리
자체가 PM에게 최종 확정된 건 아니라는 점(`logs/opportunity-collector.md` 참고)도 남아 있는
전제다.

**재검토에서 발견·수정한 것**: Blocking 1건 — `RefinementAIClient.extract_structured()`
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
(85개 파일). 이걸로 자격조건 구조화 착수 전 재검토를 통과했다.

## 2026-09-12 — 자격 구조화 구축

같은 작업에서 이어서 진행. 확정된 범위대로 6종 조건 유형(age/region/education/employment/
income/date)을 전부 지원한다.

- `src/core/types/persistence/common_activity.py`: `EligibilityCondition`/`EligibilityRuleGroup`/
  `EligibilityRule` dataclass 추가. AND/OR/NOT/BETWEEN/IN을 완전 재귀 트리
  대신 2단 구조(그룹 간 AND, 그룹 내부 OR, NOT은 `negate` 플래그)로 표현하기로 결정 — 엔지니어링
  판단(실제 자격조건 대부분이 얕은 depth라 표현력 대비 구현 단순성이 낫다고 판단). `CommonActivity`에 `eligibility_rule`/`eligibility_confidence`/`eligibility_classified_at`
  추가(전부 기본값 있음).
- `src/core/services/eligibility.py`(신규): `structure_eligibility()`. 자동 판정 불가
  조건("심사위원 재량" 등)은 규칙화하지 않고 `manual_checks`에 원문 그대로 남김 — 근거 없이
  규칙을 지어내지 않는다는 원칙. organization/application/benefits와 동일한 evidence
  완전성 검사로 confidence 상한(0.4)을 강제.
- `src/api/schemas/activity.py`: 대응 pydantic 모델(`EligibilityCondition`/`EligibilityRuleGroup`/
  `EligibilityRule`) + `ActivityRead` 필드 추가.
- `src/infra/repositories/activity_repository.py`: `apply_eligibility_rule()` 신규(패턴은
  `apply_refinement()`/`apply_category()`와 동일), `_to_dto()`가 중첩 규칙 트리를 복원하도록 확장.
- `src/core/services/refinement_runner.py`: 구조화 추출 실행 직후 그 결과의
  `eligibility_description`을 바로 `structure_eligibility()`에 넘겨 같은 배치 안에서 처리하도록
  확장(별도 저장 후 재조회 없이 그 자리에서 이어 처리) — `RefinementBatchSummary`에
  `eligibility_structured` 카운터 추가. `scripts/run_refinement.py` 출력에도 반영.
- `openapi.json`/`docs/api-reference.md`/SDK 재생성.

`pytest -q`가 224건 → 241건(자격 구조화 11건 + repository 4건 + 배치 실행기 통합 2건)으로
늘었다. `mypy src/` 전부 통과(86개 파일).

**아직 남은 것**: 지금까지와 마찬가지로 실제 raw 데이터 기준 실측 검증은 ANTHROPIC_API_KEY
발급 후 별도 필요. 중복 제거/버전 관리/품질 게이트는 아직
착수 전.

**재검토에서 발견·수정한 것**: Blocking 없음. Should-fix 2건 — (1) 규칙 트리
구조(2단 AND-of-OR)가 "(대학생이면서 학점 3.0↑) 또는 (일반인이면서 경력 3년↑)" 같은
OR-of-AND("이중 트랙") 자격조건은 표현할 수 없다는 한계가 문서화돼 있지 않았음 —
`eligibility.py`/`common_activity.py` docstring과 이 문서에 명시하고, 모델이 이런 경우
`manual_checks`로 떨어뜨리도록 `_TASK_INSTRUCTIONS`에 지시를 추가(실제로 그렇게 동작하는지는
키 발급 후 실측 필요). (2) `refinement_runner.py`의 `eligibility_structured` 카운터 주석이
부정확했던 것("rule이 None이어도 반영으로 침" → 실제로는 rule이 None이면 애초에 반영 안 됨,
groups가 빈 배열이고 manual_checks만 있는 경우를 말한 것) 수정.

## 2026-09-12 — 교차 출처 중복 제거 구축

같은 작업에서 이어서 진행. 확정된 방침대로 완전 자동(유사도 임계값 이상 자동 병합) +
관리자 원복 가능 구조를 함께 만들었다.

- `src/core/services/dedup.py`(신규): `find_duplicate_candidates()`. 유사도 계산에
  Claude API를 쓰지 않고 표준 라이브러리 `difflib`로 결정론적 제목 유사도를 계산하기로 결정 —
  이 규모(~1,200건)에서 서로 다른 소스 쌍 전수 비교는 수십만 건이라 AI 호출로 처리하면
  비현실적("AI 호출 비용 상한 없음"이라는 전제는 문서당 1~2회 호출을 뜻한 것이지 O(n²) 페어와이즈
  비교까지 감안한 결정은 아니라고 판단 — 엔지니어링 판단). 양쪽 다 주관기관
  정보가 있는데 기관명이 다르면 제목이 같아도 병합 후보에서 제외(거짓 양성 감소). 이미 병합된
  문서는 비교 대상에서 제외해 연쇄 병합을 막되, 한 번 흡수한 primary는 계속 다른 복제본을
  흡수할 수 있게 함(3개 이상 소스에 올라온 활동 대응).
- `src/api/core/config.py`: `dedup_similarity_threshold`(기본 0.85) 추가 — 다른 임계값들과
  같은 "보수적으로 시작" 원칙.
- `src/core/types/persistence/common_activity.py`/`src/api/schemas/activity.py`: `merged_into`/
  `merge_confidence`/`merged_at` 추가(전부 기본값 있음). 병합은 필드를 실제로 합치지 않고
  포인터만 남기는 설계 — `also_available_on`(primary 쪽)과 `merged_into`(복제본 쪽)를 각각
  지우기만 하면 항상 원복 가능하다.
- `src/infra/repositories/activity_repository.py`: `merge_documents()`/`unmerge_document()`
  신규. `find_many()`/`find_many_typed()`에 `include_merged`(기본 `False`) 추가 — 병합된
  복제본은 기본적으로 조회에서 숨김.
- `src/api/routers/activities.py`: `GET /activities`에 `include_merged` 쿼리 파라미터 추가
  (기존 소비자 동작 불변 — 기본값 False), `POST /activities/{activity_id}/unmerge` 신규
  ("관리자가 병합을 분리할 수 있는 구조"를 API로 노출). `ActivityService`에
  `unmerge_activity()`/`ActivityNotMergedError` 추가.
- `src/core/services/refinement_runner.py`: per-document 루프가 끝난 뒤 교차 출처 중복 병합을 별도
  단계로 실행 — `sources` 필터는 dedup 단계에 적용하지 않음(다른 소스와 비교해야 하는 작업이라
  좁혀 돌려도 항상 전체를 대상으로 판단해야 함). `RefinementBatchSummary`에 `merged` 카운터 추가.
- `openapi.json`/`docs/api-reference.md`/SDK 재생성(13개 경로, 17개 SDK 함수 — `gen-sdk.mjs`
  `OPERATION_NAMES`에 `unmergeActivity` 매핑 추가).
- `docs/mongodb-schema.md`의 `also_available_on` 절이 "매칭 알고리즘 미구현"이라고 여전히
  서술하고 있던 것(교차 출처 중복 병합 구현 전 상태로 방치)을 발견해 함께 수정 —
  `logs/mongodb-schema.md` 참고. 이 로그 파일 자체의 항목 순서가 또 한 번 꼬였던 것(값 정규화
  관련 내용이 자격 구조화 절 끝에 붙어 있던 것)도 이번에 바로잡음.

`pytest -q`가 241건 → 269건으로 늘었다(신규/확장된 4개 테스트 파일 합산 — 정확한 파일별 내역은
`git diff` 참고, 이전 버전 문구가 산술이 안 맞는다는 걸 세 번째 재검토가 지적해 이번에
빼고 검증 가능한 총량만 남김). `mypy src/` 전부 통과(87개 파일).

**재검토에서 발견·수정한 것**: Blocking 2건. (1) 연쇄 병합(chain-merge) 버그 —
`find_duplicate_candidates()`가 한 스냅샷 기준으로 후보를 계산한 뒤 `refinement_runner.py`가
그걸 순차 적용하는데, `merge_documents()`가 primary 자신이 그새 다른 문서에 흡수된 상태인지
확인하지 않아 "복제본의 복제본"이 실제로 생김을 3개 소스 시나리오로 재현 — `merge_documents()`
가 적용 직전에 `merged_into` 체인을 끝까지 따라가 항상 최종 root로 병합하도록 수정
(`_resolve_merge_root()` 추가), 이미 같은 root로 병합된 쌍을 다시 병합 시도하면 idempotent
성공 처리. (2) 완전 자동 병합 임계값(0.85)의 실제 오탐 사례 — "2026 하계 인턴십" vs "2026
동계 인턴십"(0.909), "2026 청년 채용" vs "2027 청년 채용"(0.900), "경기도 일자리 박람회" vs
"경상남도 일자리 박람회"(0.870)가 전부 임계값을 넘어 자동 병합 대상이 되는 걸 재현 — 제목에서
읽히는 연도/계절/차수(`_temporal_conflict`)와 지역(`_regions_conflict`, `normalization.py`의
`REGION_CODES` 재사용)이 서로 다르면 유사도가 높아도 후보에서 제외하도록 방어선 추가(양쪽 다
신호가 있을 때만 충돌로 봄 — 정보 비대칭은 병합 거부 사유로 안 씀). 회귀 테스트 7건 추가
(`pytest -q` 269건 → 276건). Should-fix 3건도 함께 반영: 문서의 "연쇄 병합 방지" 서술 정정,
`docs/deployment-gcp.md` "다음 단계" 인증 목록에 `/source-configs`·`/activities/{id}/unmerge`
추가(`logs/deployment-gcp.md` 참고), 이 로그의 테스트 건수 산술 오류 정리(바로 위 문단).

**아직 남은 것**: 지금까지와 마찬가지로 실제 raw 데이터 기준 실측 검증은 ANTHROPIC_API_KEY
발급 후 별도 필요(단, dedup 자체는 결정론적 로직이라 API 키 없이도 실제 raw 데이터로 검증
가능 — 아직 실행 안 함). 버전 관리/품질 게이트는 아직 착수 전.

