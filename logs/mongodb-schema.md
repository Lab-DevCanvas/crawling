# `docs/mongodb-schema.md` 변경 이력

> 대응 문서: [`../docs/mongodb-schema.md`](../docs/mongodb-schema.md). 이 파일은 로그다 — 현재
> 스키마/중복 방지 규칙은 대응 문서를 본다.

## 2026-12-29 — v2.34 출처별 벡터 생성률 점검 추가

## 2026-12-29 — v2.33 저장 공고 기반 추천 실험 반영

## 2026-12-29 — v2.32 추천 점수 구간별 반응 집계 추가

## 2026-12-28 — v2.31 개인 추천 행동과 일별 집계 범위 기록

## 2026-12-27 — v2.30 공개 검색과 달력 캐시 및 검색 카드 페이지 처리

공개 검색과 달력 캐시 및 검색 카드 페이지 처리에 맞춰 동작 설명을 갱신했다.

## 2026-12-25 — v2.29 실행 이벤트 묶음 쓰기

- `search_trace_events`를 이벤트마다가 아니라 요청이 끝날 때 묶어서 쓴다. 문서 모양과 인덱스는 같다.

## 2026-12-23 — v2.28 포스터 일반 요청 집계

일반 요청의 월 사용량과 기존 월 문서 초기화 기준을 기록했다.

## 2026-12-23 — v2.27 중분류 동의어와 의미 검증

- 직접 키워드가 없는 인용에서 동의어와 목적을 검사하는 조건과 결과 필드를 기록했다.

## 2026-12-23 — v2.26 탐색 중분류 51개와 근거 검증

- 중분류 여섯 개를 추가하고 인용의 공백 복원과 미확정 사유별 집계를 설명했다.

## 2026-12-22 — v2.25 홈과 탐색 목록 최적화

카드 조회의 날짜 경계와 정렬, 사전 생성 범위를 기록했다.

## 2026-12-22 — v2.24 공개 캐시 버전

공개 조회 키와 버전 교체, 운영자 변경에 따른 무효화 기준을 기록했다.

## 2026-12-22 — v2.23 활동 조건 필드

수집 공고의 시도 코드와 진행 방식 저장 계약을 추가했다.

## 2026-12-21 — v2.22 탐색 분류와 공개 집계

대분류·중분류 필터와 기존 공고 보충 절차, 선택적 AI 판정의 검증 조건을 기록했다.

## 2026-12-18 — v2.21 마감된 공고를 진행 중으로 내보내지 않는다

마감일이 지났는데 저장된 상태가 "진행 중"인 공고가 9,805건이었다. 마감된 공고는 다시 수집되지 않아
상태를 고칠 기회가 없었다. 읽을 때 마감일로 다시 판정하게 했다.

## 2026-12-18 — v2.20 조회수만 바뀐 원문은 새 버전으로 보지 않는다

원문 이력의 대부분이 조회수나 분류 목록의 순서만 다른 복제본이었고, 그 크기가 무료 저장 공간의 상한에
가까워지는 주된 원인이었다. 두 가지를 변경 판정에서 뺐다. 이미 저장된 해시는 다시 계산하지 않는다 —
해시를 바꾸면 정제와 검색 색인이 모든 공고를 다시 처리한다.

## 2026-12-17 — v2.19 요약 예시 수정

요약 예시가 기관명이어서 본문으로 바꾸고, 본문이 없을 때의 값을 적었다.

## 2026-12-17 — v2.18 구조화 필드를 수집 시점에 채운다

규칙으로 확정되는 필드의 쓰기 주체와 정제 값 보호 규칙을 기록했다.

## 2026-12-15 — v2.17 원문 상태와 수동 공개 설정 분리

- 반복 확인에 따른 노출 제외와 복구 조건을 기록했다.

## 2026-12-15 — v2.16 포스터 인식 결과와 월별 요청 수 저장

- 포스터 인식 결과와 월별 요청 수 저장 내용을 반영했다.

## 2026-12-14 — v2.15 사람인 홈페이지 지원 주소 수집

- 공개 모바일 상세의 지원 목적지를 대표 홈페이지와 분리하고 기존 공고 보충 절차를 반영했다.

## 2026-12-14 — v2.14 수집 원문 표시 모델 추가

수집 원문 표시 모델 추가을 반영했다.
## 2026-12-12 — v2.13 디스크를 지키는 쪽으로 보관 정책을 다시 두었다

기계 로그 보관이 14일로 바뀌어, `marketing_posts`를 **지우지 않는** 이유를 설명하며 대조하던
숫자를 맞췄다(기계 로그 14일·작업 이력 1개월·사고 이력 90일). 스키마 자체는 그대로다.

## 2026-12-11 — v2.11 발행 이력 컬렉션을 적었다

`marketing_posts`의 필드와 `(platform, item_id)` 유일 색인, 왜 `ensure_indexes()`가 아니라
회차 시작에서 세우는지, 보존 기간(영구)을 적었다.

## 2026-12-09 — v2.10 수집 시점 홈페이지 지원 URL 계약

수집 시점 홈페이지 지원 URL 계약를 추가했다.

## 2026-11-16 — v2.9 검색 실행 이벤트 컬렉션

요청·메시지 식별자로 검색 단계 결과를 연결하는 내부 진단 계약과 해당 문서의 책임 범위를 갱신했다.

## 2026-11-02 — v2.8 실패 기록과 한도 표시 컬렉션, 배치 연결 제한

`collection_failures`와 `source_quota_markers`를 더했다. raw 문서가 항상 한 회차의 온전한 내용이 되도록 새 내용에 없는 필드를 지운다. 5초 서버 선택 제한은 API 경로에만 두고 배치는 30초로 나눴다.

## 2026-11-02 — v2.7 탈퇴한 작업공간의 재생성 방지

계정 닉네임과 탈퇴 동작 및 동시 저장 방어를 현재 구현에 맞게 문서화했다.

## 2026-11-01 — v2.6 개인 작업공간 저장 구조

로그인한 호출자의 저장·지원 계획·대화 데이터를 분리하고 동시 덮어쓰기 방어와 입력 한도를 문서화했다.

## 2026-10-10 — v2.5 세션 컬렉션을 적었다

계정 계층이 로그인 세션을 문서 저장소에 둔다. 만료를 우리가 치우는 배치를 두지 않고 TTL 인덱스에
맡긴 이유는 그 배치가 멈춘 것을 아무도 모르는 동안 만료된 세션이 계속 통과하기 때문이다.

대신 TTL 감시가 분 단위로 돌아 **즉시 지워지지 않는다**는 것을 함께 적었다. 문서가 남아 있는 것이
세션이 유효하다는 뜻이 아니므로 판정은 만료 시각을 직접 본다.

## 2026-10-07 — v2.4 원격 main과 RAG 문서 통합

신규 수집기·관계형 저장소·비밀값 중앙 관리와 RAG 구현 문서를 함께 보존했다.

## 2026-10-06 — v2.3 크롤링 연동 증분 색인

원장 트랜잭션 outbox와 읽기 전용 소비자, 공고별 색인 교체·삭제 및 재시도 정책을 반영했다.

## 2026-10-03 — v2.3 raw 문서의 중첩 목록 필드를 명시했다

주택청약 두 소스가 들어오면서 `raw_lh_apply`에 처음으로 중첩 목록 필드가 생겼다
(`house_types`, `attachments`). 그때까지 모든 raw DTO가 평평한 문자열 필드만 가져서 "raw는
납작하다"는 전제가 암묵적으로 깔려 있었는데, 보증금·월임대료·전용면적은 공고가 아니라 주택형
단위로 정해지므로 눌러 담으면 어느 주택형의 값인지가 사라진다. 그 전제가 더 이상 참이 아님과,
`content_hash` 계산·`_to_dto()` 복원에 추가 처리가 필요 없다는 사실을 함께 적었다.

소스 수를 숫자로 박아 둔 서술("현재 11개 소스", "다른 9개 소스")은 소스가 늘 때마다 조용히
틀리게 되므로 `SOURCE_REGISTRY` 기준 서술로 바꿨다.

## 2026-09-20 — v2.2 죽은 하위호환 별칭 서술 제거

`src/collectors/registry.py`가 "하위호환 별칭"으로 제공하던 `RAW_ID_FIELDS`를 import하는 코드가
저장소에 하나도 없었다. 유지할 대상이 없는 별칭이라 심볼 자체를 없앴고, 그것을 코드 예시로 싣던
이 문서의 블록과 본문 인용 두 곳을 `SOURCE_REGISTRY` 기준으로 고쳤다. 대신 "읽는 쪽은 언제나
`SOURCE_REGISTRY` 하나만 본다 — 조각별 목록을 따로 재노출하지 않는다"는 현재 원칙을 적었다.

## 2026-09-20 — v2.1 존재하지 않는 절·원칙 이름 인용 정정

"검색 인덱스" 절이 `docs/secrets-and-config.md`/`docs/deployment-gcp.md`의 "0원 유지" 원칙을
근거로 들고 있었는데, 두 문서 어디에도 그런 이름의 원칙이 없다. 실제로 그 판단을 담고 있는 절
두 개(무료 티어 VM 선택 근거, Atlas M0 선택)를 이름 그대로 가리키게 고쳤다.

같은 작업에서 이 문서의 절 이름을 인용하던 코드 두 곳도 실제 제목과 맞췄다 —
`src/api/routers/activities.py`(없는 "커서 vs 오프셋" 절 → `GET /activities/search` 절)와
`src/core/types/persistence/common_activity.py`("교차 출처 병합" → "교차 출처(cross-source)
병합"). 라우터 docstring은 `openapi.json`·`docs/api-reference.md`에 그대로 들어가므로 생성물도 함께
재생성했다.

## 2026-09-19 — v2.0 필드 추가 절차 신설 · 예외 서술 정정 · 저장소 밖 전제 제거

- **"`common_activities`에 필드를 하나 추가하는 절차" 10단계를 신설했다.** 가장 자주 하는 작업인데
  절차를 소유한 문서가 없어, `activity_dto_mapper.py`의 특수 필드 등록·`src/api/schemas/activity.py`
  노출·수집/정제 중 어느 시점에 채울지·`CURRENT_SCHEMA_VERSION`을 올릴지·코드젠 4종 중 무엇을 다시
  돌릴지가 전부 코드 주석에만 있었다. `src/core/AGENTS.md`는 이 절차로 링크만 한다.
- 공개 검색 API 절의 404 서술을 정정했다. `ActivityNotFoundError → HTTPException(404)`,
  오류 바디 `{"detail": "..."}`로 적혀 있었으나 코드에 `HTTPException`은 없고 바디는 RFC 9457
  `ProblemDetail`이다. `HTTPException` 직접 raise는 CI가 막는 하드 규칙이라 그대로 따라 짜면
  검사에 걸렸다. 예외·상태코드의 단일 진실인 `exceptions.md`로 링크만 하도록 바꿨다.
- 저장소 밖 요구사항 문서·프로세스를 전제한 서술을 저장소 안 사실로 다시 썼다 — "사용자 원 요청",
  "사용자 명시 제약", "그 위에서 다음 두 가지를 확인/보강했다", "다음 작업에서 PM/엔지니어링이
  결정한다", "10분이라는 기준", "요건은 기존 `ActivityRead`가 이미 만족한다".
- "이번에 추가했다", "기존에는 … 이번에", "실제로 발견돼 정리함", "두 선택지를 저울질했다/B를
  골랐다"류의 변경 서사를 현재 상태 서술로 바꿨다.

## 2026-09-19 — v1.2 repository 분해 표 중복 제거, 임베딩 보류 사유 이관

- `ActivityRepository`의 책임별 부속 모듈 표가 이 문서와 `docs/layer-responsibilities.md` 양쪽에
  있었다. 분해 규칙 자체는 레이어 규칙이므로 `layer-responsibilities.md`가 소유하게 하고, 이 문서에만
  있던 메서드 이름 정보는 그쪽 표로 옮긴 뒤 여기서는 한 문단 + 링크로 줄였다. 함께 있던 "이 분해로
  계약은 전혀 바뀌지 않았다"는 변경 서사도 지웠다.
- "보류(제품/예산 결정 필요): 의미 검색(임베딩) 생성" 절에서 왜 보류인지를 설명하던 부분을
  `docs/limitations.md`로 넘기고, 여기에는 스키마에 예약 필드를 둔 사실만 남겼다.
## 2026-09-18 — v1.0 ActivityRepository 분해 반영·문서 헤더 규격 도입

`src/infra/repositories/activity_repository.py`(628줄)를 책임별로 쪼갠 리팩터를 문서에 반영하고,
같은 기회에 이 문서를 저장소 자기완결 규칙에 맞게 정리했다. 세 갈래 작업이다.

**1. 새 파일 구성 반영.** `ActivityRepository`는 이제 얇은 진입점이다 — upsert와 단건 조회, 공개
상태 수동 지정만 직접 수행하고 나머지는 `activity_query_builder.py`(필터·키워드 쿼리 dict 조립,
DB 접근 없음) / `activity_search_repository.py`(`ActivitySearchRepository` — 목록·키워드·커서
조회 실행) / `activity_dto_mapper.py`(`to_dto()`) / `activity_refinement_writer.py`
(`ActivityRefinementWriter`의 `apply_*`) / `activity_merge_repository.py`
(`ActivityMergeRepository`)에 위임한다. 문서의 "RawRepository / ActivityRepository" 절에 이
위임 표를 추가하고, 키워드 검색 절·커서 설계 절·병합 절·코드 발췌 주석의 파일 경로를 실제 구현
위치로 고쳤다. **호출자가 보는 계약은 하나도 바뀌지 않았다**는 점을 각 대목에 명시했다 — 공개
메서드 이름·시그니처와 `src/core/ports/activity_repository.py`의 Protocol이 그대로이므로, 이
문서가 `find_many()`/`merge_documents()` 같은 이름을 쓸 때 호출 방법은 예전과 동일하고 괄호 안
경로만 "실제 구현이 어디 있는지"를 가리킨다. 문서를 읽는 사람이 파일이 늘어난 것을 계약 변경으로
오해하지 않게 하려는 의도다.

키워드 검색 필드 목록이 `src/core/types/persistence/keyword_search.py`의 단일 출처
(`KEYWORD_SEARCH_FIELD_WEIGHTS`/`KEYWORD_SEARCH_FIELDS`)가 된 것도 인덱스 절에 적었다 — 텍스트
인덱스 정의(`src/infra/db.py`)와 정규식 폴백 쿼리(`activity_query_builder.build_regex_query()`)가
둘 다 이 상수를 읽는다. 이전에는 양쪽이 각자 필드를 하드코딩하고 있어 "인덱스는 세 필드를
색인하는데 폴백은 두 필드만 본다"는 조용한 불일치가 언제든 생길 수 있었다. 인덱스 표에서는 읽는
사람 편의를 위해 필드를 계속 나열하되, 그 값이 표가 아니라 상수 파일에서 온다는 것을 표와 본문에
함께 밝혔다. 같은 맥락으로 `CURRENT_SCHEMA_VERSION`/`CURRENT_PROCESSING_VERSION`이
`src/core/types/persistence/schema_versions.py`로 옮겨간 것과, 읽기 경로(`to_dto()`가 값 없는
레거시 문서를 복원할 때 쓰는 기본값)도 같은 상수를 본다는 사실을 적었다 — 종전에는 읽기 경로가
리터럴 `or 1`을 쓰고 있어서, 버전을 올리면 쓰기 경로만 따라 올라가는 버그가 있었다(이번 리팩터에서
수정).

**2. 저장소 밖 참조 제거.** 이 문서에는 요구사항 관리 티켓 코드, 저장소 밖 요구사항 문서·스프레드
시트, 회차 번호가 붙은 인터뷰 참조가 34건 남아 있었다. 저장소만 clone한 사람이 코드와 문서만 보고
이해할 수 있어야 한다는 원칙에 어긋나므로 전부 걷어냈다. 다만 **지우면서 내용을 잃지 않는 것**을
원칙으로 삼아, 티켓 코드가 있던 자리를 저장소 안의 사실(필드명, 파일 경로, 동작 설명, 다른 절
제목)로 다시 썼다. 티켓 코드를 제목으로 쓰던 세 절은 내용을 설명하는 제목으로 바꿨다 — "검색 인덱스
— 별도 검색 엔진 없이 MongoDB 네이티브 인덱스로 구현", "원문·대표 공고·버전 3계층 — 추적 가능성과
필수 필드 제약", "공개 검색·상세 API — 새 커서 검색 엔드포인트 + 기존 상세 API 재사용". 하위 절
제목도 마찬가지로 번호를 그대로 옮긴 이름 대신 "인덱스
목록", "삭제·취소·비노출 변경도 색인에 동일 반영", "이 설계가 보장하는 것", "검증 방식"처럼 내용을
드러내는 제목으로 바꾸고, 그 절을 가리키던 본문 문구도 함께 고쳤다.
`python -c "... external_refs.check_file(...)"` 검사는 이제 빈 리스트를 반환한다.

**3. 문서 헤더 규격 도입.** 제목 바로 아래를 다른 문서(`docs/exceptions.md` 등)와 같은
`> 버전: · 최종 갱신:` + `> 역할/범위:` 두 줄 형식으로 통일했다. 기존의 "**이 문서의 역할/범위**"
문단과 "**최종 갱신**" 줄을 이 두 줄로 흡수했고, 범위 설명에 "그 위에 어떤 인덱스·검색 경로를
두는지"를 덧붙였다 — 문서 절반이 검색 인덱스와 검색 API를 다루는데 기존 범위 문구는 컬렉션 구조와
중복 방지 키만 언급하고 있었기 때문이다. 이 문서는 버전을 처음 부여하므로 1.0이다.

## 2026-09-18 — v1.0 `/raw/{source}` 응답 타입 서술 갱신, 문서 헤더에 버전 부여

`/raw/{source}` 절의 "응답은 소스마다 필드가 달라 dict 그대로 내려준다"는 서술이 더 이상 사실이
아니라서 고쳤다 — 이제 `source` 필드를 discriminator로 쓰는 판별 유니온(`RawItemResponse`)이고,
유니온 멤버는 소스별 raw dataclass에서 `scripts/gen_raw_item_schemas.py`가 생성한다. 버전 이력
조회만 저장 문서를 그대로 싣는 이유(메타데이터·옛 필드 보존)도 함께 적었다. 문서 헤더를 버전
규격(버전/최종 갱신 + 역할/범위) 두 줄로 맞추면서 본문에 흩어져 있던 갱신일 줄을 없앴다.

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

## 2026-09-18 — v1.1 추적성 테스트 파일명 갱신

`tests/unit/test_opportunity_traceability.py`를 저장소 도메인 용어에 맞는 `tests/unit/test_raw_to_common_traceability.py`로 개명해 참조를 갱신했다(raw → common → 버전 이력 조회 경로를 검증하는 테스트다).

## 2026-09-17 — 기회 검색·상세 API — 커서 검색 엔드포인트 추가, 상세 API는 기존 필드로 충족

선행 작업(통합 저장 스키마 → 검색 인덱스) 둘 다 완료된 뒤 진행. 검색 인덱스가 이미
`ActivityRepository.find_many()`에 갖춰둔 `region`/`keyword` 검색·필터 위에 공개 API 계약(커서
페이지네이션, 404/400 표준 오류)만 얹었다 — 검색 능력 자체를 새로 구현하지 않았다.

- **`GET /activities/search`(신규 엔드포인트)** — 기존 `GET /activities`(오프셋, FE SDK가 이미
  코드젠으로 소비 중)는 그대로 두고 새 경로를 추가했다. **엔지니어링 판단(트레이드오프 명시)**:
  커서 페이지네이션으로 기존 엔드포인트를 전환하면 SDK breaking
  change이므로, 기존 계약을 안 건드리는 신규 엔드포인트를 골랐다 — API 표면이 늘어나는 비용은
  감수. 상세 근거는 `docs/mongodb-schema.md`의 "기회 검색·상세 API" 절 "판단(엔지니어링 트레이드오프)".
- **커서 설계**: 정렬/커서 키를 `last_seen_at`(재수집마다 갱신돼 불안정) 대신 불변 `_id`로
  고정 — `ActivityRepository.find_many_cursor()` 신규 추가. `_id` 내림차순 + `_id < cursor`
  조건으로 다음 페이지를 가져와, 순회 도중 삽입/삭제가 있어도 이미 반환한 id 집합에 중복·누락이
  생기지 않음을 설계·테스트 양쪽으로 증명(아래 테스트 항목).
- **새 필터**: `deadline_before`/`deadline_after`(기존 `period_end` 재사용, ISO 문자열 사전순
  비교), `eligibility`(자격 구조화 `eligibility_rule.groups[].conditions[].field` 필터 — 판정이
  아니라 "이 필드 유형의 구조화 조건을 가졌는지"만 거른다 — 사용자 프로필 대조 판정과 명시적으로 분리).
- **상세 API(`GET /activities/{activity_id}`)**: 요구("정규화값+출처+갱신시각+근거")를 기존
  `ActivityRead` 필드(구조화 추출·자격 구조화·병합 결과)가 이미 만족해 새 필드를 추가하지 않았다. 404도 기존
  `ActivityNotFoundError` 경로를 재사용.
- **신규 코드**: `ActivityRepository.find_many_cursor()`/`_apply_keyword_clause()`,
  `ActivityService.search_activities()`/`InvalidCursorError`, 라우터
  `GET /activities/search`(`src/api/schemas/activity.py`의 `ActivitySearchResponse`).
- **테스트**: `tests/api/test_activity_search.py`(신규, 12건) — 계약(응답 스키마·필터·기본 노출
  규칙·404/400) + 페이지네이션 순회 정합성(정적 순회, 순회 도중 삽입, 순회 도중 삭제 3가지
  시나리오로 "중복·누락 없음"을 실제로 재현·검증). `python scripts/gen_openapi_spec.py`/
  `gen_api_docs.py` 재생성(20개 경로). `pytest -q` 397건(기존 385 + 신규 12) · `mypy src/`
  95개 파일 전부 통과.
- **범위 밖(제품 판단 필요)**: `/activities`를 커서로 전환할지(위 트레이드오프의 반대 선택지 A)는
  API 표면 유지보수 비용 대 SDK 메이저 버전업 비용을 저울질하는 제품 판단이라 이번 작업에서
  결정하지 않았다.

## 2026-09-17 — 검색 인덱스 생성·갱신 — 별도 검색 엔진 없이 MongoDB 네이티브 인덱스로 구현

선행 작업은 통합 저장 스키마였다. 초기 계획에 있던 "IndexDocument/Indexer Worker"라는
표현이 별도 검색 인프라를 전제한 것처럼 보였지만, "0원 유지" 원칙(Atlas M0/e2-micro 무료 티어를
지켜온 이 저장소의 기존 판단 기준)에 따라 Elasticsearch 등 새 서비스를 두지 않고
`common_activities` 위의 MongoDB 네이티브 인덱스(`$text` + 필터 필드 인덱스)로 범위를 좁혔다 —
자세한 설계 근거는 `docs/mongodb-schema.md`의 검색 인덱스 절.

- `src/infra/db.py`에 `_ensure_search_indexes()` 추가(`ensure_indexes()`가 호출) — 텍스트
  인덱스(title/organization.name/summary 복합, `default_language="none"`) + category/regions/
  period_status/period_start+end/publish_status 단일 인덱스.
- `ActivityRepository.find_many()`/`find_many_typed()`에 `region`(필터)/`keyword`(텍스트 검색)
  파라미터 추가 — 기존 source/category/period_status/publish_status 필터 로직은 새 헬퍼
  `_build_filter_query()`로 추출해 키워드 검색 경로와 공유(중복 방지). 키워드 검색은 `$text`를
  먼저 시도하고, 실패하면(mongomock 4.3.0이 `$text` 연산자를 미지원 — 이 저장소 테스트 전체가
  mongomock 기반이라는 원칙과 충돌) `$regex` 기반 대소문자 무시 부분 일치로 자동 폴백한다
  (`_find_many_with_keyword()`/`_find_many_with_keyword_regex()`). 이 폴백 덕분에 실제 Mongo
  없이도 키워드 매칭 동작 자체를 pytest로 검증할 수 있다.
- **처리 규칙 3(삭제·비노출도 색인에 반영)**: 인덱스가 `common_activities`와 별개 저장소가
  아니라 그 컬렉션 자체의 속성이라, 쓰기(publish_status 변경/삭제)와 색인 갱신이 원천적으로
  같은 연산이다 — "10분 이내 색인 갱신" 요구를 동기적 설계로 트리비얼하게 만족(실측
  지연 0에 수렴). "DB와 검색 인덱스의 공개 문서 수가 일치한다"는 두 "저장소"가 사실 하나이므로
  항상 참.
- **예외 처리 조항("색인 실패 시 재처리 큐") 미구현**: 이 설계에서는 "DB 쓰기는 성공했는데
  색인만 실패"하는 실패 모드 자체가 존재하지 않는다(하나의 Mongo 쓰기가 문서+인덱스를 함께
  갱신) — 존재하지 않는 실패 모드를 위한 큐를 만들지 않고 이 판단을 문서에 명시.
- **재색인 명령**: `scripts/reindex_search.py` — 최초 배포/인덱스 드롭 사고 복구용 독립 CLI
  (평상시엔 `ensure_indexes()`가 앱 기동/`run_collectors.py`마다 자동 보장).
- **보류(PM/예산 결정 필요)**: 처리 규칙 2 "의미 검색용 임베딩 생성"은 구현하지 않았다 —
  Opportunity 건마다 임베딩 API를 호출하는 건 실비용이 드는 제품 결정이라 이번 작업 범위 밖.
  `CommonActivity.embedding: list[float] | None = None`/`ActivityRead.embedding` 예약 필드만
  추가해 나중에 하위호환 마이그레이션 없이 채울 수 있게 해뒀다. 어떤 임베딩 API/비용/호출량인지는
  다음 작업에서 결정.
- `openapi.json`/`docs/api-reference.md`를 `embedding` 필드 추가 때문에 재생성. `pytest -q`
  385건(신규 14건)·`mypy src/`(95개 파일) 전부 통과.

## 2026-09-17 — Opportunity 표준 스키마·저장 감사 + 잔여 갭 해소

Phase 3(저장·검색)의 첫 요구사항. 감사 결과 "Opportunity/OpportunitySource/OpportunityVersion"
3-엔터티 모델은 이미 `common_activities`/`raw_<source>`/`raw_<source>_versions`(+
`refinement_version`, 버전/변경 관리)로 사실상 구현돼 있었다 — 새 추상화를 만들지 않고 이름만 다른
기존 구조를 그대로 인정하고 잔여 갭만 메웠다:

- **raw→common 조회 연결 지점 추가**: `ActivityRepository.find_by_opportunity_id()`/
  `find_by_opportunity_id_typed()` — raw 문서의 `source`+`source_native_id`로 계산한
  `opportunity_id`로 대표 공고(common)를 바로 조회할 수 있게 함(이전엔 이 방향의 조회 메서드가
  없었음). `tests/unit/test_raw_to_common_traceability.py`로 raw v1→v2 전환 + 버전 이력 보존 +
  대표 공고 조회까지 end-to-end 왕복 검증.
- **`schema_version`/`processing_version` 필드 추가**(`CommonActivity`, 기본값 1) — 처리 규칙 3
  "필수 저장"에 대응. `ActivityRepository.upsert_one()`이 매 upsert마다 `CURRENT_SCHEMA_VERSION`/
  `CURRENT_PROCESSING_VERSION` 상수로 덮어써 채운다. `updated_at`은 기존 `last_seen_at`이 이미
  동일 의미로 존재해 별도 필드를 추가하지 않았다(중복 개념 금지 원칙).
- **`common_activities`에 MongoDB JSON Schema validator 추가**(`src/infra/db.py`,
  `_ensure_common_activity_validator()`, `validationLevel="moderate"`) — "필수 필드가 DB
  제약과 일치한다"를 만족시키려고, 지금까지 dedup 유니크 인덱스뿐이던 DB 레벨 제약에 필수
  필드 존재 검증을 추가했다. `mongomock`은 `collMod`를 지원하지 않아 테스트에서는 예외를 잡아
  경고만 남기고 통과한다(`docs/testing.md` mongomock 기반 검증 원칙 유지).
- `ActivityRead`(API 스키마)에 두 필드를 함께 추가하고 `openapi.json`/`docs/api-reference.md`
  재생성(`test_common_activity_dto.py`/`test_openapi_spec.py`가 정합성 자동 검증).
- **보류(PM/엔지니어링 결정 필요)**: raw+common을 묶는 실제 Mongo 멀티 도큐먼트 트랜잭션은
  구현하지 않음 — `mongomock` 테스트 스위트가 트랜잭션을 안정적으로 지원하지 않아 도입 시
  "실제 Mongo 없이 pytest만으로 전체 검증 가능"이라는 이 저장소의 핵심 테스트 원칙과 충돌한다.
  자세한 판단 근거는 `docs/mongodb-schema.md` "통합 저장 스키마" 절의 "보류" 문단.

## 2026-09-17 — 롤백 갭 해소: 과거 버전으로 되돌리기

운영 기능 갭 점검에서 "과거 시점으로 되돌려 재처리하는 기능"이 없다는 지적이
있었다. 수집·저장 기반을 만들 때 이미 구축된 `raw_<source>_versions`(원문 버전 이력) 위에 롤백을 추가했다:

- `RawRepository.restore_version(native_id, version)`: 과거 버전으로 되돌린다. 데이터를 지우지
  않는 가역적 설계 — 되돌리기 전에 **현재(최신) 문서를 먼저 이력으로 보관**한 뒤(기존
  `_archive_version()` 재사용), 요청한 과거 버전의 내용을 새 버전(기존 최신 버전 + 1)으로 저장한다.
  복원의 복원도 항상 가능하다(회귀 테스트로 확인). 동시성은 기존 `_claim_version_transition()`과
  동일한 낙관적 잠금(`_id`+`content_hash` 매치) 조건으로 시도하되, 사람이 드물게 트리거하는
  액션이라 재시도 루프는 없다 — 실패 시 단순히 False(호출부가 재시도 여부 판단).
- `RawRepository.list_versions(native_id)`: `find_versions_by_native_id()`의 얇은 별칭(이미 있던
  기능을 롤백 API 의도가 드러나는 이름으로 노출).
- API: `GET /raw/{source}/{native_id}/versions`(버전 이력 조회), `POST
  /raw/{source}/{native_id}/restore/{version}`(롤백 트리거, 204/404). `src/api/services/raw_service.py`에
  대응 서비스 메서드, `src/api/schemas/raw.py`에 `RawVersionListResponse` 추가.
- **주의(문서화만, 코드는 이번 범위 아님)**: raw를 되돌려도 `common_activities`의 정제 결과는
  자동 재계산되지 않는다 — content_hash가 바뀌므로 버전/변경 관리의 `refined_from_content_hash` 비교
  로직이 다음 정제 배치 실행 시 자동으로 재추출 대상 감지.
- 테스트: `tests/unit/test_raw_repository.py`에 `restore_version()` 회귀 테스트(존재하지 않는
  버전 복원 시 False, 정상 복원 시 이전 버전 내용이 현재가 되고 원래 최신 버전이 이력으로 들어감,
  복원 후 재복원 가능), `tests/api/test_raw.py`에 두 엔드포인트 API 계약 테스트 추가.

## 2026-09-12 — `also_available_on`/`merged_into` 절이 교차 출처 중복 병합 구현 전 상태로 방치돼 있던 것 수정

2단계(데이터 정제) 교차 출처 자동 병합 구현 후 정합성 점검 중 발견: 이 문서의
`also_available_on` 절이 "이번 작업에서는 매칭 알고리즘을 구현하지 않는다"고 여전히 서술하고
있었다 — 이후 실제로 그 매칭 알고리즘(`src/core/services/dedup.py`)을 구현한
지금은 사실과 반대되는 서술이었다. `also_available_on`/`merged_into` 절로 다시 쓰고, 저장 형태
예시에 `merged_into`/`merge_confidence`/`merged_at`을 추가. `category` 필드 주석도 여전히
수집 초기의 4종 체계("contest"|"government-policy"|"job"|"activity")를 나열하고 있어 카테고리 재분류
8종 전환 이후와 안 맞던 것을 `categorization.py`의 `CATEGORY_CHOICES`를 가리키도록 수정.
`CommonActivity` 코드 예시도 2단계 필드를 나열하지 않고 `docs/data-refinement.md`를 가리키게
정리 — 두 문서에 같은 필드 목록을 중복 유지하다 한쪽만 갱신되는 사고를 막기 위함(이번에 실제로
겪은 문제). 상세 내역은 `logs/data-refinement.md` 참고(텍스트 추출~교차 출처 중복 병합 전체 이력).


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

## 2026-09-04 — 기반 데이터 계약 갭 해소: opportunity_id, content_hash 추가

정해 둔 데이터 계약(`Opportunity.opportunity_id`,
`RawOpportunity.content_hash`)과 현재 스키마를 갭 분석한 뒤(`logs/opportunity-collector.md`
참고), 안전하게 추가 가능한 두 필드를 반영했다:

- `common_activities.opportunity_id`: `f"{source}:{source_native_id}"` 파생값을
  `normalize_item()`(정규화 경로)과 `ActivityRepository.upsert_one()`(PUT /activities 경로) 양쪽
  모두에서 서버가 재계산해 채운다 — 클라이언트가 다른 값을 보내도 무시된다. `CommonActivity`
  dataclass와 `ActivityRead` pydantic 스키마(단, `ActivityBase`가 아니라 `first_collected_at`/
  `last_seen_at`과 같은 위치)에 추가. **주의**: 이 필드가 실제 DB 문서에 저장되는 건 이 값이
  배포된 이후 upsert되는 문서부터다 — 배포 시점에 이미 있던 기존 문서(예: 운영 Atlas의 기존
  1,228건)에는 다음 재수집 전까지 없다. `GET /activities`/`GET /activities/{id}`가 그런 기존
  문서에서 500을 내던 회귀를 재검토에서 발견해, 라우터 조회 경로(`_to_read_model()`)에서
  없으면 같은 규칙으로 즉석 계산하는 폴백을 추가해 수정했다(아래 "독립 재검토" 절 참고).
- `raw_<source>.content_hash`: collector가 반환한 item 전체의 sha256(`RawRepository._content_hash()`).
  지금은 계산·저장만 한다 — "내용이 같으면 새 버전을 안 만든다"는 완전한 버전 관리(raw 문서 자체의
  이력 보존)는 여전히 없다(upsert가 매번 덮어씀). 그 부분은 아키텍처 변경이 필요해 별도 작업으로
  남겨뒀다.

`openapi.json`/`docs/api-reference.md` 재생성, SDK `npm run build`/`tsc --noEmit` 재빌드,
`pytest -q`(133건, opportunity_id/content_hash 신규 테스트 4건 포함)·`mypy src/` 전부 통과 확인.

## 2026-09-04 — 수집·저장 기반 잔여 격차 해소: raw 버전 이력, source_configs 소스 운영 관리

`logs/opportunity-collector.md`가 수집·저장 기반의 핵심 격차로 남겨뒀던 두 가지를 마저 반영했다:

1. **raw 원문 버전 이력**: `RawRepository.upsert_one()`이 재수집 시 `content_hash`가 바뀐 경우에만
   교체되기 직전 상태를 신규 컬렉션 `raw_<source>_versions`로 옮겨 보존하고 `version`을 1 올린다.
   내용이 같은 재수집(흔한 경우)은 버전을 늘리지 않는다. 현재 최신 버전은 여전히 `raw_<source>`에
   있으므로(중복 저장 없음), 전체 히스토리는 두 컬렉션을 합쳐서 본다. `raw_id`
   (`f"{source}:{native_id}:v{version}"`)를 현재 문서와 이력 문서 양쪽에 추가. `delete_by_native_id()`도
   이제 이력을 함께 지운다. 상세는 위 "`raw_<source>_versions`" 절(대응 문서: `docs/mongodb-schema.md`).
2. **source_configs(소스 운영 관리)**: `SOURCE_REGISTRY`(코드, "어떻게 수집하는가")와 별개로,
   운영자가 `/source-configs` API로 "지금 수집해도 되는가"를 직접 제어할 수 있는 신규 컬렉션·API
   4파일(schema/repository/service/router) 세트를 추가했다 — 등록(PUT)/정책승인(PUT
   policy-status)/활성화(POST activate, policy_status=APPROVED 필수)/비활성화(POST deactivate).
   `crawl_runner.run_source()`/`run_all()`이 실행 직전 `is_enabled()`를 확인 — **레코드가 없는
   소스(기존 11개 운영 소스)는 안전하게 실행됨을 유지**하고, 명시적으로 `enabled=false`인 소스만
   건너뛴다(`run_all()` 반환값에 `skipped` 목록 추가).

`openapi.json`/`docs/api-reference.md` 재생성(12개 경로), SDK `OPERATION_NAMES`에 6개 엔드포인트
매핑 추가 후 `npm run build`/`tsc --noEmit` 재빌드, `pytest -q`(159건, 신규 26건)·`mypy src/`
전부 통과.

**재검토(제품 관점 + 코드 리뷰 관점)에서 발견·수정한 것**: 제품 관점에서
`/source-configs` API를 직접 실행해 수집 소스 등록·설정 완료 조건(등록·수정·비활성화, 비승인 소스 제외)
둘 다 실제로 충족함을 재확인했고 blocking 이슈는 없었다. Should-fix 1건 발견 → 즉시 수정:
`RawRepository.upsert_one()`의 "먼저 읽고 나중에 쓰는" 두 단계가 원자적이지 않아, 같은
`(source, native_id)`를 두 프로세스가 동시에 재수집하면 버전 이력에 중복 항목이 생길 수 있는
경쟁 상태를 발견 — `_claim_version_transition()`(직전에 읽은 `_id`+`content_hash`가 그 사이
안 바뀌었을 때만 갱신 성공하는 낙관적 동시성 제어)과 `_insert_first_version()`(유니크 인덱스
위반 시 재시도)으로 `upsert_one()`을 재작성해 해소. 경쟁 상태를 실제로 재현하는 회귀 테스트
(`test_claim_version_transition_fails_and_upsert_one_retries_on_stale_read`) 추가, `pytest -q`
160건 재검증 통과.

**Minor 3건은 낮은 우선순위로 확인만**: (1) `SourceConfigRepository`가 생성될 때마다 인덱스
생성을 호출하는 것은 이 저장소의 다른 모든 repository(`RawRepository`/`ActivityRepository`/
`CrawlJobRepository`)와 동일한 기존 관례라 그대로 둠. (2) `/source-configs`는 `/crawl-jobs`와
동일하게 이번에도 인증이 없다 — 아래 "수집·저장 기반 잔여 격차 해소" 절에 명시적으로 남김(수집 소스 등록·설정 완료
조건에는 포함 안 됐지만 운영상 인지해야 할 실제 노출 표면). (3) 이번 배포 직후 첫 재수집에서는
기존 문서 전체(현재 약 1,228건)가 `content_hash` 이전 상태(null)와 비교돼 한꺼번에 버전 2로
전환·이력화된다 — 설계상 정상 동작이지만 다음 크론 실행을 모니터링할 사람은 알아둘 필요가
있어 기록해둔다.

