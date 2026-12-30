# 디렉토리 구조 표준

> 버전: 1.85 · 최종 갱신: 2026-12-30
> 역할/범위: 이 저장소의 최종 목표 디렉토리 트리와 폴더별 역할을 정의한다. 레이어 "안에서" 무엇을
> 어떻게 짜는지는 [`layer-responsibilities.md`](./layer-responsibilities.md)를 본다. 이 구조로 옮긴
> 이력(무엇을 어디서 옮겼는지)은 [`../logs/migration.md`](../logs/migration.md)에 있다.

## 전체 트리

```text
<저장소 루트>/
├── .claude/                       # 에이전트 로컬 도구 설정 — 이 문서 세트의 규칙 적용 범위 밖(docs/ci-cd.md "검사 범위")
├── .github/workflows/            # GitHub Actions 4종(ci/deploy-gcp/sdk-publish/server-verify) — docs/ci-cd.md
├── docs/                          # 이 표준 문서 세트 (docs/README.md가 목차) — 항상 현재 상태만 서술
├── logs/                          # docs/*.md 각 문서와 1:1 대응하는 변경 이력(날짜순)
├── src/
│   ├── collectors/                # 데이터 수집 계층 — 사이트별 크롤러/OpenAPI 클라이언트
│   │   ├── base.py                #   BaseCollector(ABC) — 모든 collector가 상속
│   │   ├── http.py                #   공통 브라우저 헤더 + 요청 정책(타임아웃/재시도/간격)의 단일 출처
│   │   ├── outcome.py             #   회차 결과 모델 + 항목별 상세 추적(DetailTracker) — 원자 저장의 단일 지점
│   │   ├── linkareer_detail.py    #   링커리어 상세 페이지 구조를 아는 단일 지점(공모전·대외활동 공용)
│   │   ├── constants.py           #   고정 상수(KST, OpenAPI 페이지 크기·페이지 상한)
│   │   ├── period.py              #   기간 판정 공통 유틸(judge_period 등)
│   │   ├── registry.py            #   SOURCE_REGISTRY — 소스 하나를 등록하는 유일한 지점(native_id 필드·정규화 함수·raw DTO)
│   │   ├── factory.py             #   build_collectors() — 소스명→collector 인스턴스 조립(레지스트리와 정합성 검사)
│   │   ├── cli.py                 #   run_source_cli() — 각 패키지 __main__.py가 공유하는 단독 실행 본문
│   │   ├── government_policy/
│   │   │   ├── bokjiro/
│   │   │   │   ├── bokjiro.py     #   BokjiroCollector(BaseCollector)
│   │   │   │   ├── __main__.py    #   python -m src.collectors.government_policy.bokjiro
│   │   │   │   └── res/           #   COLLECTOR_SAVE_LOCAL_JSON=1일 때만 남는 날짜별 원본 JSON(커밋 안 함)
│   │   │   └── youthcenter/
│   │   │       ├── youthcenter.py
│   │   │       ├── __main__.py
│   │   │       └── res/
│   │   ├── contest/               #   각 사이트 폴더는 {<source>.py, __main__.py, res/} 구성
│   │   │   ├── linkareer/
│   │   │   ├── allcon/
│   │   │   ├── campuspick/
│   │   │   └── data_go_kr/
│   │   ├── activity/              #   대외활동(공모전 제외) — collector-integration.md §4
│   │   │   ├── linkareer/         #   linkareer_activity.py — 대외활동+교육+동아리 3목록 통합
│   │   │   ├── campuspick/        #   campuspick_activity.py
│   │   │   └── allforyoung/       #   allforyoung.py
│   │   ├── job/                   #   채용(common_activities에도 통합) — 소스당 패키지로 분해돼 있다
│   │   │   ├── saramin/           #   client.py / parser.py / collector.py / __main__.py
│   │   │   ├── jobkorea/          #   client.py / parser.py / classification.py / collector.py / __main__.py
│   │   │   └── res/               #   소스별 하위 폴더(saramin/, jobkorea/)로 분리 저장(커밋 안 함)
│   │   └── housing/               #   주택청약(분양·임대) — collector-integration.md §4·§5-1
│   │       ├── applyhome/         #   applyhome.py — 청약홈 목록만(상세 주소는 공고번호로 만든다)
│   │       └── lh_apply/          #   client.py / parser.py / collector.py / __main__.py — LH, 목록+상세
│   ├── api/                       # FastAPI 서버 계층
│   │   ├── main.py                #   운영 앱 엔트리포인트(uvicorn이 가리키는 대상)
│   │   ├── workbench.py          #   평가 작업대 앱 — **별도 앱 객체·포트·컨테이너**. 자기 스펙 경로를 끈다(docs/evaluation-workbench-plan.md 4.1절)
│   │   ├── deps.py                #   의존성 주입 조립(Depends 체인)
│   │   ├── auth/                  #   토큰 추출과 호출자·역할 판정(정책은 src/core/services/account/)
│   │   │   ├── transport.py       #     토큰이 요청의 어디에 실려 오는가 — 이것을 아는 유일한 자리
│   │   │   └── dependencies.py    #     인증 요구(항상)와 역할 요구(기능 스위치 뒤)
│   │   ├── errors/                #   예외 → HTTP 에러 응답 변환(예외 정의는 src/shared/errors/)
│   │   │   ├── problem_details.py #     RFC 9457 Problem Details 응답 조립
│   │   │   └── handlers.py        #     main.py에 등록하는 예외 핸들러
│   │   ├── middleware/            #   모든 요청이 지나가는 미들웨어(main.py가 등록)
│   │   │   └── correlation.py     #     요청 상관관계 ID 생성 + 읽기 헬퍼
│   │   ├── routers/                #   HTTP 계약(경로/상태코드) + 얇은 핸들러만
│   │   │   ├── auth.py             #   /auth — 제공자 로그인·토큰 갱신·로그아웃
│   │   │   ├── accounts.py         #   /accounts/me — 지금 로그인한 계정과 그 프로필
│   │   │   ├── ai.py               #   AI 추천·비교·지원 계획
│   │   │   ├── activities.py       #   /activities — 목록·검색·상세·품질 검토 큐·publish_status 변경
│   │   │   ├── raw.py              #   /raw/{source} — raw_<source> 조회 + 수동 삭제(생성/수정 없음)
│   │   │   ├── crawl_jobs.py       #   /crawl-jobs — 수동 크롤링 트리거(단일 소스/전체, 백그라운드 실행)
│   │   │   ├── source_configs.py   #   /source-configs — 소스 등록·정책 승인·활성화 관리
│   │   │   ├── dashboard.py        #   /dashboard/sources — 소스별 운영 상태 집계(docs/operations-api.md)
│   │   │   ├── metrics.py          #   /metrics/summary — 서비스 지표 스냅샷 집계(docs/operations-api.md)
│   │   │   ├── workbench.py        #   /workbench — 팀이 함께 데이터를 보고 질문·정답집을 만드는 화면. **인증 없음(의도)**, 운영 앱이 아니라 작업대 앱에 실린다
│   │   │   └── meta.py             #   /health — 서버 생존 확인(DB·외부 API를 건드리지 않는다)
│   │   ├── streams/                #   SSE 이벤트 전송·heartbeat·연결 종료 시 작업 취소
│   │   │   └── ai_search.py         #   AI 검색 단계와 검증된 결과 전송
│   │   ├── presenters/             #   서비스 결과 문서 → 응답 스키마 모델 변환(순수 함수)
│   │   │   └── <domain>_presenter.py  #   activity/raw/crawl_job/source_config/dashboard/metrics/meta/ai_search
│   │   ├── responses/              #   라우터 responses=용 에러 응답 문서화 상수
│   │   │   ├── common.py           #   ResponsesDoc 타입 + problem_response() 빌더
│   │   │   └── <라우터명>.py        #   activities/raw/crawl_jobs/source_configs
│   │   ├── params/                 #   쿼리 파라미터 Annotated[..., Query(...)] 별칭
│   │   │   └── activities.py
│   │   ├── services/                #   비즈니스 로직 — 라우터 1개당 1개
│   │   │   ├── account_service.py    #   계정 조회 — "없음"을 404로 가르는 자리
│   │   │   ├── ai_search_service.py  #   AI 요청 조정·로컬 사용량 제한
│   │   │   ├── activity_service.py
│   │   │   ├── raw_service.py
│   │   │   ├── crawl_job_service.py    #   작업 생성(즉시) + execute_job()(BackgroundTasks가 호출)
│   │   │   ├── source_config_service.py
│   │   │   ├── dashboard_service.py
│   │   │   ├── metrics_service.py
│   │   └── schemas/                #   pydantic 요청/응답 모델
│   │       ├── auth.py              #   로그인·갱신 요청/토큰 응답 + 경로에 쓰는 제공자 이름
│   │       ├── account.py           #   계정·프로필 조회/저장 모델(받지 않는 값은 자리가 없다)
│   │       ├── ai_search.py         #   AI 검색 요청/응답 계약
│   │       ├── activity.py
│   │       ├── raw.py
│   │       ├── crawl_job.py
│   │       ├── source_config.py
│   │       ├── dashboard.py
│   │       ├── metrics.py
│   │       ├── meta.py             #   HealthResponse
│   │       └── errors.py           #   ProblemDetail — 모든 에러 응답의 공통 바디 스키마
│   ├── core/                       # 도메인 계층 — 인프라(MongoDB 등) import 없이 순수 도메인 타입/로직/추상 인터페이스만(scripts/check_layer_imports.py가 강제)
│   │   ├── types/
│   │   │   ├── ai_search.py        #   공급자 독립 검색·근거·계획 타입
│   │   │   ├── evaluation.py       #   평가 지표 선언의 값 타입(MetricSpec·Direction) — docs/evaluation-design.md
│   │   │   ├── golden.py           #   정답집을 만드는 쪽의 값 타입 — 질문·후보와 그 상태 값
│   │   │   ├── account/            #   계정·세션·프로필 — enums.py(어휘) + models.py(필드 구조)
│   │   │   ├── opportunity/        # 개편 후 canonical Opportunity — enums.py(어휘) + models.py(필드 구조)
│   │   │   └── persistence/        #   MongoDB 문서 구조를 그대로 타입으로 명시하는 dataclass들
│   │   │       ├── common_activity.py  #   CommonActivity — common_activities 컬렉션 필드 정의(유일 진실)
│   │   │       ├── schema_versions.py  #   CURRENT_SCHEMA_VERSION/CURRENT_PROCESSING_VERSION — 쓰기·읽기 경로가 공유하는 버전 계약
│   │   │       ├── keyword_search.py   #   키워드 검색 대상 필드·가중치(유일 진실) — 텍스트 인덱스 정의와 폴백 쿼리가 함께 읽는다
│   │   │       ├── search_sync_event.py # 변경 outbox 문서 계약
│   │   │       ├── source_config.py    #   SourceConfig — source_configs 컬렉션 필드 정의
│   │   │       └── raw/                #   소스별 typed dataclass(raw 컬렉션 필드 정의) — 소스당 1파일
│   │   ├── services/                #   도메인 로직
│   │   │   ├── search_enrichment.py #   명시적 원문 필드의 검색 뷰 보완
│   │   │   ├── search_duplicates.py #   추천 후보 교차 출처 중복 그룹
│   │   │   ├── search_relevance.py   #   관련성 정책·원문 구절 선택 검증
│   │   │   ├── chunking.py         #   근거를 어떻게 자를지 — 전략들과 등록표
│   │   │   ├── search_relevance_decision.py  # 분류 모델로 관련성을 판정하는 전략 셋
│   │   │   ├── search_rerank_decision.py     # 분류 모델의 확률로 후보를 줄 세운다
│   │   │   ├── search_interpretation_decision.py  # 분류 모델로 질문을 해석하는 전략 둘
│   │   │   ├── search_trace.py       # 요청 범위 실행 기록·저장 실패 격리
│   │   │   ├── activity_period.py    #   기간 상태를 읽는 날 기준으로 판정
│   │   │   ├── search_policy.py      #   검색 조건·자격·RRF·인용 검증
│   │   │   ├── search_sync.py        #   변경 큐의 증분 색인·실패 격리
│   │   │   ├── search_indexing.py    #   표본 청킹·임베딩 재사용·색인 교체
│   │   │   ├── evaluation/         #   파이프라인 정량 평가 — 지표 계산·등록표·회차 판정(순수 로직, docs/evaluation-design.md)
│   │   │   │   ├── questions.py   #     질문의 수명 규칙 — 작성자는 자기 질문을 올릴 수 없다
│   │   │   │   ├── candidate_terms.py #  질문에서 훑을 낱말을 뽑고 후보에 순위를 준다(순수)
│   │   │   │   └── stage_capture.py #     단계 관측을 요청별로 모으고 증거 형식으로 옮긴다 — 선언된 순서를 거스르면 거절한다
│   │   │   ├── account/            #   계정 정책 — 세션 수명·역할 판정·프로필 검증 규칙
│   │   │   │   ├── login.py        #     로그인·갱신·로그아웃과 첫 운영자 지정
│   │   │   │   └── profile.py      #     받지 않는 값의 거절·완성도·판정 스냅샷
│   │   │   ├── collection/          #   수집 오케스트레이션
│   │   │   │   ├── crawl_runner.py  #     collector 실행+적재(cron과 /crawl-jobs API가 공유) — collector 조립은 src/collectors/factory.py
│   │   │   │   ├── schema_mapping.py #    collector 결과 → common_activities 공통 스키마 매핑
│   │   │   │   ├── canonical_mapping.py #  collector 결과 → canonical Opportunity 변환(규칙만, AI 호출 없음)
│   │   │   │   └── canonical_coverage.py # 출처별로 어떤 canonical 필드를 채우는가의 표와 못 채우는 사유
│   │   │   ├── repair/             #   자동 수정 고리의 울타리와 멈춤 조건 — docs/auto-repair-loop-plan.md
│   │   │   │   ├── classify.py     #    고칠 수 있는 고장인지 — code·상태로 가린다(4xx는 대상 아님)
│   │   │   │   ├── fences.py       #    고리가 바꿀 수 없는 자리·시험 증거 보호·관련성 근거 판정
│   │   │   │   ├── budget.py       #    재진입 상한과 자격증명 울타리(종량 키가 있으면 기동 거부)
│   │   │   │   ├── diagnose.py     #    무엇을 읽고 고칠 것인가 — 읽지 않은 파일은 고치지 못한다
│   │   │   │   ├── testgen.py      #    고리가 쓴 시험을 인정하는 조건 — 네 번 돌린 결과만 본다
│   │   │   │   ├── release.py      #    병합·배포 후 검증·되돌리기 판정(되돌린 것도 검증해야 끝난다)
│   │   │   │   ├── delivery.py     #    병합한 커밋의 배포·검증 결과를 GitHub Actions 실행 기록으로 판정
│   │   │   │   └── ledger.py       #    한 회차의 아홉 항목 — 모자라면 성공으로 받아들이지 않는다
│   │   │   └── refinement/          #   AI 데이터 정제 파이프라인 — docs/data-refinement.md
│   │   │       ├── text_extraction.py
│   │   │       ├── structured_extractor.py  # 프롬프트 인젝션 방어를 소유하는 도메인 서비스
│   │   │       ├── staged_extractor.py     # 여러 공급자를 순서대로 엮는 구성(싼 쪽 먼저, 모자라면 비싼 쪽)
│   │   │       ├── structured_extraction.py
│   │   │       ├── value_normalization.py  # 추출값(지역·금액)의 표준화 — 수집 단계 매핑과 다른 일이다
│   │   │       ├── categorization.py
│   │   │       ├── eligibility.py
│   │   │       ├── dedup.py
│   │   │       ├── quality_gate.py
│   │   │       ├── versioning.py
│   │   │       ├── opportunity_builder.py  # 정제 결과 → 개편 후 Opportunity 변환(저장 기술을 모른다)
│   │   │       └── refinement_runner.py
│   │   └── ports/                   #   저장·AI 등 교체 가능한 의존의 추상 인터페이스(typing.Protocol) — 상위 계층이
│   │       │                        #   구체 클래스 대신 이 Protocol만 참조한다(docs/architecture.md)
│   │       ├── activity_cache.py                # ActivityCachePort
│   │       ├── activity_repository.py           # ActivityRepositoryPort
│   │       ├── activity_refinement_repository.py # ActivityRefinementRepositoryPort — 정제 배치가 쓰는 공통 활동 저장소 계약
│   │       ├── raw_repository.py                # RawRepositoryPort
│   │       ├── raw_document_reader.py           # RawDocumentReaderPort — 정제 배치가 소스별 raw 문서를 읽는 계약
│   │       ├── crawl_job_repository.py          # CrawlJobRepositoryPort
│   │       ├── collection_failure_repository.py # CollectionFailureRepositoryPort
│   │       ├── search_query_log.py          # SearchQueryLogPort — 실사용 질문을 남긴다
│   │       ├── search_trace.py              # 내부 실행 이벤트 저장 Port
│   │       ├── search_stages.py             # SearchStageRecorderPort — 검색 단계별로 들어온·나간 후보를 적는다(평가 회차만 끼운다)
│   │       ├── chunking.py                  # ChunkerPort — 근거를 어떻게 자를지(색인 배치만 쓴다)
│   │       ├── decision.py                  # DecisionPort — 선택지와 확률만 답하는 모델(질문을 묶어 묻는다)
│   │       ├── source_config_repository.py      # SourceConfigRepositoryPort
│   │       ├── dashboard_repository.py          # DashboardRepositoryPort
│   │       ├── metrics_repository.py            # MetricsRepositoryPort
│   │       ├── crawl_runner.py                  # CrawlRunnerPort — collector 실행(MongoDB 핸들을 서비스에서 숨긴다)
│   │       ├── crawl_storage.py                 # CrawlStoragePort — 수집 배치의 저장(소스별 raw + 공통 활동 + 소스 활성 여부)
│   │       ├── refinement_ai.py                 # 정제 AI의 작업 Port와 능력 Port(공급자를 모른다)
│   │       ├── identity_provider.py             # IdentityProviderPort — 제공자 증명을 외부 식별자로 바꾸는 계약
│   │       ├── token_codec.py                   # TokenCodecPort — 토큰 서명·검증(수명은 도메인이 정한다)
│   │       ├── session_store.py                 # SessionStorePort — 세션 생성·유효 확인·폐기(즉시 무효화의 지점)
│   │       ├── account_repository.py            # AccountRepositoryPort — 계정·프로필·스냅샷 저장 계약
│   │       └── opportunity_repository.py        # OpportunityRepositoryPort — 정제 결과를 관계형 저장소에 쓰는 계약
│   ├── infra/                       # core/ports/의 Protocol을 만족하는 구체 구현 — 저장소 두 곳(문서/관계형)
│   │   ├── postgres/                # 관계형 저장소 어댑터 — 구조화된 Opportunity만 담는다(원본은 문서 저장소에 남는다)
│   │   │   ├── opportunity_tables.py #   테이블 정의(ORM) — 마이그레이션이 이 모델에서 만들어진다
│   │   │   ├── opportunity_mapper.py #   도메인 ↔ 행 변환만 — 무엇을 어떤 순서로 쓰는지는 모른다
│   │   │   ├── opportunity_repository.py # Port 구현 — 찾기·갱신·자식 행 교체의 순서를 갖는다
│   │   │   └── engine.py            #   접속 — DATABASE_URL이 없으면 이 경로가 꺼진 것으로 본다
│   │   ├── auth/                    # 인증 어댑터 — 서명 방식과 제공자 규격을 아는 유일한 자리
│   │   │   ├── jwt_codec.py         #   토큰 서명·검증(알고리즘을 목록으로 고정한다)
│   │   │   ├── oidc_identity.py     #   제공자 ID 토큰 검증 — 제공자별로 나누지 않은 하나의 검증기
│   │   │   ├── provider_configs.py  #   제공자 고유 상수(발급자)와 설정값 → 검증기 설정 조립
│   │   │   └── session_store_mongo.py # 세션 저장(TTL 인덱스로 만료를 저장소가 지운다)
│   │   ├── repositories/
│   │   │   ├── golden_authoring_repository.py # 질문·후보 쓰기(유일 인덱스로 중복을 막는다)
│   │   │   ├── golden_set_repository.py  # 평가가 읽는 정답집 — 판정을 접어 표로 바꾼다
│   │   │   ├── raw_sweep_repository.py   # 원본 원장 훑기(읽기 전용) — 후보 제안이 쓴다
│   │   │   ├── activity_repository.py     # ActivityRepository — common_activities 접근의 유일한 진입점(아래 네 모듈을 조합)
│   │   │   ├── activity_query_builder.py  #   필터·키워드 쿼리 dict 조립(DB 접근 없는 순수 함수)
│   │   │   ├── activity_search_repository.py # 목록/키워드/커서 조회 실행($text 실패 시 정규식 폴백)
│   │   │   ├── activity_dto_mapper.py     #   문서 → CommonActivity 변환(중첩 dataclass 복원)
│   │   │   ├── activity_refinement_writer.py # 정제 결과 쓰기(apply_* 계열)
│   │   │   ├── activity_merge_repository.py  # 병합/원복 그래프(연쇄 병합·사이클 방어)
│   │   │   ├── search_event_repository.py # MongoDB 변경 outbox
│   │   │   ├── search_index_repository.py # pgvector 세대·청크 저장소
│   │   │   ├── raw_repository.py          # RawRepository — raw_<source> 컬렉션 접근
│   │   │   ├── crawl_job_repository.py    # CrawlJobRepository — crawl_jobs 컬렉션(수동 트리거 작업 이력) 접근
│   │   │   ├── collection_failure_repository.py # collection_failures — 저장되지 못한 항목의 기록(TTL 30일)
│   │   │   ├── search_trace_repository.py     # 요청별 실행 이벤트·TTL·읽기 조회
│   │   │   ├── search_query_log_repository.py # search_queries — 실사용 검색 질문(본문·결과만, TTL 30일)
│   │   │   ├── source_quota_repository.py # source_quota_markers — 호출 한도를 다 쓴 날의 표시
│   │   │   ├── source_config_repository.py # SourceConfigRepository — source_configs 컬렉션 접근
│   │   │   ├── dashboard_repository.py    # DashboardRepository — 운영 대시보드 집계
│   │   │   └── metrics_repository.py      # MetricsRepository — /metrics/summary 집계
│   │   ├── ai_anthropic.py          # Anthropic 어댑터 — src/ 안에서 anthropic SDK를 쓰는 유일한 곳
│   │   ├── ai_google.py             # Gemini 해석·생성·임베딩
│   │   ├── ai_endpoints.py          # AI 공급자 공통 전송 — 주소 조립·요청 송신·실패 변환
│   │   ├── ai_ranking.py            # Google Ranking API 재정렬
│   │   ├── ai_retrieval.py          #   기존 공고 저장소의 후보·근거 어댑터
│   │   ├── ai_decision.py           # 결정 모델 어댑터 — 선택지 밖의 답을 거절한다
│   │   ├── activity_cache.py        # Redis 조회와 활성 버전 관리
│   │   ├── db.py                    # MongoClient 싱글턴 + 인덱스 생성(API 서버와 배치 스크립트가 함께 쓴다)
│   │   ├── crawl_runner.py          # MongoCrawlRunner — CrawlRunnerPort의 MongoDB 구현
│   │   ├── crawl_storage.py         # MongoCrawlStorage — CrawlStoragePort의 MongoDB 구현(소스별 RawRepository 생성)
│   │   ├── retry.py                 # StorageRetry — 배치 저장의 연결 오류 재시도(횟수 제한)
│   │   └── raw_document_reader.py   # MongoRawDocumentReader — RawDocumentReaderPort의 MongoDB 구현
│   └── shared/                       # 모든 계층이 import해도 되는 최하위 계층(cross-cutting 코드)
│       ├── secret_scrub.py         #   글에서 비밀값을 지우는 단일 지점 + 표준 출력·오류 래퍼
│       ├── pii_mask.py             #   바깥 서비스로 나가는 본문에서 자격증명·개인 식별 정보를 가린다
│       ├── identifiers.py          #   요청 식별자의 공용 값(서비스가 미들웨어를 역참조하지 않게)
│       ├── config/                 #   Settings(pydantic-settings) — 환경변수 단일 진입점, docs/secrets-and-config.md
│       │   ├── containers.py       #     배포되는 컨테이너 목록(이름·포트·상한·공개 경로)의 단일 출처 — 배포·배포검증·상시검증·앞단이 이것을 순회한다
│       │   ├── __init__.py         #     공개 진입점: from src.shared.config import get_settings
│       │   ├── settings.py         #     Settings 필드 정의 + get_settings()
│       │   ├── variants.py         #     pipelines/variants.toml을 읽는 유일한 해석 지점 — 기동 시 한 번 읽고 캐시한다
│       │   ├── refinement_golden_set.py #  pipelines/golden/refinement.toml을 읽는다(검색 답변 정답집은 DB에 있다)
│       │   ├── evaluation_metrics.py #   pipelines/evaluation_metrics.toml을 읽는 유일한 해석 지점
│       │   ├── product_events.py   #     pipelines/product_events.toml을 읽는 유일한 해석 지점
│       ├── errors/                 #   전 계층이 공유하는 예외 계층(fastapi를 import하지 않음) — docs/exceptions.md
│       │   ├── base.py             #     AppError + 상태코드별 구체 서브클래스
│       │   └── <도메인>.py          #     activity/raw/crawl_job/source_config/crawl/refinement
│       ├── observability/          #   로그·추적 식별자의 공용 바닥 — API 서버와 **배치 컨테이너가 함께 쓴다**
│       │   ├── logging_setup.py    #     프로세스 기동 시 1회 호출하는 로깅 전역 구성(모양과 레벨을 고르는 유일한 자리)
│       │   ├── json_logs.py        #     기계가 거를 수 있는 한 줄 JSON 포맷터
│       │   └── trace_context.py    #     이 프로세스의 추적 식별자(로그 한 줄마다 찍힌다)
│       └── generated/             #   코드젠 산출물(손으로 안 고침)
│           ├── raw_source_enum.py  #     RawSource Enum — scripts/gen_source_enum.py
│           └── raw_item_schemas.py #     raw 응답 스키마 — scripts/gen_raw_item_schemas.py
├── docker-compose.rag.yml          # 격리된 로컬 RAG DB
├── docker-compose.rag-gcp.yml  # 별도 GCP RAG 파일럿(MongoDB·pgvector·API·색인 배치)
├── deploy/rag-gcp/                # 검색 기계가 비밀값 저장소에서 받을 키의 선언(값은 없다)
├── deploy/rag-https/              # 검색 서버 앞단 — nginx IP HTTPS·인증·인증서 갱신
├── deploy/rag-maintenance/        # RAG 이미지 보관 보조 systemd 서비스·타이머
├── deploy/api-https/              # 일반 API 앞단 — 이름 기반 HTTPS·갱신. 질의 문자열을 로그에 남기지 않는다
├── deploy/airflow/                # 오케스트레이터 이미지 — 공식 이미지 + 고정한 제공자 판본
├── deploy/repair/                 # 자동 수정 고리의 이미지와, 배포가 그 이미지·작업 복사본을 준비하는 `prepare.sh`
├── deploy/vm-startup/             # 기계를 만들 때 도는 설치 스크립트(두 배포가 같은 파일을 쓴다)
├── scripts/
│   ├── run_search_sync.py           # 변경 큐 소비 워커
│   ├── index_ai_search.py           # 표본 벡터 색인 배치
│   ├── build_vector_index.py       # 기존 세대의 HNSW 조회 인덱스 생성
│   ├── seed_ai_demo.py              # 로컬 전용 합성 공고
│   ├── verify_ai_local.py           # 실제 API 3턴 로컬 검증
│   ├── prepare_home_scores.py     # 색인 기계에서 기본 관심 분야별 홈 후보 유사도 계산
│   ├── refresh_activity_cache.py   # 색인 검증 후 공개 캐시 갱신
│   ├── run_collectors.py           # 전체 collector 실행 + Mongo 적재 (cron 진입점, 얇은 CLI 래퍼 — 실제 로직은 src/core/services/collection/crawl_runner.py)
│   ├── run_refinement.py           # 2단계 정제 배치 실행(사람이 수동 실행 — docs/data-refinement.md)
│   ├── reindex_search.py           # 검색 인덱스 재생성(docs/mongodb-schema.md "재색인 명령")
│   ├── inspect_search_trace.py     # 검색 요청의 단계 기록을 읽기 전용 JSON으로 본다(바깥으로 보내지 않는다)
│   ├── preview_search_facts.py     # 공개 표본의 정제 제안을 검증해 파일로만 쓴다(DB에 쓰지 않는다)
│   ├── console.py                  # 콘솔 출력 인코딩 고정 — 한국어를 출력하는 진입점이 전부 이것을 부른다
│   ├── audit_trail.py              # 배치 회차의 경계(시작·끝)를 감사 원장에 남기는 컨텍스트 — 컨테이너 안에서 도는 쪽
│   ├── daily_digest.py             # 지난 하루의 회차·실패를 감사 원장에서 세어 한 장으로 보낸다(보내지 못하면 종료 코드 1)
│   ├── record_pipeline_run.py      # 수집 실행 결과를 작업 이력에 남긴다 — 소스마다 한 건
│   ├── notify_failure.py           # 실패 하나를 사람에게 보내는 진입점 — 셸과 워크플로가 부른다
│   ├── variant_cli.py              # 배치 진입점이 선언에서 쓸 조합을 읽는 한 곳(거절을 종료 코드로 바꾼다)
│   ├── print_search_choice.py      # 그 기계가 지금 쓰는 검색 조합·세대를 한 줄 JSON으로 내보낸다(전수 색인 회차가 읽는다)
│   ├── list_search_variants.py     # 선언에 적힌 검색 조합을 사람이 읽게 보여 준다
│   ├── orchestrator_env_names.py   # 오케스트레이터가 읽는 환경값 이름만 뽑는다(dags/_config.py에서)
│   ├── verify_local.py             # 자동 검증이 돌리는 것을 로컬에서 같게 돌린다
│   ├── watch_rag_machine.py        # 검색 기계가 죽어가는 중인지 기계 안에서 보고 알린다(systemd 타이머가 부른다)
│   ├── watch_orchestrator_machine.py # Airflow·n8n이 살아 있는데 멈췄으면 다시 띄우고 알린다(systemd 타이머가 부른다)
│   ├── mutation_sweep.py           # 조합의 보호장치가 실제로 막는지 결함을 심어 확인한다(관문이 아니다)
│   ├── preview_contest_frames.py   # 공모전 단계별 장소·행동 구조화 실험(운영 데이터에 쓰지 않는다)
│   ├── preview_contest_participation.py # 참가 장소·방식의 명시 근거만 읽는 오프라인 실험
│   ├── infisical.py                # 비밀값 저장소에서 값을 받아오는 로직(로그인·조회 + 마스킹·환경파일 형식)
│   ├── export_infisical_env.py     # 배포가 쓸 비밀값을 실행 환경으로 내보내는 진입점 — 자격증명 없으면 건너뛴다
│   ├── checks/                     # 정적 규격 검사 규칙 구현 — 어떤 검사가 있고 무엇을 막는지의 목록은 docs/ci-cd.md가 소유한다(여기 다시 적으면 검사기를 더할 때마다 한쪽이 낡는다)
│   ├── selfheal/                   # 장애를 모델 없이 좁히는 도구 — 역추적 읽기·영향 범위·시험 선발
│   ├── check_router_schema_separation.py  # 라우터 레이어 규칙 검사 진입점 — CI가 실행
│   ├── check_external_refs.py      # 저장소 밖 자료 참조 검사 진입점(docs/ci-cd.md 참고)
│   ├── check_declared_deps.py      # 선언되지 않은 묶음 검사 진입점(docs/ci-cd.md 참고)
│   ├── check_limitations_pointer.py # 막힘 문서 길 검사 진입점(docs/ci-cd.md 참고)
│   ├── check_doc_freshness.py      # 문서 신선도 검사 진입점(docs/ci-cd.md 참고)
│   ├── check_layer_imports.py      # 레이어 간 import 방향 검사 진입점(docs/ci-cd.md 참고)
│   ├── check_repo_paths.py         # 저장소 안 경로 인용의 실재 여부 검사 진입점(docs/ci-cd.md 참고)
│   ├── check_env_access.py         # 환경변수를 Settings 밖에서 직접 읽는지 검사 진입점(docs/ci-cd.md 참고)
│   ├── env_file.py                 # 스크립트가 .env를 올리는 시점을 정한다(진입점 안에서만)
│   ├── limit_watch.py              # 메모리·시간 상한에 걸리기 직전의 실행 위치를 남긴다
│   ├── check_console_encoding.py   # 한국어를 출력하는 스크립트가 출력 인코딩을 고정했는지 검사 진입점
│   ├── check_server_address.py     # 배포 서버 주소를 든 자리가 전부 같은 값인지 검사 진입점
│   ├── check_infisical_parity.py   # 저장소가 요구하는 비밀값 키가 Infisical에 다 있는지 검사 진입점
│   ├── check_env_readiness.py      # 지금 환경에서 어느 기능이 켜졌고 무엇이 왜 꺼졌는지 보여주는 진입점
│   ├── check_workflow_secrets.py   # 워크플로가 저장소 비밀값을 직접 꺼내 쓰는지 검사 진입점
│   ├── check_doc_format.py         # 문서 헤더·이력 로그 서식 검사 진입점
│   ├── report_marketing_ready.py   # 마케팅 발행에 필요한 키가 들어왔는지 보고(관문 아님)
│   ├── triage_incident.py          # 역추적 → 손댈 파일·검색어·돌릴 시험(모델 없이)
│   ├── propose_incident_fix.py     # 수정안을 만들고 경계를 판정해 파일로 남긴다(적용하지 않는다)
│   ├── wire_n8n.sh                 # n8n이 발행을 돌릴 수 있게 기계 두 대를 엮는다(손으로만)
│   ├── refresh_machine_env.sh     # 기계의 환경파일만 다시 쓴다(코드·컨테이너는 그대로)
│   ├── check_error_codes.py       # 예외가 기계가 읽을 code를 들고 있는지 검사
│   ├── check_retry_policy.py       # 작업 재시도·간격·작업 상한이 정책 표와 같은지 검사
│   ├── check_token_transport.py    # 토큰 추출이 한 지점인지 검사 진입점
│   ├── check_profile_minimization.py # 프로필 최소수집 검사 진입점
│   ├── check_product_events.py     # 제품 분석 이벤트가 선언과 같은지 검사 진입점
│   ├── check_duplicate_schedule.py # 같은 일을 깨우는 자리가 둘 다 켜져 있지 않은지 검사 진입점
│   ├── check_collection_parity.py  # 셸 수집 경로와 DAG 배선이 같은 명령을 띄우는지 검사 진입점
│   ├── check_index_parity.py       # 배포가 세운 묶음과 색인 배선이 같은 신원으로 닿는지 검사 진입점(값·신원·울타리)
│   ├── check_registration.py       # 새로 더한 구조물이 등록될 자리에 전부 등록됐는지 검사 진입점
│   ├── backfill_categories.py # 탐색 대분류와 중분류 보충(기본 미리보기)
│   ├── backfill_collected_content.py # 누락 상세와 원문 표시 내용 보충(기본 미리보기)
│   ├── backfill_jobkorea_application_urls.py # 잡코리아 홈페이지 지원 주소 보충
│   ├── audit_posters.py            # 검증된 포스터의 재판독과 교정
│   ├── retry_posters.py            # 수집 후 실패한 포스터 본문·요약 보충
│   ├── backfill_saramin_ocr.py           # 사람인 포스터 검토와 본문 보충
│   ├── backfill_saramin_application_urls.py # 사람인 홈페이지 지원 주소 보충
│   ├── backfill_structured_fields.py # 빈 기관·지역·혜택·자격조건을 저장된 원본으로 채운다
│   ├── backfill_bokjiro_summary.py # 복지로 공통 문서의 빈 summary를 원본 요약으로 한 번 채운다
│   ├── backfill_saramin_origin_links.py  # 이미 저장된 사람인 공고에 기업 자체 주소를 뒤늦게 채운다
│   ├── backfill_youthcenter_detail_urls.py # 청년센터 원문 주소를 정책번호로 채우고 옛 값(신청 사이트)을 application_url로 옮긴다
│   ├── backfill_detail_text_summaries.py # 상세 본문을 뒤늦게 받아 요약 자리에 넣는다(링커리어 둘·올콘)
│   ├── merge_same_source_reposts.py # 같은 소스가 다시 올린 같은 모집을 `merged_into`로 묶는다(AI 없음)
│   ├── dump_fixture.py             # 응답 원문을 그대로 저장 — collector 파싱 fixture 갱신용(docs/testing.md)
│   ├── gen_source_enum.py          # SOURCE_REGISTRY → src/shared/generated/raw_source_enum.py 재생성
│   ├── gen_raw_item_schemas.py     # raw DTO → src/shared/generated/raw_item_schemas.py 재생성
│   ├── gen_openapi_spec.py         # FastAPI 앱 → openapi.json(저장소 루트) 재생성
│   ├── gen_api_docs.py             # openapi.json → docs/api-reference.md(사람이 읽는 API 문서) 재생성
│   ├── build_golden_set.py         # 골든셋 생성(질문·후보·라벨) — `--questions-only`는 공급자 호출 0
│   ├── gather_rag_evidence.py      # 정답집 질문을 실제 검색에 돌려 증거 JSON을 만든다(질문마다 호출 = 비용)
│   ├── dump_golden_set.py          # 정답집을 JSON으로 내려받는다(읽기 전용 — 되돌리는 쪽은 없다)
│   ├── migrate_golden_set.py       # 파일에 있던 질문을 DB로 옮긴다(한 번·멱등 — 2026-11-10 완료)
│   ├── apply_api_nginx.sh          # 앞단(nginx) 설정만 기계에 반영한다 — 인증서는 건드리지 않는다
│   ├── evaluate_pipelines.py       # 이미 모은 증거(JSON)로 파이프라인 하나를 재고 판정해 evaluation/runs/에 회차 결과를 쓴다
│   ├── gather_evaluation_evidence.py # 수집·색인 평가의 증거를 저장소에서 읽기만 해 JSON으로 쓴다(evaluate_pipelines.py의 입력)
│   ├── promote_evaluation_baseline.py # 회차 결과를 기준선 자리로 의도적으로 승격 — 거절 조건이 있다
│   ├── gen_evaluation_report.py    # pipelines/evaluation_metrics.toml → docs/evaluation-reference.md(지표 선언 표) 재생성
│   ├── gen_deployment_overview.py  # deploy/topology.toml + 컨테이너 목록 → docs/deployment-overview.md 재생성
│   ├── gen_variants_reference.py   # pipelines/variants.toml → docs/rag-variants-reference.md 재생성
│   ├── gen_observability_policy.py # deploy/observability.toml → docs/observability-policy.md 재생성
│   ├── render_deploy_env.sh        # 필수·명시적 선택 설정을 배포 env로 렌더링
│   ├── render_rag_env.sh           # 검색 기계가 읽을 환경파일을 비밀값 저장소의 값으로 렌더링
│   ├── render_orchestrator_env.sh  # 오케스트레이터 기계가 읽을 환경파일을 렌더링(이름은 dags/_config.py에서 뽑는다)
│   ├── cleanup_rag_images.py       # 정상 RAG 배포의 오래된 커밋 이미지 정리
│   ├── gcp_deploy.sh               # 조회·수집 기계 배포 — deploy-gcp.yml이 실행(docs/deployment-gcp.md)
│   ├── gcp_deploy_rag.sh           # 이미 있는 색인 기계에 코드를 보내고 다시 띄운다
│   ├── gcp_deploy_airflow.sh       # 오케스트레이터 기계를 만들고 띄운다(docs/airflow-operations.md)
│   ├── gcp_vm_ready.sh             # 기계가 명령을 받고 Docker가 들어올 때까지 기다린다(배포가 source한다)
│   ├── gcp_enable_api_https.sh     # 일반 API에 이름과 인증서를 붙인다 — 포트·전송·설치를 묶은 한 명령
│   ├── setup_api_https.sh          # 그 기계 안에서 도는 쪽(nginx·인증서·갱신 타이머)
│   ├── setup_rag_https.sh          # 검색 서버 쪽 같은 역할
│   ├── smoke_image.sh              # 실제 이미지를 빌드해 띄우고 두 경로를 두드린다
│   ├── report_ip.sh                # 기동·주소 변경 때마다 이 기계의 바깥 주소를 알린다
│   ├── rag_on_ip_change.sh         # 주소가 바뀐 검색 기계가 인증서를 새 주소로 다시 받는다
│   ├── setup_n8n.sh                # 오케스트레이터 기계에 n8n을 세운다 — **소유자 계정을 먼저** 만들어야 한다(docs/deployment-gcp.md)
│   ├── should_deploy.sh            # 실행 리비전과 Git 누적 변경에 따른 배포 판정
│   ├── repair_round.py             # 자동 수정 고리 한 회차 진입점 — 오케스트레이터가 명령으로 부른다
│   └── verify_deployment.py        # 배포된 서버 외부 검증 — server-verify.yml이 실행(docs/ci-cd.md)
├── alembic.ini                     # 관계형 저장소 마이그레이션 설정(접속 문자열은 여기 두지 않는다)
├── migrations/                     # 관계형 저장소 스키마 마이그레이션 — 빈 DB에 테이블을 만드는 절차(데이터 이관이 아니다)
│   ├── env.py
│   └── versions/
├── openapi.json                    # 커밋된 OpenAPI 스펙 — tests/unit/test_openapi_spec.py가 코드와의 드리프트를 검증
├── dags/                           # Airflow DAG — **배선만 둔다**(로직은 scripts/orchestration/).
│   │                               #   어느 DAG가 깨어 있는지는 docs/airflow-operations.md
│   │                               #   "깨어 있는 DAG"가 소유한다
│   ├── _config.py                  # 오케스트레이터 환경의 **환경변수 단일 진입점**(Settings를 쓸 수 없다)
│   ├── _assets.py                  # DAG끼리 이어지는 자산 이름 — DAG를 정의하지 않는다(식별자 중복 방지)
│   ├── collect_sources.py          # 소스마다 컨테이너 하나로 순차 수집 → 소스별 이력 → 판정
│   ├── index_changes.py            # 수집 회차가 끝나면(자산) 바뀐 공고를 벡터로 — 원격 기계에서 돈다
│   ├── auto_repair.py              # 오류 이벤트로 깨어나 진단·수정·시험·병합하고 배포 결과를 확인(멈춘 채로 올라간다)
│   ├── refine_activities.py        # 정제(수동) — 공급자 키가 없어 첫 작업이 그 사실을 말하고 멈춘다
│   ├── reindex_all.py              # 전수 색인(수동) — 조합·세대 거절→실행 순서가 들어 있다
│   ├── evaluate_pipelines.py       # 파이프라인 평가(수동) — 선언된 파이프라인을 매핑된 작업으로 하나씩 재고 판정한다
│   ├── score_search_runs.py        # 저장해 둔 검색 순위를 등급으로 다시 잰다(모델을 부르지 않는다)
│   ├── evaluate_variants.py        # 조합 둘을 같은 질문으로 견준다(수동) — 판정은 사람이 한다
│   └── daily_digest.py             # 지난 하루를 한 장으로 — 그 장이 오지 않는 것 자체가 신호다
├── pipelines/                      # 검색 선언과 사전 생성 관심사 벡터
│   ├── variants.toml               # 검색 조합(단계별 구현·임베딩 모델·자르는 방식)
│   │                               #   API가 **기동 시 한 번** 읽는다(프로세스당 1회 — 읽는 자리가
│   │                               #   src/shared/config/variants.py이고 결과를 캐시한다). 선언을
│   │                               #   고치면 그 프로세스를 다시 띄워야 반영된다
│   ├── product_events.toml         # 제품 분석 이벤트 선언 — 이름·속성·식별 수준·내보내지 않는 이름(docs/product-analytics.md)
│   ├── required_fields.toml        # 소스별 필수 필드·게시 시각 필드 선언 — 수집 평가의 채움률·신선도 기준
│   └── evaluation_metrics.toml     # 평가 지표 선언 — 무엇을 재고 얼마나 나빠지면 막는가(docs/evaluation-design.md)
├── marketing/                      # 마케팅 회차가 **읽는 값** — 코드가 아니라 사람이 자주 바꾸는 문구와 기준이다
│   ├── platforms.toml              #   플랫폼마다 글자 수 상한·글 모양·분야 순서·카드뉴스와 댓글 링크
│   ├── digest.toml                 #   하루 한 편 모음의 선정 기준·브랜드·분야 표시 이름과 색
│   ├── cards.toml                  #   카드뉴스의 크기·색·글꼴·고정 문구
│   ├── hashtags.toml               #   분야마다 글 끝에 붙는 꼬리말. 분야를 빠뜨리면 검사기가 막는다
│   └── templates/                  #   플랫폼별 글 틀(자리표시자는 src/core/services/marketing/composing.py가 안다)
├── evaluation/                     # 평가 산출물 — 기계가 쓰고 커밋된다(API는 읽지 않는다). **첫 회차가 만든다**(빈 폴더를 커밋하지 않는다)
│   ├── baseline/                   #   기준선 — promote_evaluation_baseline.py로만 옮긴다
│   ├── observations/               #   gather_evaluation_evidence.py가 쓰는 증거 파일(<파이프라인>.json) — 모은 시각(`gathered_at`)이 함께 실리고, 낡으면 판정이 거절한다
│   └── runs/                       #   회차 결과(<날짜>-<파이프라인>.json)
├── cron/                           # 배포 서버 OS cron 스케줄링 — **되돌릴 때 쓰는 것**(예약은 꺼져 있다)
│   ├── README.md
│   ├── collect_all.sh              # cron이 부르는 수집 루프 — 소스마다 메모리 상한 건 별도 컨테이너를 순차 실행
│   └── crontab.example
├── tests/
│   ├── conftest.py                 # 공용 fixture(mongomock, TestClient)
│   ├── shell.py                    # 쓸 수 있는 bash를 찾고 경로를 그 bash의 모양으로 바꾼다
│   ├── fixtures/                   # collector 파싱 회귀 테스트용 저장된 원본 HTML/JSON
│   ├── unit/                       # 외부 의존성 없는 순수 로직 테스트
│   ├── api/                        # FastAPI 라우터 테스트(TestClient + mongomock)
│   ├── deploy/                     # 배포 스크립트의 **논리**를 대역 gcloud로 돌려 본다(클라우드에 닿지 않는다)
│   ├── dags/                       # DAG 파싱과 배선 — 오케스트레이터 환경에서만 돈다
│   └── rehearsal/                  # 사람이 손으로 부르는 예행연습 — 자동 수집에 걸리지 않는 이름이다
├── sdk/                            # TypeScript FE SDK(openapi.json에서 코드젠) — docs/sdk.md
│   └── tests/                      #   배포 판정만 고정한다(버전 증가 폭·해시 대상). node --test로 돈다
├── requirements.txt                # 실행 + 테스트 의존성(배포 이미지가 설치하는 것)
├── requirements-dev.txt            # 위 + lint/커밋훅 도구(로컬 개발·CI용)
├── pyproject.toml                  # 도구 설정 단일 파일(ruff/pytest/coverage/mypy) — docs/ci-cd.md 참고
├── .pre-commit-config.yaml         # 커밋 전 자동 검사 훅
├── Dockerfile
├── docker-compose.yml              # 로컬 데모: API + MongoDB 동시 기동
├── .env / .env.example
└── .gitignore / .dockerignore
```

## 폴더별 역할 한 줄 요약

| 폴더 | 역할 | 이 폴더에 넣지 않는 것 |
|---|---|---|
| `src/collectors/` | 외부 사이트/API에서 원본 데이터를 가져온다. 소스 등록 단일 지점(`registry.py`의 `SOURCE_REGISTRY`), 인스턴스 조립(`factory.py`), 공통 HTTP 정책(`http.py`)도 여기 둔다 | MongoDB 쿼리, FastAPI 관련 코드 |
| `src/api/` | HTTP로 데이터를 조회/등록/수정/삭제한다 | 크롤링/HTTP 스크래핑 로직 |
| `src/core/types/persistence/` | MongoDB 문서 구조를 그대로 타입으로 명시하는 dataclass(유일 진실)와, 저장 기술과 무관한 문서 계약 상수(스키마/처리 버전, 키워드 검색 대상 필드) | pydantic 스키마(그건 `src/api/schemas/`), 인프라 코드 |
| `src/core/services/` | 검색 정책·표본 색인 로직과 두 배치 하위 패키지를 갖는다 — `collection/`은 수집 오케스트레이션(`crawl_runner.py`)과 두 갈래의 규칙 정규화(`schema_mapping.py` — 개편 전 공통 스키마, `canonical_mapping.py`+`canonical_coverage.py` — canonical 구조), `refinement/`는 2단계 데이터 정제 파이프라인(AI 구조화 추출/분류/자격구조화/중복제거). API 서버와 `scripts/` 양쪽에서 재사용 | MongoDB 쿼리 문법(그건 `src/infra/repositories/`), FastAPI 관련 코드 |
| `src/core/ports/` | 저장·AI 등 교체 가능한 의존의 추상 인터페이스(`typing.Protocol`) — API 서비스와 배치 실행기가 구체 구현 대신 참조 | 구체 구현 코드(그건 `src/infra/`) |
| `src/infra/` | `core/ports/`의 Protocol을 만족하는 저장소 구체 구현 — 문서 저장소 쪽(`repositories/`, `db.py`, `crawl_runner.py`, `crawl_storage.py`, `raw_document_reader.py`)과 관계형 저장소 쪽(`postgres/`), 공개 캐시(`activity_cache.py`). **저장 기술 이름이 저장소에서 등장해도 되는 유일한 폴더다** | 비즈니스 규칙(그건 `src/api/services/`) |
| `migrations/` | 관계형 저장소의 스키마를 어떤 순서로 만들고 바꾸는가 — 빈 DB에 테이블을 만드는 절차다 | 데이터를 옮기는 코드(그런 경로는 두지 않는다 — 원본이 문서 저장소에 남아 언제든 다시 만들 수 있다) |
| `src/shared/config/` | 환경변수를 읽는 단일 진입점(`Settings`/`get_settings()`) — 모든 계층이 여기서만 설정값을 가져온다([`secrets-and-config.md`](./secrets-and-config.md)) | 특정 계층에만 필요한 상수·비즈니스 규칙 |
| `src/shared/errors/` | 전 계층이 공유하는 예외 계층([`exceptions.md`](./exceptions.md)) — 순수 파이썬이라 API 서버 없이 실행되는 모듈도 쓴다 | 예외를 HTTP 응답으로 바꾸는 코드(그건 `src/api/errors/`) |
| `src/shared/observability/` | 로그의 **모양과 레벨을 고르는 유일한 자리**(`logging_setup.py`), 기계가 거를 수 있는 한 줄 JSON 포맷터, 이 프로세스의 추적 식별자. API 서버만 쓰는 것이 아니라 **배치 컨테이너도 같은 모양으로 적어야** 알림이 들고 온 식별자로 그 기계의 줄을 거를 수 있다([`error-handling-and-logging.md`](./error-handling-and-logging.md)) | 무엇을 로그로 남길지의 판단(그건 각 계층), 감사 원장에 쓰는 일(그건 `src/infra/repositories/audit_repository.py`) |
| `src/shared/generated/` | 여러 계층이 함께 참조하는 코드젠 산출물 — `RawSource` Enum(`raw_source_enum.py`)과 소스별 raw 응답 스키마(`raw_item_schemas.py`) | 손으로 고치는 코드(재생성되면 덮어써짐) |
| `scripts/` | 사람이나 스케줄러가 직접 실행하는 엔트리포인트 스크립트 + 배치 경로의 조립(구체 구현체를 만들어 `src/core/services/`의 실행 함수에 주입) | 재사용 가능한 로직 자체(로직은 src/에 두고 여기선 호출만) |
| `scripts/orchestration/` | DAG가 부르는 실행 모듈 — 컨테이너 명령 만들기·원격 색인·실패 알림·변형 비교·자동 수정 고리 호출과 진단 리포트(`repair_report.py`). **표준 라이브러리만 쓴다**: 오케스트레이터는 이 저장소와 환경을 공유할 수 없어(`requirements-airflow.txt`) 여기에 `src.*`나 저장 기술이 들어오면 DAG가 뜨지 않는다(`tests/unit/test_dag_thinness.py`가 막는다) | 저장소 코드·저장 기술 import, DAG 정의 자체(그건 `dags/`) |
| `scripts/marketing/` | 마케팅 회차의 진입점 — 소재 고르기부터 글 만들기·올리기·보고까지 한 회차를 끝까지 도는 `run_round.py`와, 그 회차가 **아예 돌지 못한** 침묵을 보는 `check_silence.py`. 침묵 감시가 회차 모듈을 수입하지 않는 이유: 그러면 발행 쪽 수입이 깨지는 날 **그것을 지켜보는 검사가 함께 죽는다** | 글을 고르고 만드는 규칙 자체(그건 `src/core/services/marketing/`), 올리는 구현(그건 `src/infra/marketing/`) |
| `deploy/n8n/` | n8n이 발행 회차를 돌리는 데 쓰는 것 — 워크플로 정의(`marketing-publish.json`)와 그 워크플로가 ssh로 실행하는 **강제 명령**(`run-round.sh`). 회차의 실제 명령(이미지·메모리·시간 제한)을 이 파일이 소유한다. 저장소에 두는 이유: n8n 화면에서 고친 것은 기록이 남지 않고, 그 기계를 다시 만드는 날 사라진다 | 비밀값(그건 비밀값 저장소), 회차 코드(그건 `scripts/marketing/`) |
| `dags/` | **배선만** — 어떤 작업이 어떤 순서로 돌고 주기·재시도·동시 실행 수가 얼마인가. 값은 `_config.py`가, 자산 이름은 `_assets.py`가 소유한다. 쓰는 방법은 [`airflow-operations.md`](./airflow-operations.md), 근거는 [`airflow-orchestration-plan.md`](./airflow-orchestration-plan.md) | 실제 하는 일(그건 컨테이너 안에서 — `scripts/orchestration/`이 명령을 만든다), 판단 로직, 저장소 코드 import |
| `pipelines/` | 검색 조합·평가 질문 선언과 모델 정보를 동봉한 사전 관심사 벡터. **커밋되므로 "무엇이 도는가"가 git 이력에 남는다**(환경변수로 하면 서버에 들어가 봐야 안다). `variants.toml`은 이미지에 들어가 API가 기동 시 읽으므로 **배포 판정 경로에 포함된다**(`scripts/should_deploy.sh`) — 그 파일만 바뀐 변경도 배포되어야 새 조합이 돈다 | 코드, 비밀값(그건 비밀값 저장소), 기계마다 다른 값(그건 환경변수) |
| `sdk/` | `openapi.json`에서 코드젠되는 TypeScript FE SDK([`sdk.md`](./sdk.md)). `tests/`는 배포 판정(버전 증가 폭·해시 대상)만 고정한다 | 백엔드 동작 테스트(그건 `tests/`), 생성물 수정(덮어써짐) |
| `evaluation/` | 평가의 기준선과 회차 결과 — 기계가 쓴 키 정렬 JSON이라 차이가 "어느 숫자가 움직였나"로 읽힌다(근거는 [`evaluation-design.md`](./evaluation-design.md) 7절). API가 읽지 않으므로 런타임 선언이 아니다 | 손으로 쓴 값, 항목별 원본 출력 |
| `marketing/` | 마케팅 자동화가 **읽는 값** — 플랫폼마다 어떤 모양으로 올리는가(`platforms.toml`), 그날 무엇을 몇 건 쓸 것인가(`digest.toml`), 카드뉴스의 모양(`cards.toml`), 플랫폼별 글 틀(`templates/`), 분야마다 글 끝에 붙는 꼬리말(`hashtags.toml`). 코드와 갈라 둔 이유는 **사람이 가장 자주 바꾸는 것이 문구**여서다 — 코드 안에 두면 문구 한 줄 고치는 일이 배포가 된다([`../marketing/README.md`](../marketing/README.md)) | 코드(그건 `src/core/services/marketing/`과 `scripts/marketing/`), 비밀값(그건 비밀값 저장소) |
| `cron/` | 배포 서버 OS cron 스케줄 정의와 **수집을 어떤 프로세스 경계에서 돌리는지**([`../cron/README.md`](../cron/README.md)). 수집을 깨우는 일은 `dags/`가 넘겨받았고 **이 예약은 꺼져 있다** — 남겨 두는 이유는 되돌릴 때 읽을 것이기 때문이다(절차는 [`airflow-operations.md`](./airflow-operations.md) "되돌리기"). 둘이 동시에 켜지는 것은 검사기가 막는다 | 무엇을 어떻게 수집·저장하는지(그건 `scripts/run_collectors.py` → `src/core/services/collection/`) |
| `tests/` | pytest 테스트([`testing.md`](./testing.md)) | 프로덕션 코드 |
| `docs/` | 팀 표준 문서 | 실제 코드(문서 안 코드 블록은 예시일 뿐, 실행되는 소스 아님) |
| `.claude/` | 저장소를 여는 개발 도구가 자기 동작을 설정하는 파일 — 이 저장소가 만드는 제품이 아니므로 이 문서 세트의 규칙(문서 헤더, 이력 로그, 자동 검사)이 적용되지 않는다([`ci-cd.md`](./ci-cd.md) "검사 범위") | 제품 코드·문서·설정(그건 위 폴더들) |

## 네이밍 규칙 (기존 `docs/coding-standards.md` §1 승계 + 확장)

| 대상 | 규칙 | 예시 |
|---|---|---|
| 패키지/모듈 폴더 | snake_case | `government_policy/`, `data_go_kr/` |
| 사이트별 하위 폴더(collector) | 사이트 영문명(소문자) | `bokjiro/`, `linkareer/` |
| 파이썬 파일 | snake_case | `activity_repository.py` |
| collector 모듈 파일(파일 하나로 된 수집기) | 그 수집기의 `source`명과 같게 — `<source>.py` (source 네이밍 규칙은 [`collector-integration.md`](./collector-integration.md) §4가 소유한다) | `bokjiro.py`(source `bokjiro`), `linkareer_activity.py`(source `linkareer_activity`) |
| collector 패키지 내부 모듈(수집기를 책임별로 쪼갠 경우) | 책임 이름 고정 — `client.py`(네트워크) / `parser.py`(순수 파싱) / `collector.py`(오케스트레이션 + `BaseCollector` 래퍼). 그 셋에 안 들어가는 책임만 이름을 새로 짓는다 | `job/jobkorea/client.py`, `job/jobkorea/classification.py` |
| FastAPI 라우터 파일 | 리소스명 복수형 snake_case | `routers/activities.py` |
| 라우터 부속 모듈(응답 문서화/쿼리 파라미터) | 대응 라우터와 같은 파일명 | `responses/activities.py`, `params/activities.py` |
| presenter 파일 | `<domain>_presenter.py`, 함수는 `to_<응답 모델 snake_case>()` | `presenters/activity_presenter.py`, `to_activity_read()` |
| repository 부속 모듈(한 컬렉션의 책임을 나눈 파일) | `<domain>_<책임>.py` — 진입점은 `<domain>_repository.py` 그대로 | `activity_query_builder.py`, `activity_dto_mapper.py`, `activity_refinement_writer.py` |
| 클래스(collector) | PascalCase, `<Site>Collector` | `BokjiroCollector` |
| 클래스(서비스/레포지토리) | PascalCase, `<Domain>Service`/`<Domain>Repository` | `ActivityService`, `ActivityRepository` |
| pydantic 스키마 클래스 | PascalCase, `<Domain><Base/Create/Read>` | `ActivityRead` |
| MongoDB 컬렉션명 | snake_case, raw는 `raw_<source>`, 통합은 `common_<domain>` | `raw_bokjiro`, `common_activities` |

## 임포트·단독 실행 규칙

모든 모듈은 `from src.collectors.base import BaseCollector`처럼 **최상위 패키지 이름부터 적는 절대
임포트**를 쓴다(상대 임포트 금지). 접두사는 그 모듈이 사는 최상위 패키지를 따른다 — `src.`,
`scripts.`, `tests.`. 이 규칙은 ruff의 `TID252`(`ban-relative-imports = "all"`)가
강제한다 — 상대 임포트를 쓰면 `ruff check .`가 실패한다.

collector를 하나만 손으로 돌릴 때는 저장소 루트에서 `python -m src.collectors.<category>.<site>`로
실행한다. 이 방식이면 저장소 루트가 자동으로 `sys.path`에 들어가므로 `src/` 아래 어떤 모듈도
`sys.path`를 조작하지 않는다(`sys.path.insert(...)`는 `scripts/`처럼 `python
<파일경로>`로 직접 실행되는 스크립트에만 있다). 실행 본문은 각 패키지의
`__main__.py`가 `src/collectors/cli.py`의 `run_source_cli()`를 호출하는 형태로 통일돼 있다
([`collector-integration.md`](./collector-integration.md) §1). API 서버도 같은 이유로 저장소 루트에서
`uvicorn src.api.main:app`으로 띄운다.

AI 검색의 타입·Port·정책·어댑터 구조는 [ai-search.md](./ai-search.md)를 따른다.

검색 변경 Port는 `src/core/ports/search_sync.py`가 소유한다.

검색 필드 정제 파일럿은 `scripts/preview_search_facts.py`가 조립하며,
`src/core/types/search_facts.py`가 제안 계약을, `src/core/services/search_fact_validation.py`가
인용·금액 범위 검증을 소유한다. [정제 문서](./data-refinement.md)를 따른다.

일반 API에 이름과 HTTPS를 붙이는 일은 `scripts/gcp_enable_api_https.sh`(바깥쪽)와
`scripts/setup_api_https.sh`(기계 안쪽)가 나눠 갖고, 설정 원본은 `deploy/api-https/`에 둔다.
그렇게 둘로 나눈 이유: 포트를 여는 일은 클라우드 자격증명이 있는 바깥에서만 되고, 인증서를 받는
일은 그 이름으로 들어오는 요청을 받을 수 있는 기계 안에서만 된다.

RAG IP HTTPS 초기 설정은 `scripts/setup_rag_https.sh`가 담당하며, 호스트 설정 원본은
`deploy/rag-https/`에 둔다. 실행·인증서 운영은 [배포 문서](./deployment-gcp.md#rag-고정-ip-https)를 따른다.

## 개인 작업공간 구현 위치

- `src/core/ports/workspace_repository.py`: 계정별 작업공간 저장 계약.
- `src/core/services/account/workspace.py`: revision 충돌 정책.
- `src/infra/repositories/workspace_repository.py`: MongoDB 조회·조건부 교체.
- `src/api/schemas/workspace.py`: 크기 제한을 포함한 HTTP 모델.
- `src/api/presenters/workspace_presenter.py`: 저장 결과의 HTTP 응답 변환.

라우팅은 기존 `src/api/routers/accounts.py`, 조립은 `src/api/deps.py`가 담당한다.

계정의 표시 이름 생성은 `src/core/services/account/nickname.py`, 탈퇴 순서와 실패 전파는
`src/core/services/account/withdrawal.py`가 담당한다. 닉네임 칼럼 마이그레이션은
`migrations/versions/0003_account_nickname.py`이며 계정의 기존 Port와 관계형 구현을 확장한다.

검색 실행 기록을 읽는 진입점은 `scripts/inspect_search_trace.py`다. 계약과 절차는
[AI 검색](ai-search.md)의 오류 원인 추적 절을 따른다.


지원 URL 보충 정책은 `src/core/services/collection/application_url_backfill.py`, 저장 계약은
`src/core/ports/application_url_backfill.py`에 둔다. 실행 스크립트가 기존 원본·공통 리포지토리를
조립한다. 사용법은 [수집 표준](collector-integration.md)을 따른다.

상세 본문 보충 정책은 `src/core/services/collection/collected_content_backfill.py`, 저장 계약은
`src/core/ports/collected_content_backfill.py`, 표시용 원문 매핑은
`src/core/services/collection/collected_content.py`에 둔다. 잡코리아의 RSC 복원과 구조화 조건 파싱은
`src/collectors/job/jobkorea/rsc.py`와 `src/collectors/job/jobkorea/structured_detail.py`가 맡는다.
