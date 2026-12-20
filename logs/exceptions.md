# `docs/exceptions.md` 변경 이력

> 대응 문서: [`../docs/exceptions.md`](../docs/exceptions.md). 이 파일은 로그다 — 현재 예외
> 카탈로그와 배치 규칙은 대응 문서를 본다.

## 2026-12-20 — v1.7 마케팅 발행 예외

플랫폼이 담은 것을 준비하지 못할 때 쓰던 예외가 발행 모듈 안에 정의돼 있었다. 이를 `src/shared/errors/marketing.py`로 옮기고 표에 넣었다(`MARKETING_CONTAINER_NOT_READY`).

## 2026-12-11 — v1.6 저장소를 못 쓰는 상태를 표에 넣었다

`STORAGE_UNAVAILABLE`(503) 줄을 더했다. 커넥션 풀러가 끊은 것은 서버 결함이 아니라 잠깐
못 쓰는 상태이고, 그것을 500으로 보고하면 손쓸 수 없는 고장이 결함으로 세어진다.

## 2026-11-02 — v1.5 수집 실패 분류 예외

`src/shared/errors/collection.py`를 카탈로그에 더했다. HTTP로 바뀌지 않는 배치 내부 신호라 `AppError` 계층 밖이다.

## 2026-10-13 — v1.4 계정 예외가 "전체 목록"에서 빠져 있던 것을 채웠다

이 문서는 스스로 "예외 클래스 전체 목록"이라고 적는데, 계정 계층의 예외 열 개가 **하나도 없었다.**
파일 배치 그림에도 `account.py`와 `ai_search.py`가 없었다. 문서가 완전하다고 주장하면서 비어
있는 상태는, 읽는 사람이 "여기 없으면 없는 것"으로 판단하기 때문에 더 나쁘다 — 같은 상황에 예외를
새로 만들게 된다(이 문서가 막으려는 바로 그 일이다).

401과 403을 가른 기준도 베이스 표 아래에 적었다. 401은 "다시 로그인하면 될 수 있다"이고 403은
"다시 로그인해도 안 된다"이며, 섞으면 클라이언트가 갱신을 무한히 시도한다.

`IdentityVerificationFailed`가 `errors/` 밖에 있는 이유도 명시했다 — 그 어댑터가 유일한 발생
지점이고 밖에서는 이름으로 참조하지 않는다. 적어 두지 않으면 "규칙을 어긴 자리"로 보인다.

## 2026-10-13 — v1.3 검색 제한 구분

동시 처리·분당·일일·공급자 제한 예외를 등록했다.

## 2026-10-01 — v1.2 AI 검색 로컬 구현 반영

AI 검색 구성과 책임·검증 경로를 현재 구현에 맞추었다.

## 2026-09-20 — v1.1 새 예외 추가 절차에 응답 문서화·재생성 두 단계 추가

§3의 절차가 7단계(이 문서 §2 표에 한 줄 추가)에서 끝나고 있었다. 그대로 따르면 HTTP 경로에서 나는
예외를 추가했을 때 CI에서 처음 막힌다 — 상태코드를 `src/api/responses/<라우터>.py`의 문서화 상수로
노출하는 단계와, 그 결과로 바뀌는 `openapi.json`·`docs/api-reference.md`를 재생성하는 단계가 빠져
있었기 때문이다. 8·9단계로 추가했다.

절차를 실제로 밟아 확인한 결과(가상의 422 예외 하나를 `PATCH /activities/{activity_id}/publish-status`에
붙였다가 원복):

- 예외 클래스만 추가하고 멈추면 어떤 검사도 걸리지 않는다 — 7단계까지는 리뷰로만 보증된다.
- 라우터에 `responses=` dict를 인라인으로 쓰면 `scripts/check_router_schema_separation.py`의
  `responses_doc` 규칙이 그 줄 번호를 지목하며 실패한다(8단계의 근거).
- 문서화 상수로 옮기면 그 검사는 통과하지만, 재생성을 빠뜨리면
  `tests/unit/test_openapi_spec.py`가 실패한다. 재생성하면 `openapi.json`과
  `docs/api-reference.md`가 함께 바뀐다(9단계의 근거).

## 2026-09-18 — v1.0 예외 카탈로그 신설

예외 클래스가 `src/api/errors.py`(계층)와 서비스 파일 4개(도메인 예외 13개), `src/core/services/`
2개 파일(3개)에 흩어져 있어 "지금 어떤 예외가 있는지"를 한눈에 볼 수 있는 곳이 없었다. 예외를
`src/shared/errors/`로 모으면서, 그 목록과 배치 규칙을 이 문서가 소유하게 했다.

**옮긴 예외(정의 위치 → 새 위치, 클래스 이름과 메시지는 그대로):**

| 예외 | 이전 위치 | 새 위치 |
|---|---|---|
| `AppError`/`NotFoundError`/`ValidationError`/`UnprocessableEntityError`/`ConflictError` | `src/api/errors.py` | `src/shared/errors/base.py` |
| `ActivityNotFoundError`/`ActivityNotMergedError`/`InvalidPublishStatusError`/`InvalidCursorError` | `src/api/services/activity_service.py` | `src/shared/errors/activity.py` |
| `RawItemNotFoundError`/`RawItemVersionNotFoundError` | `src/api/services/raw_service.py` | `src/shared/errors/raw.py` |
| `CrawlJobNotFoundError`/`CrawlJobAlreadyRunningError` | `src/api/services/crawl_job_service.py` | `src/shared/errors/crawl_job.py` |
| `SourceConfigNotFoundError`/`InvalidCollectionTypeError`/`InvalidPolicyStatusError`/`PolicyNotApprovedError` | `src/api/services/source_config_service.py` | `src/shared/errors/source_config.py` |
| `UnknownSourceError`/`SourceDisabledError` | `src/core/services/crawl_runner.py` | `src/shared/errors/crawl.py` |
| `RefinementAIError` | `src/core/services/ai_client.py` | `src/shared/errors/refinement.py` |

원래 자리에는 호환용 re-export를 남기지 않았다 — 예외 하나의 import 경로가 둘이면 어느 쪽이
정본인지 읽는 사람마다 달라진다.

**삭제한 예외 — `UnknownCrawlSourceError`**: `src/api/services/crawl_job_service.py`에 있던 이
클래스는 `crawl_runner.UnknownSourceError`와 같은 상황("등록되지 않은 collector source")을
가리키면서도, 예외 계층이 `src/api`에 있어 core가 그것을 상속할 수 없다는 이유만으로 따로
존재했다. 예외 계층이 `src/shared/`로 내려가 `UnknownSourceError`가 직접
`UnprocessableEntityError`를 상속할 수 있게 되면서 존재 이유가 사라져 삭제했다. HTTP 응답은
그대로다 — 상태코드 422, 코드 `UNPROCESSABLE_ENTITY`, detail `unknown collector source: {source}`.

**상태코드가 새로 붙은 예외**: `SourceDisabledError`(409 `CONFLICT`), `RefinementAIError`
(500 `INTERNAL_ERROR`). 둘 다 HTTP 요청 경로에서 발생하지 않으므로(cron 실행/백그라운드 작업/정제
배치) 기존 응답이 바뀌지는 않는다 — 앞으로 HTTP 경로에 노출되더라도 일관된 값을 갖게 미리 정한 것이다.

**메시지 생성 방식이 바뀐 예외**: `InvalidCollectionTypeError`/`InvalidPolicyStatusError`는 허용 값
목록을 직접 import하지 않고 생성자 인자로 받는다 — `src/shared/`가 `src/core/`에 의존하지 않게
하기 위함이며, 호출부가 같은 상수를 넘기므로 메시지 문자열은 이전과 동일하다.
