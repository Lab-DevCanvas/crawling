# `docs/error-handling-and-logging.md` 변경 이력

> 대응 문서: [`../docs/error-handling-and-logging.md`](../docs/error-handling-and-logging.md). 이
> 파일은 로그다 — 현재 API 계약은 대응 문서를 본다.

## 2026-12-30 — v2.18 포스터 교차 검증 작업의 재시도 정책 등록

## 2026-12-30 — v2.17 포스터 재시도 정책

- 포스터 보충 컨테이너의 재시도와 공고별 대기를 구분했다.

## 2026-12-27 — v2.16 오류가 사건과 알림이 되는 길을 그림으로

네 갈래(API, 검색 스트림, 배치, 그 밖의 알림)가 글로만 적혀 있어 어느 오류가 Sentry에 남지 않는지 읽기
어려웠다. 동작은 그대로다.

## 2026-12-22 — v2.14 모든 알림에 찾아갈 자리

Airflow·n8n·저장소 주소 링크가 마케팅 회차 보고에만 붙고, 배포 실패·서버 검증·기계 감시·작업 죽음
알림에는 없었다. 링크를 보내는 길목(`notify`)에서 붙이도록 바꿔 모든 알림이 같은 자리를 단다. 작업이
죽은 알림에는 그 회차의 Airflow 화면 주소를 따로 싣는다. 세 값을 Infisical prod에 넣었다(지금 IP
그대로 — 고정 IP로 바꾸지 않기로 했다).

## 2026-12-22 — v2.13 공개 캐시 갱신 재시도

색인 검증 뒤 실행하는 갱신 작업의 재시도와 제한 시간을 기록했다.

## 2026-12-21 — v2.12 응답 없는 컨테이너의 복구와 Sentry의 배포 커밋

복구 표에 "살아 있는데 멈춤"이 없었다. Sentry 사건에는 배포 커밋을 더해 어느 배포에서 생긴 오류인지 가른다.

## 2026-12-18 — v2.11 요청 주소를 로그에 남기지 않는다

요청 로그가 공공 API의 인증키가 든 주소를 작업 로그에 남기고 있었다. HTTP 클라이언트의 로그 수준을
경고로 올리고, 상한에 걸린 수집이 실행 위치를 남기는 자리를 적었다.

## 2026-12-17 — v2.10 예상하지 못한 오류를 Sentry에도 남긴다

알림은 사건마다 한 통이라 같은 오류가 몇 번째인지 모아 보지 못한다. 남기는 함수를 하나로 두고, 무엇을
보내지 않는지와 예외 메시지를 빼는 이유를 적었다.

## 2026-12-17 — v2.9 재시도 정책 표의 작업 변경

`auto_repair`의 `deploy_and_verify`를 제거하고 `publish_marketing`의 `confirm`을 추가했다. 검사기가
`@task.sensor`로 선언한 작업도 읽게 했다. 읽지 못하면 그 작업의 재시도 정책이 검사에서 제외된다.

## 2026-12-17 — v2.8 수집 품질 판정 작업의 재시도 정책

`collect_sources`의 `verify_quality`를 표에 추가했다. 기록된 요약으로 판정하므로 재시도하지 않는다.

## 2026-12-12 — v2.7 자동 수정 DAG의 재시도 정책 네 줄

작업 넷 모두 재시도 0이다. 재진입 횟수는 `budget.MAX_ATTEMPTS`가 소유하므로 오케스트레이터가 또 세면 한 고장에 설계보다 많이 들어가고 상한이 뜻을 잃는다.

## 2026-12-12 — v2.6 디스크를 지키는 쪽으로 보관 정책을 다시 두었다

**기계 로그 보관을 1개월·500MB에서 14일·200MB로 줄이고, syslog로 넘기기를 끊었다.**

원인이 기간이 아니라 **사본의 수**였다. journald가 받은 줄을 syslog로도 넘기고 있어서
`/var/log/syslog`와 `/var/log/user.log`가 상한 **밖에서** 따로 310MB까지 자랐다 — 같은
내용 두 벌 중 둘째에는 아무 상한도 없었다. 넘기기를 끊으면 둘째가 생기지 않고, 사람이
로그를 읽는 길은 문서 전부가 `journalctl`이므로 읽는 쪽은 달라지지 않는다.

남은 한 벌의 상한을 내린 이유: 10GB 기계에서 이미지 하나가 3GB를 넘으므로 로그에 500MB를
내주면 평시 여유가 1GB대고, 그 폭에서는 배포 한 번이 디스크를 채운다.

같은 값을 다른 글자로 적고 있던 세 자리를 함께 맞췄다(`containers.py`의 설명, `setup_n8n.sh`의
근거, `mongodb-schema.md`의 대조). `deploy/observability.toml`을 고쳐 생성 문서를 다시 썼다.

## 2026-12-11 — v2.5 알림이 두 번 가던 것과 등급·요약

같은 고장이 알림으로 **두 번** 갔다. 판정하는 작업은 알리고 나서 실패로 올리는데(먼저
올리면 알림이 나가지 않는다), 그 올림이 `on_failure_callback`을 깨워 두 번째 알림을 보냈다.
두 번보다 나쁜 것은 두 번째 글이 **사실과 다르다**는 점이다 — "판정까지 가지 못했다"고
적는데 방금 판정이 돌아 첫 알림을 보냈다. 표식을 예외의 **종류**로 뒀다(`AlreadyReported`).

함께: 커넥션이 죽은 것은 서버 결함과 가르고(503 + Retry-After, 하루 한 번 요약), 알림에는
해석하는 산문을 쓰지 않고 서버가 보낸 등급·코드를 데이터로 앞에 붙인다.

## 2026-12-09 — 서버 검증의 거짓 경보와 **이유 없는 알림** 둘을 고쳤다

하루 한 번 도는 서버 검증이 빨개졌는데, 열린 이슈에는 이유가 한 줄도 없었다. 둘이 겹쳤다.

**하나 — 거짓 경보.** 배포된 리비전을 기계에서 읽는 단계가 `gcloud compute ssh`의 출력을
공백만 지워 받고 있었다. 러너에 ssh 열쇠가 없는 회차에는 gcloud가 ssh-keygen을 돌리고 그
수다를 표준출력으로 쏟는데, 공백을 지우니 그것이 리비전 글자에 들러붙었다. 그래서 멀쩡한
리비전이 "이 저장소에 없다"로 읽혀 **손으로 올린 코드가 돌고 있다**는 경보가 됐다. 지금은
표시(`deployed-revision=`)를 붙여 원격 명령의 출력만 골라내고, 빈 값이면 그 사실을 말하고
멈춘다 — 빈 값을 비교에 넘기면 판정이 뜻을 잃는다.

**둘 — 이유가 알림에 닿지 않았다.** 이슈가 싣는 글은 `verification.log`에서 오는데, 검증
단계에 닿기 전에 멈춘 회차에는 그 파일이 없다. 그러면 보고 단계의 `grep`·`tail`이 실패하고,
여는 표시만 쓰인 채 닫는 표시가 빠져 단계 자체가 깨졌다("Matching delimiter not found").
결과는 **이유가 하나도 실리지 않은 이슈**였다. 지금은 멈추는 자리마다 이유를 그 파일에도
적고(`tee -a`), 파일이 없는 회차에도 보고가 깨지지 않는다.

**셋째 — 얕은 복제.** 수다를 걷어내자 글자는 깨끗해졌지만 판정은 그대로 실패했다:
`actions/checkout`의 기본값은 깊이 1이라 러너의 저장소에는 **끝 커밋 하나뿐**이다. 배포된
리비전은 보통 main의 끝이 아니므로(오케스트레이터는 코드가 바뀐 회차에만 교체된다)
`git cat-file`이 "없는 커밋"이라 답하고, 그것이 "손으로 올린 코드가 돌고 있다"로 읽혔다.
뒤처진 커밋 수를 세는 `git rev-list --count`도 같은 역사를 필요로 한다. `fetch-depth: 0`으로
고쳤고, `tests/unit/test_server_verify_reasons.py`가 그 깊이를 붙들어 둔다 — 되돌리면 판정이
**조용히** 뒤집히는 자리다.

**세 고장이 겹친 값**: 이 단계는 #46에서 들어온 뒤 **한 번도 성공하지 못했다.** 러너는 회차마다
새로 뜨므로 ssh 열쇠가 늘 없고, 따라서 keygen 수다도 늘 나왔다. 그리고 이 단계가 실제 검증보다
앞에 있으므로, 그 사이 **진짜 검증은 매 회차 건너뛰어졌다** — 빨간불은 났지만 아무도 무엇이
깨졌는지 알 수 없었고, 검증은 사실상 돌지 않고 있었다. 알림에 이유가 없으면 고장이 **둘로
늘어난다**는 것이 이 사고의 교훈이다.

`tests/unit/test_server_verify_reasons.py`가 이 규칙을 코드로 지킨다 — 멈추는 자리의 수보다
이유를 남기는 자리가 적으면 실패한다. 알림이 비는 것은 규칙을 글로만 적어 둔 결과였다.
## 2026-12-09 — v2.3 그림자 모드 — 수정안까지 받아 보는 법

`scripts/propose_incident_fix.py`가 같은 역추적으로 수정안(diff)까지 만들고, 그 안이 건드려도 되는
것만 건드렸는지 판정해 파일로 남긴다. **적용하지 않는다** — 고치지도 머지하지도 배포하지도 않는다.

종료 코드로 셋을 가른 이유: "만들었다"·"만들지 못했다"·"만들었지만 버렸다"는 손 쓸 곳이 서로
다르다. 하나로 묶으면 그 구별을 출력 글자에서 다시 읽어야 한다.

키(`SELFHEAL_MODEL_API_KEY`)가 없으면 꺼져 있다고 말하고 3으로 끝난다 — 조용히 성공하면 꺼진 것을
아무도 모른다. 마케팅 발행과 같은 규칙이다: **키가 들어오면 켜진다.**

## 2026-12-09 — v2.2 알림을 받았을 때 어디부터 볼지, 그리고 되돌아온 고장

두 절이 들어왔다.

**알림을 받았을 때.** 역추적 첨부를 `scripts/triage_incident.py`에 넘기면 손댈 파일·검색어·번진
범위·돌릴 시험이 나온다. 이 문서가 그 사용법을 소유하는 이유: 알림을 받은 사람이 **다음에 무엇을
하는가**가 이 문서의 주제이고, 그 도구를 만든 배경(자동 수정 루프)은 설계안의 주제다. 같은 사실을
두 곳에 적지 않으려고 사용법만 여기 둔다.

그 절은 "이 선발을 믿고 전체 회귀를 건너뛰지 않는다"로 끝난다. 문자열로 불러오는 자리는 import로
보이지 않아 선발이 놓치고, 놓친 것을 잡는 자리가 전체 회귀다.

**재시도 표에 한 줄.** `daily_digest.recurring`(되돌아온 고장을 보내는 작업)이 재시도 1회·5분으로
들어왔다. 바깥에 한 번 말을 거는 일이고 다시 해도 비용이 거의 들지 않는다 — 기존 두 줄과 같은
근거다. 표는 코드에서 뽑아 대조하므로 이 줄이 빠지면 `check_retry_policy`가 잡는다.

## 2026-12-08 — v2.1 상세를 두 종류로 가른다

"항목은 상세까지 받았을 때만 저장한다"는 규칙은 상세가 **항목을 완성하는** 경우를 전제로 쓰였다.
사람인에 원문 주소를 더하면서 그 전제가 맞지 않는 경우가 처음 생겼다 — 달력만으로 공고가
성립하고, 상세는 주소 하나를 덧붙인다.

그 규칙을 그대로 적용하면 **주소를 얻으려는 요청이 실패했다는 이유로 공고를 버린다.** 그리고
사람인 달력은 그 날짜에만 그 공고를 싣기 때문에, 한 회차에서 뺀 공고는 다음 날 어디에도 없다 —
더 얻으려다 본체를 잃는다.

그래서 예외를 두는 대신 **규칙을 둘로 갈랐다.** 수집기가 `detail_completes_item`으로 어느 쪽인지
선언하고, 선언과 시험의 표가 어긋나면 `tests/unit/test_detail_atomicity.py`가 실패한다. 두 종류
모두 실패를 기록하는 것은 공통이다 — 조용히 비는 것과 못 받은 것을 가를 수 없으면 뒤늦게 채우는
회차가 대상을 못 고른다.

## 2026-12-08 — v2.0 재시도 정책이 글로만 있던 자리를 메운다

이 저장소의 오케스트레이터 작업은 거의 전부 재시도가 0이다. 그것은 고른 정책이었는데 **어느
문서에도 적혀 있지 않았고**, 설계안에는 반대로 읽히는 줄("실패 시 자동 재시도")이 기대 효과로
남아 있었다. 그 상태로는 다음 사람이 "일시적 오류인데 왜 재시도가 없지?"라며 값을 올리고, 색인
쪽 저장소 백오프와 이중으로 세어져 **공고가 설계보다 빨리 '포기'로 가는데 화면은 초록인** 상태를
만든다.

정책을 이 문서가 소유하게 했다 — 왜 0인지, 무엇이 재시도되는지(바깥에 한 번 말을 거는 둘뿐),
종료 코드 137·124를 재시도하지 않는 이유, 재시도가 있으면 간격을 적는 이유, 컨테이너를 띄우는
작업에 상한을 두는 이유. 그리고 **DAG×작업별 현재 값 표**를 두고 `scripts/check_retry_policy.py`가
`dags/`와 대조하게 했다 — 값을 바꾸는 사람은 표를 같이 고치지 않으면 통과하지 못한다. 세 규칙
전부 결함을 주입해 무는 것을 확인했다.

보관 표에 **n8n 실행 기록 줄**을 더했다. n8n의 기본 실행 상한이 무제한이고 기록 정리도 꺼져
있었는데, 지금은 워크플로가 0개라 피해가 0이다 — 그래서 가장 위험하다. 값을 워크플로가 생기기
전에 심고(`scripts/setup_n8n.sh`), 보관 기간은 이 문서의 1개월과 **같은 숫자**를 쓴다.

멈춤·크래시에서 돌아오는 경로도 표로 적었다. 컨테이너 재시작 정책과 재부팅 복귀는 구현되어
실제로 돌고 있었으나 **어느 운영 문서에도 없었다** — 지우면 다음 재부팅까지 아무것도 빨개지지
않는 자리였다.

## 2026-11-22 — v1.9 로깅 구성이 사는 자리

`configure_logging()`이 `src/api/logging_setup.py`에서
`src/shared/observability/logging_setup.py`로 옮겨졌다. 같은 모양을 쓰는 프로세스가 API 서버만이
아니라 배치 컨테이너(수집·색인·검색 동기화·하루 요약)도 포함되는데, 고르는 자리가 `src/api/`
안에 있어 배치 진입점이 그것을 부를 수 없었다 — 그 줄들에는 추적 식별자도 없고 JSON도 아니어서
알림이 들고 온 글자로 그 기계의 로그를 거를 수 없었다. §2-3의 발췌 경로와 부르는 자리 설명을
그 사실에 맞췄다.
## 2026-11-02 — v1.7 항목 원자 저장과 실패 분류, 비밀값 제거

상세 실패를 삼키고 목록 값만 저장하던 규칙을 뒤집었다. 복지로는 하루 첫 회차만 상세가 저장되고 다음 회차가 summary를 null로 덮었고, 링커리어 파서 고장은 경고만 남아 드러나지 않았다. 재시도를 실패 종류로 나누고, HTTP 예외 문구를 통해 서비스 키가 로그에 평문으로 남던 경로를 막았다. 배치의 MongoDB 재시도 단계를 적었다.

## 2026-11-02 — v1.6 실행 로그 보관 정책 신설

기준이 없어 Airflow 작업 로그와 컨테이너 로그가 계속 쌓이고, 컨테이너 교체 때 OOM 전후 로그가 사라졌다.
소유자 결정으로 1개월로 정했고, 평문 서비스 키가 수집 로그에 4,419줄 남은 사고에 따라 비밀값 규칙의
검사 자리를 명시했다.

## 2026-10-01 — v1.5 AI 검색 로그 제한

사용자 질문과 공고 원문을 로그에 남기지 않도록 검색 실패 로그와 MongoDB 드라이버 로그 수준을 정리했다.

## 2026-09-20 — v1.4 비밀값 주입 경로 서술 정정

로그 마스킹 절이 민감값을 "`.env`/특정 외부 비밀관리 도구에서 주입한다"고 적고 있었으나, 그
도구의 배선은 저장소에 없다. 실제 주입 경로(로컬 `.env`, 배포 서버는 컨테이너 환경변수)로
고쳤다 — 이 사실의 단일 출처는 `docs/secrets-and-config.md`다.

## 2026-09-19 — v1.3 존재하지 않는 코드 발췌 제거 · 실패 격리 소유권 정리

- §1의 "`scripts/run_collectors.py` 발췌" 코드 블록을 지웠다. 그 블록은 실제 파일에 없는
  `_build_collectors()`를 호출하고 `failures`를 list로 다뤘으나, 실제 실패 격리는
  `src/core/services/collection/crawl_runner.py`의 `run_all()`에 있고 `failures`는 dict다.
- 소스 단위 실패 격리라는 사실의 소유를 `collector-integration.md` §3-1(세 층 실패 표)로 넘기고
  여기서는 원칙과 링크만 남겼다 — 같은 사실을 두 문서가 각각 서술해 서로 어긋나 있었다.
- §3 요약 표의 `scripts/run_collectors.py` 행을 "전체 소스 일괄 수집"으로 고쳐 실제 예외를 잡는
  주체가 `run_all()`임을 드러냈다.
- `CrawlJobService.execute_job()` 발췌를 실제 파일의 본문 그대로로 교체했다(이전에는 삼항
  연산자로 손으로 압축한 의사코드였다).

## 2026-09-19 — v1.2 규칙의 "예외" 제거, 잘못된 함수명 정정, Problem Details 소유권 정리

- §2-2-1이 `CrawlJobService.execute_job()`을 "예외를 삼키지 않는다" 원칙의 **의도적 예외**로
  서술하던 것을 없앴다. 규칙 자체를 정확하게 고쳐 쓰는 방향을 택했다 — "예외를 삼키지 않는다"는
  "항상 위로 다시 던진다"가 아니라 "예외는 반드시 호출자가 읽을 수 있는 경로 하나로 전달된다"는
  뜻이고, 백그라운드 실행은 그 경로가 HTTP 응답이 아니라 작업 문서일 뿐이다. 코드는 그대로이고
  규칙 서술만 바뀌었다.
- §2-2 코드 발췌의 `_correlation_id(request)`가 실제로 존재하지 않는 이름이었다 —
  `src/api/errors/handlers.py`의 실제 호출인 `get_correlation_id(request)`로 고쳤다.
- 같은 발췌에 딸려 있던 `main.py` 등록 코드 블록이 핸들러 2개만 보여줘 §2-1의 3개 서술과 어긋나
  보이던 것을 삭제했다(§2-1에 정확한 3줄이 이미 있다).
- §2-1의 "필드 설계 결정" 6개 항목을 삭제했다. 필드별 의미는 `src/api/schemas/errors.py`의
  `ProblemDetail` 필드 설명이(그대로 `openapi.json`에 실린다), 각 결정의 근거는
  `src/api/errors/problem_details.py`·`handlers.py`의 docstring이 소유하고, 이 문서는 그 값이 어디서
  생기는지(상관관계 ID 생성·전파 경로)만 갖는다.
- §1이 `coding-standards.md` §4·§5를 "승계한다"고 서술하던 것을 지우고, 이 문서가 collector 계층
  에러·로깅 규칙의 단일 진실임을 명시했다.
- §3 요약 표 아래에 표 헤더 없이 떠 있던 정제 배치 행을 표 안으로 합치고, 빠져 있던
  `validation_error_handler` 행을 추가했다.
- §2-3의 `configure_logging()` 발췌에 실제 코드에 있으나 문서에 없던 `uvicorn.error` 로거 레벨 동기화
  줄과 그 이유를 추가했다.
- 정보 노출 방지 서술에 붙어 있던 "이번 리팩터 전과 동일하게 유지했다"는 변경 서사를 삭제했다.
## 2026-09-18 — `AppError` 계층 + 중앙 예외 핸들러 도입(RFC 9457 Problem Details), 라우터의 `try/except → HTTPException` 상용구 제거

**의도적인 아키텍처 변경이다 — 버그 수정이 아니다.** 라우터마다 반복되던
`try/except DomainError: raise HTTPException(...)` 상용구를 없애고, 도메인 예외가 스스로 HTTP
상태코드·에러코드·메시지를 갖게 하는 중앙 에러 처리 구조로 바꿨다. 외부 알림(Sentry/Discord)이나
분산 트레이싱 헤더 전파는 이 저장소에 필요한 인프라가 아니라 포함하지 않았다.

**변경 전**: 서비스가 bare `Exception` 서브클래스(`ActivityNotFoundError` 등)를 던지고, 각 라우터
함수가 `try/except DomainError: raise HTTPException(status_code=..., detail=...)`을 반복했다. 에러
응답은 `{"detail": "..."}` 하나였다.

**변경 후**:
- `src/api/errors.py`에 `AppError`(공통 베이스) + `NotFoundError`(404)/`ValidationError`(400)/
  `UnprocessableEntityError`(422)/`ConflictError`(409) 4개 구체 서브클래스를 신설했다. 기존
  도메인 예외 전부(`ActivityNotFoundError`/`ActivityNotMergedError`/`InvalidPublishStatusError`/
  `InvalidCursorError`/`RawItemNotFoundError`/`CrawlJobNotFoundError`/
  `CrawlJobAlreadyRunningError`/`SourceConfigNotFoundError`/`InvalidCollectionTypeError`/
  `InvalidPolicyStatusError`/`PolicyNotApprovedError`)를 이 중 하나를 상속하도록 옮겼다 — 클래스
  이름과 서비스 쪽 호출부(`raise XxxError(...)`)는 그대로 두고, 부모 클래스와 그 클래스가 들고
  있는 데이터(http_status/code/detail)만 바꿨다.
- 예외: `src/common/crawl_runner.py`의 `UnknownSourceError`는 `AppError`를 상속하지 않는다 —
  `src/common/`은 `scripts/run_collectors.py`가 API 서버 없이 단독 실행하는 공유 모듈이라
  `src/api`를 몰라야 하기 때문이다(`docs/layer-responsibilities.md`). 대신
  `CrawlJobService.create_job()`(API 계층)이 같은 상황에서 API 전용 `UnknownCrawlSourceError
  (UnprocessableEntityError)`를 새로 정의해 던진다 — 이 부분만 클래스 이름이 실제로 바뀌었다
  (`tests/unit/test_crawl_job_service.py`의 `test_create_job_rejects_unknown_source`도 함께 갱신).
- 6개 라우터(`activities.py`/`raw.py`/`crawl_jobs.py`/`source_configs.py`) 전체에서
  `try/except DomainError: raise HTTPException(...)` 블록을 제거했다 — 라우터는 서비스를 호출하고
  `AppError` 서브클래스를 그대로 전파시킨다. 안 쓰게 된 `HTTPException` import도 함께 제거했다.
- `main.py`에 `app.add_exception_handler(AppError, app_error_handler)`를 (기존 `Exception` 핸들러와
  별개로) 등록했다. Starlette가 예외 타입의 MRO를 따라가므로 서브클래스를 일일이 등록할 필요가
  없다.
- 응답 포맷을 RFC 9457 "Problem Details for HTTP APIs"로 통일했다
  (`Content-Type: application/problem+json`): `{type, title, status, detail, instance, code,
  correlationId}`. `type`은 이 저장소에 공개 문서 도메인이 없어 RFC 기본값 `"about:blank"`를 쓰고,
  `correlationId`는 신설한 `src/api/core/correlation.py`의 `CorrelationIdMiddleware`가 요청마다
  `uuid4()`를 생성해 채운다(이 저장소 최초의 요청 상관관계 ID 메커니즘 — 헤더 전파 등 분산
  트레이싱 인프라는 만들지 않았다, 서비스가 하나뿐이라 필요 없음).
- 처리되지 않은 500(`unhandled_exception_handler`)도 같은 Problem Details 포맷으로 응답하도록
  바꿨다 — `detail`은 여전히 "internal server error" 고정(정보 노출 방지 원칙 유지), 실제 예외는
  `logger.exception`(correlationId 포함)에만 남는다.
- `src/api/schemas/errors.py`의 `ErrorDetail` 모델을 위 Problem Details 모양으로 다시 정의했다
  (클래스 이름은 유지 — 각 라우터의 `responses={...}`가 이 이름으로 참조 중이라 이름을 바꾸면
  변경 범위가 불필요하게 커진다). `openapi.json`/`docs/api-reference.md`를 재생성했다.
- `CrawlJobService.execute_job()`의 백그라운드 실행 예외 흡수(§2-2-1)는 이번 변경과 무관하게
  그대로 남겨뒀다 — 백그라운드 태스크는 애초에 HTTP 응답을 만들 수 없어 AppError 전파 대상이
  아니다.

**호환성(Breaking Change) — 이 API를 소비하는 쪽에 영향**: 이전에는 모든 에러 응답이
`{"detail": "..."}` 하나였다. `detail` 필드 자체는 그대로 남아 있어 이것만 읽던 소비자는 영향이
없지만, `Content-Type`이 `application/json`에서 `application/problem+json`으로 바뀌었고 바디에
`type`/`title`/`status`/`instance`/`code`/`correlationId`가 새로 추가됐다 — `Content-Type`을 엄격히
검사하거나 바디를 정확히 `{"detail": ...}` 모양으로만 파싱하던 클라이언트는 깨질 수 있다.
`sdk/`(FE SDK 코드젠)는 이번 작업 범위에서 제외했다 — 갱신된 `openapi.json`을 기준으로 후속
작업에서 별도로 처리한다.

**검증**: `pytest -q`(리팩터 전 397 passed 기준, 이번 변경 후에도 397 passed — 기존 테스트는
"detail" in res.json()나 status_code만 확인해서 대부분 그대로 통과했고, `create_job()`의 예외
클래스 변경 하나만 테스트 갱신이 필요했다)/`mypy src/`(리팩터 전 95 files, 이번에
`src/api/core/correlation.py`가 추가돼 96 files — 둘 다 clean).

## 2026-09-18 — 독립 리뷰 지적사항 4건 후속 조치(폴리시 패스, non-blocking)

바로 위 §의 `AppError`/Problem Details 리팩터가 `main`에 머지된 직후 독립 리뷰에서 나온 4건의
"non-blocking" 지적사항을 이번에 한 번에 처리했다 — 새 기능 추가가 아니라 그 리팩터 자체의 마감
작업이다.

1. **`ErrorDetail` → `ProblemDetail` 이름 변경**: 이전 §에서 "변경 범위가 커진다"는 이유로 클래스
   이름을 그대로 뒀었는데, 이 모델이 이제 `{detail: str}` 하나가 아니라 RFC 9457 Problem Details
   객체 전체(`type`/`title`/`status`/`detail`/`instance`/`code`/`correlationId`/`details`)를
   나타내므로 `ErrorDetail`이라는 이름이 실제 모양을 더 이상 정확히 설명하지 못한다는 지적을
   반영했다. `src/api/schemas/errors.py`의 클래스 정의와, 이를 `responses={...}`에서 참조하는 4개
   라우터(`activities.py`/`raw.py`/`crawl_jobs.py`/`source_configs.py`) 전체, 관련 docstring/주석/
   테스트 주석/`docs/mongodb-schema.md`·`docs/error-handling-and-logging.md`의 참조를 모두
   `ProblemDetail`로 바꿨다. `openapi.json`/`docs/api-reference.md`를 재생성했다(스키마 이름이
   `ErrorDetail`→`ProblemDetail`로 바뀜). `sdk/.openapi-snapshot.json`(FE SDK 스냅샷)은 원래
   리팩터와 동일하게 이번에도 범위 밖으로 남겨뒀다 — 별도 파이프라인이 관리한다.
   `tests/unit/test_openapi_spec.py`는 스키마 이름을 하드코딩하지 않고 `openapi.json`과의 드리프트만
   비교하므로 별도 수정이 필요 없었다.
2. **`X-Correlation-Id` 응답 헤더 추가**: 그동안 `correlationId`가 JSON 바디에만 있어 인프라/모니터링
   도구가 바디를 파싱해야만 상관관계 ID를 읽을 수 있었다. `src/api/errors.py`의 `_problem_response()`
   한 곳에서 `response.headers["X-Correlation-Id"] = correlation_id`를 세팅하도록 해
   `app_error_handler`/`unhandled_exception_handler`/`validation_error_handler`(아래 4번) 전부가
   자동으로 헤더를 갖게 했다. `tests/api/test_error_handling.py`에 도메인 4xx(`test_domain_4xx_has_
   correlation_id_header`)와 처리되지 않은 500(`test_unhandled_500_has_correlation_id_header`) 양쪽에
   대한 헤더 존재 테스트를 새로 추가했다 — 500 케이스는 Starlette `ServerErrorMiddleware`가 핸들러
   호출 후에도 항상 예외를 다시 raise하므로(자체 주석: "테스트 클라이언트가 원하면 다시 raise할 수
   있게"), 기본 `client` fixture 대신 `TestClient(app, raise_server_exceptions=False)`를 그 테스트
   안에서만 별도로 썼다.
3. **AppError 중앙화 과정에서 뭉개진 구체적 메시지 2건 복원**:
   - `CrawlJobAlreadyRunningError.detail`(`src/api/services/crawl_job_service.py`) — git history상
     `main` 리팩터(b38f9af) 이전 커밋(9069544)의 라우터 `HTTPException`은
     `f"이미 진행 중인 job이 있음(job_id={e.existing_job_id}) — 완료 후 다시 시도하라"`라는 실행
     가능한 안내를 포함했는데, 예외 클래스로 옮기는 과정에서 "완료 후 다시 시도하라" 문장이
     빠졌다(`f"'{source}'에 이미 진행 중인 job이 있음: {existing_job_id}"`로 축약됨). 문장을 그대로
     복원했다. `tests/api/test_crawl_jobs.py::test_trigger_duplicate_source_returns_409`에 그 문구가
     응답 `detail`에 있는지 확인하는 assertion을 추가했다.
   - `RawItemNotFoundError`(`src/api/services/raw_service.py`) — git history상 `main` 리팩터
     이전 커밋(16ffd2c)의 `restore_raw_item_version` 라우터는 `RawItemNotFoundError` 하나를
     "raw item or version not found"라는 문구로 감싸 최소한으로나마 "항목 자체가 없음"과 "항목은
     있지만 그 버전이 없음"이 둘 다 있을 수 있음을 알렸는데, 라우터의 `try/except`가 사라지면서 그
     문구도 함께 사라지고 `RawItemNotFoundError`의 고정 메시지("raw item not found: {native_id}")만
     남았다. `src/common/repositories/raw_repository.py`에 `has_version(native_id, version) -> bool`
     조회 메서드를 추가하고, `RawService.restore_version()`이 이제 (1) `find_by_native_id()`로
     항목 존재를 먼저 확인해 없으면 `RawItemNotFoundError`, (2) 있으면 `has_version()`으로 그
     버전이 이력에 있는지 확인해 없으면 새로 만든 `RawItemVersionNotFoundError`(detail에 native_id+
     version 명시, `details`에도 구조화된 필드 포함)를 던지도록 2단계 존재 확인으로 바꿨다. 두
     경우 모두 여전히 404지만 `detail`/`code`가 달라 클라이언트가 원인을 구분할 수 있다.
     `tests/api/test_raw.py`에 두 케이스를 구분하는 테스트
     (`test_restore_raw_item_version_missing_returns_404` 갱신, `test_restore_raw_item_missing_
     native_id_returns_404` 신설)를 추가했다.
4. **FastAPI 자체 pydantic 검증 실패(`RequestValidationError`)도 Problem Details로 통일**: 이전
   §의 리팩터 당시 알려진 갭으로 명시됐던 부분(`ProblemDetail`—구 `ErrorDetail`—독스트링, 각
   라우터의 422 `responses=` 설명)을 해소했다. `src/api/errors.py`에 `validation_error_handler`를
   추가하고 `main.py`에 `app.add_exception_handler(RequestValidationError, validation_error_handler)`
   로 등록했다(FastAPI 기본 핸들러를 덮어씀). 응답 모양: `type: "about:blank"`, `status: 422`,
   `code: "REQUEST_VALIDATION_FAILED"`(기존 도메인 400 `ValidationError`가 이미 쓰는
   `"VALIDATION_FAILED"`와 값을 공유하면 머신 소비자가 `code`만으로 상태코드를 구분할 수 없게
   되므로 별도 코드를 새로 뒀다), `detail`: FastAPI 에러 목록을 `loc: msg` 형태로 요약한 사람이
   읽는 문자열, `details.errors`: FastAPI가 만든 구조화된 에러 목록(`jsonable_encoder`로 직렬화,
   loc/msg/type 그대로 보존 — 정보 손실 없음), `X-Correlation-Id` 헤더 포함(위 2번과 동일 메커니즘,
   `_problem_response()` 공용). `tests/api/test_error_handling.py::test_request_validation_error_
   returns_problem_detail_shape`가 `POST /crawl-jobs`에 `{"source": 123}`(타입 불일치)를 보내
   새 모양을 검증한다. 이 경로를 실제로 쓰는 기존 테스트(`test_trigger_unknown_source_returns_422`
   등)는 상태코드만 확인했으므로 갱신이 필요 없었다 — 바디 모양을 하드코딩해 검사하던 테스트는
   저장소 안에 없었다(검색 확인 완료).

**검증**: `pytest -q`(이번 작업 시작 시점 기준 397 passed 재확인, 4개 신규 테스트 추가 후 401
passed)/`mypy src/`(96 files, clean, 새 파일 추가 없음 — 기존 파일만 수정). `openapi.json`/
`docs/api-reference.md`를 스키마 이름 변경(`ErrorDetail`→`ProblemDetail`) 반영해 재생성했다.

**호환성(Breaking Change) — 이 API를 소비하는 쪽에 영향**: (a) OpenAPI 컴포넌트 스키마 이름이
`ErrorDetail`→`ProblemDetail`로 바뀌었다 — 이 이름으로 코드젠하는 클라이언트(FE SDK 등)는 재생성이
필요하다(응답 바디 모양 자체는 그대로라 런타임 동작에는 영향 없음). (b) `POST /crawl-jobs`처럼
요청 바디 pydantic 검증에 실패하는 모든 엔드포인트의 422 응답이 FastAPI 기본 모양
(`{"detail": [{"loc":..., "msg":..., "type":...}]}`, `Content-Type: application/json`)에서 Problem
Details 모양(`Content-Type: application/problem+json`, `detail`이 문자열, 원래 목록은
`details.errors`로 이동)으로 바뀌었다 — 이 422 응답의 `detail`이 배열이라고 가정하고 파싱하던
클라이언트는 깨진다.

## 2026-09-18 — 경로 표기 갱신 (src/common/{dto,repositories,refinement,generated} 재배치)

`src/common/dto/`·`repositories/`·`refinement/`·`generated/`를
`src/core/{types/persistence,services,ports}/`·`src/infra/repositories/`·
`src/shared/generated/`로 재배치하는 대규모 아키텍처 리팩터(상세 이력은 `logs/migration.md` 같은
날짜 절, 설계 근거는 신규 `docs/architecture.md` 참고)의 일환으로 이 문서의 경로 참조를 전부
갱신했다 — 여기서 서술하는 동작 자체는 바뀌지 않았다(순수 경로 이동).

## 2026-09-18 — 예시 코드의 라우터 내부 이름 갱신

`src/api/routers/activities.py`의 응답 변환 함수와 `responses=` 상수가 `src/api/presenters/`·
`src/api/responses/`로 옮겨져(`logs/layer-responsibilities.md` 같은 날짜 항목), 본문 예시 코드의
`_NOT_FOUND_RESPONSE`/`_to_read_model()`을 `NOT_FOUND_RESPONSE`/`to_activity_read()`로 고쳤다. 에러
처리 계약 자체는 변경 없음.

## 2026-09-18 — 계층 경계 예외 설명의 위치 갱신 (잔여 `src/common/` 해체)

"`src/common/`의 예외는 `AppError`를 상속하지 않는다" 단락을 `src/core/services/` 기준으로 고쳐 썼다 —
`crawl_runner.py`가 `src/core/services/`로 옮겨졌기 때문(상세는 `logs/migration.md` 같은 날짜 절).
규칙 자체(`UnknownSourceError`는 bare `Exception`, API 계층은 `UnknownCrawlSourceError`를 별도 정의)는
그대로다.

## 2026-09-18 — v1.1 예외 계층을 `src/shared/errors/`로 분리, 이 문서는 "처리 규칙"만 남김

예외 계층(`AppError` + 4개 구체 서브클래스)이 `fastapi`를 import하는 `src/api/errors.py`에 있어,
API 서버 없이 실행되는 `src/core/`·`scripts/`가 예외만 쓰려 해도 FastAPI에 묶였다. 계층 전체를
순수 파이썬 패키지 `src/shared/errors/`로 옮기고, 서비스·실행 모듈에 흩어져 있던 도메인 예외
정의도 전부 그쪽으로 모았다(상세는 `logs/exceptions.md`).

이 문서에서는 다음을 뺐다 — 새 `docs/exceptions.md`가 소유한다:

- `AppError`/`NotFoundError`/`ValidationError`/`UnprocessableEntityError`/`ConflictError` 클래스
  정의 코드 블록과 파일 위치
- "새 도메인 예외를 추가할 때" 절차
- "`src/core/services/`의 예외는 `AppError`를 상속하지 않는다"는 계층 경계 단락 — 예외 계층이
  `src/shared/`로 내려가면서 그 제약 자체가 사라졌다(`UnknownSourceError`/`SourceDisabledError`/
  `RefinementAIError`가 이제 `AppError`를 상속한다).

남긴 것은 "예외가 어떻게 응답/로그가 되는가"다: 핸들러 등록, Problem Details 필드 설계 근거,
correlationId, 백그라운드 실행의 의도적 예외 흡수, 로깅 규칙, 계층별 요약 표.

경로 참조도 갱신했다 — `src/api/errors.py`가 `src/api/errors/problem_details.py`(응답 조립) +
`src/api/errors/handlers.py`(핸들러)로 나뉘었다. 이전 리팩터 당시의 호환성 주의(Breaking Change)
서술은 본문에서 지웠다 — 같은 내용이 이 로그의 2026-09-18 첫 절에 이미 있다.

