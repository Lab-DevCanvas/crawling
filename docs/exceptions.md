# 예외 카탈로그 · 배치 규칙

> 버전: 1.7 · 최종 갱신: 2026-12-20
> 역할/범위: 이 저장소에 존재하는 예외 클래스 전체 목록과, 새 예외를 어디에 어떤 모양으로 추가할지에
> 대한 규칙을 정의한다. "예외를 어디서 잡고 어떻게 로그로 남기는지"와 에러 응답 포맷(RFC 9457
> Problem Details)은 [`error-handling-and-logging.md`](./error-handling-and-logging.md)가 다룬다.

## 1. 예외는 전부 `src/shared/errors/`에 있다

예외 **정의**는 도메인별로 `src/shared/errors/<도메인>.py` 한 곳에만 둔다. 서비스 파일이나 실행
모듈 안에서 예외를 새로 정의하지 않는다.

```text
src/shared/errors/
├── base.py            # AppError + 상태코드별 구체 서브클래스
├── activity.py        # 통합 활동(common_activities)
├── collection.py      # 수집 도중의 실패 분류(ItemDetailError 등) — AppError가 아닌 배치 내부 신호
├── raw.py             # 원본 수집 항목(raw_*)
├── crawl_job.py       # 수동 크롤링 작업(crawl_jobs)
├── source_config.py   # 소스 운영 설정(source_configs)
├── crawl.py           # collector 실행
├── refinement.py      # 데이터 정제(AI 호출)
├── ai_search.py       # AI 검색(제한·공급자)
├── evaluation.py      # 판정 화면의 거절(없는 질문·담을 수 없는 판정)
├── marketing.py       # 마케팅 발행(플랫폼이 담은 것을 준비하지 못함)
└── account.py         # 계정·인증·인가
```

이 배치를 고른 이유는 두 가지다.

1. **`fastapi`를 import하지 않는 자리여야 한다.** 예외를 쓰는 쪽에는 API 서버 없이 실행되는
   `scripts/`·`src/collectors/`·`src/core/`도 포함된다. 예외 계층이 FastAPI와 같은 파일에 있으면
   이 모듈들이 예외 하나 때문에 웹 프레임워크에 묶인다. `src/shared/errors/`는 순수 파이썬만 쓴다.
2. **계층마다 같은 상황에 다른 예외를 만들지 않게 한다.** 한 상황에 예외가 둘이면 잡는 쪽이 어느
   것을 잡아야 하는지 매번 달라진다 — 예를 들어 "등록되지 않은 collector source"는 작업 생성
   시점(`CrawlJobService.create_job()`)과 실행 시점(`crawl_runner.run_source()`) 둘 다에서
   발생하지만, 두 곳이 같은 `UnknownSourceError`를 던진다.

`src/shared/errors/__init__.py`는 아무것도 re-export하지 않는다 — 예외 하나를 가져오는 경로가
항상 `from src.shared.errors.<도메인> import <예외>` 하나이게 하기 위함이다.

의존 방향은 `api`/`core`/`infra`/`collectors` → `shared` 한 방향이다. 그래서 `src/shared/errors/`는
다른 계층을 import하지 않는다 — 예외 메시지에 도메인 데이터(예: 허용 값 목록)가 필요하면 그
데이터를 소유한 호출부가 생성자 인자로 넘긴다(`InvalidCollectionTypeError`가 그 예다).

## 2. 예외 전체 목록

`http_status`·`code`는 각 예외가 상속한 `base.py`의 구체 서브클래스에서 온다. HTTP 요청 경로에서
발생하면 중앙 핸들러가 이 값 그대로 응답을 만든다.

### 2-1. 베이스 (`src/shared/errors/base.py`)

| 예외 | HTTP 상태 | 에러 코드 | 언제 발생하는가 |
|---|---|---|---|
| `AppError` | 500 | `INTERNAL_ERROR` | 직접 던지지 않는다 — 모든 도메인 예외의 공통 베이스이자 중앙 핸들러의 등록 대상 |
| `NotFoundError` | 404 | `NOT_FOUND` | 리소스가 존재하지 않음 |
| `ValidationError` | 400 | `VALIDATION_FAILED` | 값은 파싱됐지만 도메인 규칙상 유효하지 않음 |
| `UnprocessableEntityError` | 422 | `UNPROCESSABLE_ENTITY` | 값이 허용 집합(Enum 성격) 밖이거나 알 수 없는 참조 |
| `ConflictError` | 409 | `CONFLICT` | 요청은 유효하지만 현재 리소스 상태와 충돌 |
| `UnauthenticatedError` | 401 | `UNAUTHENTICATED` | 요청자가 누구인지 확인할 수 없음 |
| `ForbiddenError` | 403 | `FORBIDDEN` | 누구인지는 확인됐으나 그 일을 할 권한이 없음 |

`ValidationError`(400)와 `UnprocessableEntityError`(422)를 나눈 기준: FastAPI가 pydantic 검증
실패에 이미 422를 쓰므로, 그와 결이 같은 "형식은 맞지만 의미가 잘못됨"은 422로, 그 외 도메인 규칙
위반은 400으로 보낸다.

`UnauthenticatedError`(401)와 `ForbiddenError`(403)를 나눈 기준: 401은 "다시 로그인하면 될 수
있다"이고 403은 "다시 로그인해도 안 된다"다. 섞으면 클라이언트가 갱신을 무한히 시도한다.

### 2-2. 도메인 예외

| 예외 | 정의 위치 | HTTP 상태 | 에러 코드 | 언제 발생하는가 |
|---|---|---|---|---|
| `ActivityNotFoundError` | `errors/activity.py` | 404 | `NOT_FOUND` | 해당 id의 활동 문서가 없음 |
| `ActivityNotMergedError` | `errors/activity.py` | 409 | `CONFLICT` | 병합되지 않은 문서를 원복하려 함(원복할 대상이 없음) |
| `InvalidPublishStatusError` | `errors/activity.py` | 400 | `VALIDATION_FAILED` | `publish_status`가 PUBLISHED/REVIEW_REQUIRED/HIDDEN 밖의 값 |
| `InvalidCursorError` | `errors/activity.py` | 400 | `VALIDATION_FAILED` | 검색 `cursor`가 유효한 문서 id 문자열이 아님 |
| `RawItemNotFoundError` | `errors/raw.py` | 404 | `NOT_FOUND` | 해당 `native_id`의 원본 항목이 없음 |
| `RawItemVersionNotFoundError` | `errors/raw.py` | 404 | `NOT_FOUND` | 항목은 있지만 요청한 `version`이 버전 이력에 없음 |
| `CrawlJobNotFoundError` | `errors/crawl_job.py` | 404 | `NOT_FOUND` | 해당 id의 크롤링 작업 문서가 없음 |
| `CrawlJobAlreadyRunningError` | `errors/crawl_job.py` | 409 | `CONFLICT` | 같은 source에 이미 pending/running인 작업이 있음 |
| `SourceConfigNotFoundError` | `errors/source_config.py` | 404 | `NOT_FOUND` | 해당 `source_id`의 소스 설정이 없음 |
| `InvalidCollectionTypeError` | `errors/source_config.py` | 422 | `UNPROCESSABLE_ENTITY` | `collection_type`이 허용된 수집 방식 밖의 값 |
| `InvalidPolicyStatusError` | `errors/source_config.py` | 422 | `UNPROCESSABLE_ENTITY` | `policy_status`가 허용된 상태 밖의 값 |
| `PolicyNotApprovedError` | `errors/source_config.py` | 409 | `CONFLICT` | `policy_status`가 APPROVED가 아닌 소스를 활성화하려 함 |
| `UnknownSourceError` | `errors/crawl.py` | 422 | `UNPROCESSABLE_ENTITY` | 등록된 collector가 없는 source명이 요청됨 |
| `SourceDisabledError` | `errors/crawl.py` | 409 | `CONFLICT` | 운영자가 비활성화한 소스가 실행 요청됨 |
| `RefinementAIError` | `errors/refinement.py` | 500 | `INTERNAL_ERROR` | Claude API 호출/응답 파싱 실패(SDK 재시도 소진 포함) |
| `MarketingContainerNotReadyError` | `errors/marketing.py` | 503 | `MARKETING_CONTAINER_NOT_READY` | Threads·Instagram이 담은 글·그림을 정해진 횟수 안에 준비하지 못했다(회차 안에서만 난다) |

마지막 네 개는 HTTP 요청 경로 밖(cron 실행, 백그라운드 작업, 정제 배치)에서도 발생한다. 그 경로에는
중앙 핸들러가 없으므로 `http_status`가 실제로 쓰이지 않고, 호출부가 직접 처리한다 — 어느 호출부가
무엇을 하는지는 [`error-handling-and-logging.md`](./error-handling-and-logging.md) §3 요약 표에 있다.

## 3. 새 예외를 추가할 때

1. **도메인을 고른다.** 위 목록의 파일 중 그 예외가 말하는 대상을 소유한 파일에 넣는다. 어느 것에도
   안 맞는 새 도메인이면 `src/shared/errors/<도메인>.py`를 새로 만든다.
2. **`base.py`의 구체 서브클래스 하나를 상속한다.** 404/400/422/409 중 어디에도 맞지 않는 상태코드가
   실제로 필요해지면 그때 `base.py`에 서브클래스를 추가한다 — 쓰지 않을 상태코드를 미리 만들지 않는다.
3. **생성자에서 메시지를 직접 만든다.** 원인 값을 인스턴스 속성으로도 남겨 호출부가 문자열을
   다시 파싱하지 않게 한다.
   ```python
   # src/shared/errors/activity.py
   class ActivityNotFoundError(NotFoundError):
       def __init__(self, activity_id: str):
           self.activity_id = activity_id
           super().__init__(f"activity not found: {activity_id}")
   ```
4. **메시지는 상태만이 아니라 다음 행동까지 담는다**(가능한 경우). 예: `CrawlJobAlreadyRunningError`는
   충돌한 작업 id와 "완료 후 다시 시도하라"를 함께 담는다.
5. **구조화된 추가 컨텍스트는 `details`로 넘긴다.** `super().__init__(detail, details={...})`로 넘긴
   값은 에러 응답 바디의 `details` 필드로 그대로 나간다.
6. **`src/shared/errors/` 밖에서 정의하지 않는다.** 서비스·라우터·실행 모듈은 import해서 던지기만 한다.
7. **이 문서의 §2 표에 한 줄 추가한다.** 표에 없는 예외는 없는 것과 같다.
8. **그 예외를 던지는 엔드포인트가 있으면, 상태코드를 그 라우터의 `responses=`에 문서화한다.**
   문서화 상수는 `src/api/responses/<라우터>.py`에 `problem_response(<상태코드>, "<발생 조건>")`로
   만들고 라우터가 import해서 `responses={**A, **B}`로 붙인다. 라우터 파일에 dict를 인라인으로
   쓰면 `scripts/check_router_schema_separation.py`의 `responses_doc` 규칙이 CI에서 막는다. 그
   엔드포인트에 같은 상태코드가 이미 문서화돼 있으면 설명 문자열이 새 예외까지 포함하는지만
   확인한다. 요청 경로 밖(cron·백그라운드 작업·정제 배치)에서만 나는 예외는 노출할 엔드포인트가
   없으므로 7단계에서 끝난다.
9. **`responses=`를 건드렸으면 생성물을 재생성해 함께 커밋한다.**

   ```bash
   python scripts/gen_openapi_spec.py   # openapi.json
   python scripts/gen_api_docs.py       # docs/api-reference.md
   ```

   상태코드 하나가 늘어도 `openapi.json`의 해당 오퍼레이션과 그 산출물에서 생성되는
   `docs/api-reference.md`가 함께 바뀐다 — 빠뜨리면 `tests/unit/test_openapi_spec.py`의 드리프트
   검사가 실패한다. 새 엔드포인트를 만든 것이 아니므로 `sdk/scripts/gen-sdk.mjs`의 오퍼레이션
   매핑은 손대지 않는다(FE SDK 타입은 `openapi.json`에서 다시 생성된다).

## 계정·인증·인가 예외

설계와 각 결정의 근거는 [계정·인증·인가](./accounts-and-auth.md)가 소유한다.

| 예외 | 정의 위치 | HTTP / 코드 | 언제 발생하는가 |
|---|---|---|---|
| `TokenExpired` | `errors/account.py` | 401 / `UNAUTHENTICATED` | 수명이 지난 토큰 — 갱신으로 이어진다 |
| `TokenInvalid` | `errors/account.py` | 401 / `UNAUTHENTICATED` | 서명 불일치·구조 손상·종류 불명, 또는 갱신에 Access 토큰을 냈을 때 |
| `SessionNotActive` | `errors/account.py` | 401 / `UNAUTHENTICATED` | 서명은 맞지만 세션이 끊겼다(로그아웃·다른 기기 차단) |
| `UnknownProvider` | `errors/account.py` | 422 / `UNPROCESSABLE_ENTITY` | 조립 지점이 그 제공자 구현을 넣지 않았다 |
| `ForbiddenProfileField` | `errors/account.py` | 400 / `VALIDATION_FAILED` | 받지 않기로 한 값(주민등록번호·계좌·증빙서류 등)이 입력에 섞여 있다 |
| `AccountNotFoundError` | `errors/account.py` | 404 / `NOT_FOUND` | 세션은 살아 있으나 계정 레코드가 없다 |
| `OperatorRequiredError` | `errors/account.py` | 403 / `FORBIDDEN` | 운영자 전용 경로를 사용자 역할로 호출했다 |
| `ConcurrentAccountWrite` | `errors/account.py` | 409 / `CONFLICT` | 같은 계정·프로필을 동시에 처음 만들려 해 하나가 밀렸다 — 다시 보내면 성공한다 |
| `AuthSetupMissingError` | `errors/account.py` | 503 / `SERVICE_UNAVAILABLE` | 서명 비밀값·제공자 식별자·계정 저장소 설정이 없어 그 경로를 돌릴 수 없다 |
| `IdentityVerificationFailed` | `src/infra/auth/oidc_identity.py` | 401 / `UNAUTHENTICATED` | 제공자 증명을 신뢰할 수 없다 |

**`IdentityVerificationFailed`만 `errors/` 밖에 있다.** 제공자 토큰 검증 어댑터가 그 실패의
유일한 발생 지점이고, 그 어댑터 밖에서는 잡을 이유가 없기 때문이다 — 다른 계층은 이 예외를
이름으로 참조하지 않고 401로만 다룬다.

**실패 이유를 메시지에 나누어 담지 않는다.** 토큰이 없는 것·만료된 것·위조된 것·세션이 끊긴 것이
모두 같은 문장을 돌려준다. 어느 검사에서 걸렸는지 알려주면 무엇을 고치면 통과하는지 알려주는
것과 같다. 다만 `AuthSetupMissingError`는 **무엇을 채워야 하는지** 적는다 — 그것은 공격자에게
쓸모가 없고 고치는 사람에게는 유일하게 필요한 정보다.

## 판정 화면 예외

| 클래스 | 모듈 | HTTP / 코드 | 의미 |
|---|---|---|---|
| `JudgementQuestionNotFoundError` | `src/shared/errors/evaluation.py` | 404 / JUDGEMENT_QUESTION_NOT_FOUND | 정답집에도 후보 파일에도 없는 질문 |
| `JudgementRejectedError` | `src/shared/errors/evaluation.py` | 422 / JUDGEMENT_REJECTED | 척도 밖의 값·빈 사유·빈 판정자·질문에 속하지 않는 항목 |

## AI 검색 예외

| 클래스 | 모듈 | HTTP / 코드 | 의미 |
|---|---|---|---|
| `ServiceUnavailableError` | `src/shared/errors/base.py` | 503 / SERVICE_UNAVAILABLE | 기능·외부 의존성 사용 불가 베이스 |
| `StorageUnavailableError` | `src/shared/errors/storage.py` | 503 / STORAGE_UNAVAILABLE | 저장소 커넥션이 죽었다 — 잠시 뒤 다시 하면 될 일. **라우터가 올리는 예외가 아니다**: 중앙 핸들러가 처리되지 않은 예외의 사슬에서 연결 계층 SQLSTATE를 보고 500 대신 이것으로 답한다(`Retry-After` 포함) |
| `TooManyRequestsError` | `src/shared/errors/base.py` | 429 / TOO_MANY_REQUESTS | 용량 제한 베이스 |
| `AISearchUnavailableError` | `src/shared/errors/ai_search.py` | 503 / AI_SEARCH_UNAVAILABLE | 검색 비활성·저장소·시간 초과 |
| `AIProviderError` | `src/shared/errors/ai_search.py` | 503 / AI_PROVIDER_UNAVAILABLE | 모델 호출/출력 검증 실패 |
| `SearchVariantSetupError` | `src/shared/errors/ai_search.py` | 503 / SEARCH_VARIANT_SETUP | 변형 선언을 쓸 수 없어 검색 경로를 조립하지 못함 — **설정 오류**이지 서버 결함이 아니다 |
| `AISearchLimitError` | `src/shared/errors/ai_search.py` | 429 / AI_SEARCH_LIMIT | 검색 제한의 공통 기반 |

생성 단계의 공급자 오류는 서비스가 카드 대체 응답으로 변환할 수 있다. 동작은 [ai-search.md](./ai-search.md)를 본다.

검색 제한의 세부 예외는 다음과 같다. 응답·처리 규칙은 [AI 검색](./ai-search.md#검색-제한-오류-계약)을 따른다.

| 예외 | 위치 | HTTP / 코드 | 원인 |
|---|---|---|---|
| `AISearchBusyError` | `src/shared/errors/ai_search.py` | 429 / AI_SEARCH_BUSY | 서버 동시 처리 슬롯 소진 |
| `AISearchRateLimitError` | `src/shared/errors/ai_search.py` | 429 / AI_SEARCH_RATE_LIMIT | 공용 분당 한도 |
| `AISearchDailyLimitError` | `src/shared/errors/ai_search.py` | 429 / AI_SEARCH_DAILY_LIMIT | 공용 일일 한도 |
| `AIProviderLimitError` | `src/shared/errors/ai_search.py` | 503 / AI_PROVIDER_LIMIT | 공급자 HTTP 429 |
