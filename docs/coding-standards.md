# 코드 작성 규격 (TACO)

> 버전: 2.6 · 최종 갱신: 2026-12-25
> 역할/범위: 어느 계층에서 코드를 짜든 공통으로 적용되는 기본 규칙 — 네이밍, docstring, 의존성
> 관리, 환경변수 사용 — 을 정의한다. 목적: 에이전트나 세션이 바뀌어도 코드 패턴이 제각각이 되지
> 않게 하기 위함이다. 주제별로 더 깊이 들어간 규칙은 각 전담 문서가 단일 진실이고, 이 문서는
> 그쪽으로 링크만 한다(§2~5).
>
> 원칙: **확장성·유지보수(공통 인터페이스로 재사용 가능한 구조)가 1순위, 빠른 구현은 2순위**다.
> 규칙을 무한히 늘리지 않는다 — 여기 없는 것은 상식적으로 판단한다.

## 1. 네이밍 — 전부 영어로 통일

카테고리 폴더명을 포함해 코드와 관련된 모든 이름(폴더/파일/함수/클래스/변수)은 **영어**로 쓴다.
한글 폴더명(`정부정책/`, `공모전/`)은 쓰지 않는다 — 대신 아래처럼 영어로 옮긴다.

| 대상 | 규칙 | 예시 |
|---|---|---|
| 카테고리 폴더 | kebab-case 또는 snake_case, 짧고 명확하게 | `government_policy/`, `contest/` |
| 사이트별 하위 폴더 | 사이트 영문명(소문자) | `bokjiro/`, `youthcenter/`, `linkareer/` |
| 파이썬 파일 | snake_case | `bokjiro.py`, `youthcenter.py` |
| 수집 클래스 | PascalCase, `<Site>Collector` 형태 | `BokjiroCollector`, `LinkareerCollector` |
| 클래스 메서드 | snake_case, 공통 인터페이스 이름 고정 | `fetch_today()`, `fetch_all()`, `run()` |
| 변수/상수 | 변수는 snake_case, 상수는 UPPER_SNAKE_CASE | `api_key`, `PAGE_SIZE` |

API 서버 계층(`src/api/`)의 네이밍은 [`docs/directory-structure.md`](./directory-structure.md)
"네이밍 규칙" 절에서 이 표를 승계·확장한다(라우터/서비스/레포지토리/스키마 클래스명 등).

## 2~5. 주제별 규칙은 전담 문서가 단일 진실이다

같은 규칙이 두 문서에 있으면 한쪽만 고쳐졌을 때 어느 쪽이 맞는지 알 수 없다. 그래서 아래 주제는
이 문서에 본문을 두지 않고 전담 문서 하나가 소유한다.

| 주제 | 단일 진실 문서 |
|---|---|
| 디렉토리 트리, 폴더별 역할, 네이밍 규칙 확장판(라우터/서비스/레포지토리/스키마 클래스명) | [`directory-structure.md`](./directory-structure.md) |
| `BaseCollector` 인터페이스, 단독 실행 규약, 기간 판정(`judge_period`), 신규 collector 추가 절차 | [`collector-integration.md`](./collector-integration.md) |
| 에러 처리 — 어디서 잡고 무엇으로 바꾸는지(collector 계층·API 계층 양쪽) | [`error-handling-and-logging.md`](./error-handling-and-logging.md) |
| 로깅 — 계층별 도구(`print` vs `logging`), 레벨, 무엇을 남기고 무엇을 남기지 않는지 | [`error-handling-and-logging.md`](./error-handling-and-logging.md) |
| 예외 클래스 카탈로그와 배치 규칙 | [`exceptions.md`](./exceptions.md) |
| `src/api/` 안의 레이어 책임 분리 | [`layer-responsibilities.md`](./layer-responsibilities.md) |
| 설정·비밀값 주입(§8의 `.env` 규칙을 포함한 전체 그림) | [`secrets-and-config.md`](./secrets-and-config.md) |
| 테스트를 어디에 어떻게 두는지 | [`testing.md`](./testing.md) |

## 6. Docstring — 파일의 성격에 따라 세 서식 중 하나를 쓴다

모든 파이썬 파일은 모듈 최상단 docstring을 갖는다. 다만 **담을 수 있는 사실이 파일의 성격마다
다르므로** 서식이 셋으로 갈린다. 아래 표가 "내 파일은 어느 서식인가"의 단일 기준이다.

| 서식 | 대상 파일 | 담는 것 |
|---|---|---|
| **A. 수집 소스 진입 모듈** | 소스 하나를 대표하는 파일 — 단일 파일 collector의 `src/collectors/<category>/<site>/<source>.py`, 패키지로 쪼갠 collector의 `src/collectors/<category>/<site>/__init__.py` | §6-A의 6항목 전부 |
| **B. 실행 진입점** | `scripts/*.py`, collector 패키지의 `__main__.py` | §6-B |
| **C. 그 밖의 모든 모듈** | `src/api/`, `src/core/`, `src/infra/`, `src/shared/`, `src/collectors/`의 공통 모듈과 패키지 내부 모듈(`client.py`/`parser.py`/`collector.py` 등), `scripts/checks/`의 규칙 구현, `tests/`의 테스트 모듈 | §6-C |

패키지 마커 역할만 하는 빈 `__init__.py`에는 설명할 코드가 없으므로 docstring을 두지 않는다.
re-export나 패키지 설명을 담게 되면 그 패키지의 서식(A 또는 C)을 따른다.

`tests/`도 서식 C다 — 테스트 모듈에는 "출처"도 "실행법"도 없고(실행법은 `pytest` 하나뿐이라
파일마다 적을 사실이 아니다), 필요한 것은 "이 파일이 무엇의 어떤 동작을 고정하는가, 그리고 무엇은
고정하지 않는가"다. 그것이 곧 §6-C가 요구하는 역할과 경계다.

### 6-A. 수집 소스 진입 모듈 — 6항목

**출처**(사이트/API URL 또는 API명), **수집 방식**(API 호출인지 크롤링인지, 무엇을 파싱하는지),
**주요 추출 필드**, **실행법**(정확한 명령어), **필요 환경변수**(없으면 "없음(공개 페이지/엔드포인트)"라고
명시), **출력 경로**를 모두 적는다. 이 여섯 가지는 collector를 처음 손대는 사람이 사이트를 직접
열어 보지 않고는 알 수 없는 사실이라 코드 옆에 있어야 한다.

```python
"""
복지로 정책 정보 수집

방식: data.go.kr OpenAPI(B554287, 실키 인증) 호출 — 중앙부처 복지서비스 목록
추출 필드: 서비스명, 소관부처, 지원대상 요약, 상세 URL, 최초등록일

실행법:
    cd <저장소 루트>
    pip install -r requirements.txt
    python -m src.collectors.government_policy.bokjiro

필요 환경변수(저장소 루트의 .env — .env.example 참고):
    DATA_GO_KR_SERVICE_KEY_DECODING

출력: MongoDB(raw_bokjiro + common_activities, src/core/services/collection/crawl_runner.py 경유). 로컬 확인용
      JSON은 COLLECTOR_SAVE_LOCAL_JSON=1일 때만 res/results_YYYY-MM-DD.json에 추가로 남는다.

비고: (fetch_all이 fetch_today와 동일하거나 근사치인 경우, 그 이유와 한계를 여기 적는다)
"""
```

- 상세한 HTML 구조·역공학 노트는 **필수는 아니다** — 셀렉터가 까다롭거나 향후 유지보수에 필요하다고
  판단되면 그때 추가한다.
- 패키지로 쪼갠 collector는 위 6항목을 `__init__.py`에 두고, 거기에 **패키지 구성**(어느 파일이
  네트워크·파싱·오케스트레이션을 맡는지) 목록을 한 블록 더 붙인다(`src/collectors/job/saramin/__init__.py`가
  그 예다). 쪼개진 각 모듈 자신은 서식 C를 쓴다.

### 6-B. 실행 진입점 — 요약 + 실행법 + 로직의 위치

`scripts/*.py`와 `__main__.py`에는 "무엇을 수집하는지"가 아니라 **어떻게 실행하는지**가 필요하다.

1. 이 진입점이 무엇을 실행하는지 한 문장.
2. `실행법:` — 저장소 루트에서 그대로 칠 수 있는 명령어(인자가 있으면 인자까지).
3. 실제 로직이 있는 모듈의 경로. `scripts/`에는 재사용 로직을 두지 않으므로
   (`directory-structure.md` "폴더별 역할" 표) 이 파일들은 거의 전부 얇은 래퍼이고, 읽는 사람이
   다음으로 열어야 할 파일이 어디인지가 가장 먼저 필요한 정보다. 이 파일이 배치 경로의 조립
   지점이면 무엇을 조립해 넘기는지도 함께 적는다.
4. 그 스크립트에 해당하는 것만 덧붙인다 — 필요 환경변수, 출력 경로, 실패 처리, 스케줄러 연동,
   "이 스크립트를 안 돌리면 어느 테스트가 실패하는지"(코드젠 스크립트).

`scripts/run_collectors.py`(배치 진입점)와 `scripts/gen_source_enum.py`(코드젠)가 각각의 예다.

### 6-C. 그 밖의 모든 모듈 — 역할과 경계

계층 코드에는 "출처"도 "추출 필드"도 존재하지 않는다. 대신 **이 파일이 무엇을 맡고 무엇을 맡지
않는지**가 다음 사람이 파일을 잘못 고르지 않게 하는 정보다.

1. 첫 줄에 이 모듈이 무엇인지 한 문장. 공개 심볼이 하나면 그 이름으로 시작한다
   (`ActivityRepository — common_activities 컬렉션에 대한 유일한 데이터 접근 지점.`).
2. 역할과 경계 — 이 모듈이 하는 일과, **하지 않는 일 + 그 일을 하는 모듈의 저장소 안 경로**.
   대부분의 파일은 이것을 `역할/범위:`로 시작하는 단락에 적는다(`src/api/`·`src/infra/`·
   `src/shared/config/`가 그렇다). 한두 줄로 끝나는 모듈은 요약 문장에 이어 바로 서술한다
   (`src/core/ports/`·`src/shared/errors/`가 그렇다).
3. 지금 이 구조를 고른 근거가 자명하지 않으면 한 단락 더 적는다(예: "목록에 기간 정보가 전혀 없어
   상세까지 조회한다"). 근거가 다른 문서에 있으면 그 문서로 링크만 한다.
4. 실행법·환경변수·출력 경로는 이 계층에 해당 사실이 없으면 적지 않는다 — 없는 항목을 형식상
   채우면 그 자체가 틀린 서술이 된다.


### 6-1. Docstring 정합성 유지 규칙

**모듈의 역할이나 내부 동작이 바뀌면(엔드포인트 변경, 반환 필드 변경, fetch_all 구현 추가 등), docstring도
같은 커밋/작업에서 함께 갱신한다.** 이 프로젝트를 다루는 agent는:

1. 기존 모듈을 수정하기 전에 그 파일의 docstring을 먼저 읽고, 코드를 고친 뒤 docstring이 여전히
   맞는 설명인지 스스로 점검한다 — 그 파일이 §6 표의 어느 서식인지 확인하고 그 서식의 항목을
   하나씩 대조한다(A는 출처·방식·추출 필드·실행법·환경변수·출력, B는 실행법과 로직의 위치,
   C는 역할과 경계·그 일을 대신 하는 모듈의 경로).
2. 어긋난 부분을 발견하면 코드 수정과 함께 docstring도 고친다 — "일단 코드만 고치고 문서는 나중에"는
   금지.
3. docstring과 실제 동작이 어긋난 파일을 발견하면(내가 고치지 않은 부분이라도) 사용자에게 알리고
   고칠지 확인한다 — 잘못된 docstring은 다음 세션/agent를 오도하기 때문.
4. **이 원칙은 `docs/*.md` 표준 문서에도 동일하게 적용된다**(`docs/README.md` "문서 작성 원칙" 참고)
   — 코드가 바뀌면 관련 `docs/` 문서도 같은 작업에서 갱신한다.
5. **갱신한 뒤의 docstring·주석에는 현재 구조만 남긴다.** 이전 서술이 왜 틀렸는지, 무엇으로
   바뀌었는지 같은 **변경 서사와 정정 경위는 코드에 두지 않고 `logs/`로 보낸다** — 대응 문서가
   있으면 `logs/<그 문서 파일명>.md`, 특정 문서에 속하지 않는 코드 쪽 정정이면 그 변경으로 함께
   고친 문서의 로그에 적는다(`docs/README.md` "문서 작성 원칙" 규칙 2·3과 같은 규칙이다 —
   코드 주석에만 예외를 두면 규칙이 둘로 갈라진다). 코드에 남겨도 되는 것은 **지금 이 구조를
   고르는 근거**다(예: "목록에 기간 정보가 없어 상세까지 조회한다"). "예전엔 A로 판단했다가
   B로 정정했다"는 형태의 문장이면 `logs/`로 옮긴다.

## 7. 의존성 관리

- 저장소 루트의 `requirements.txt`에 새 모듈에서 쓰는 패키지를 버전과 함께 등록한다.
- 팀원이 이미 쓰고 있는 패키지도 함께 등록해 문서화한다.

## 8. 환경변수 — `.env` / `.env.example`

- 실키 등 민감값은 저장소 루트의 `.env`에 둔다. **git에 올리지 않는다** —
  루트 `.gitignore`에 `.env`를 등록한다.
- 루트 `.env.example`에는 실제 값 없이 **키 이름만** 적어 git에 커밋한다 — 새 팀원/agent가
  어떤 키가 필요한지 바로 알 수 있게 한다. 새 환경변수를 쓰는 모듈을 추가하면 `.env.example`에도
  키 이름을 함께 추가한다.
- 모듈은 `os.environ`을 직접 읽지 않는다. 값은 항상 `from src.shared.config import get_settings`로
  가져오고, 새 환경변수는 `Settings`에 필드로 추가한다.
- 설정 계층의 위치·구조와 비밀값 주입 규칙의 단일 진실 →
  [`docs/secrets-and-config.md`](./secrets-and-config.md)

## 8-1. 날짜·시각 — "지금/오늘"은 항상 KST 기준으로 구한다

수집 대상이 전부 국내 서비스라 이 저장소에서 "오늘"의 기준은 언제나 한국 표준시다. 그래서
현재 시각·오늘 날짜는 시간대를 명시해 구한다.

```python
from datetime import datetime
from src.collectors.constants import KST

today = datetime.now(KST).date()  # O
today = date.today()  # X — 실행 환경의 로컬 시간대를 따른다
```

`date.today()`/`datetime.now()`는 프로세스가 도는 기계의 시간대를 쓴다. 개발 PC(KST)에서는
KST와 같은 값이 나오지만 CI runner와 배포 서버는 UTC라, UTC 15:00~24:00(KST 자정~오전 9시)
구간에만 날짜가 하루 어긋난다 — **그 시간대에 돌릴 때만 실패하는** 코드와 테스트가 된다.
`KST`의 정의는 [`src/collectors/constants.py`](../src/collectors/constants.py) 한 곳에 있다.

이 규칙은 `ruff check .`의 `DTZ`(DTZ005/DTZ011)가 강제한다 — 테스트 코드도 대상이다.

## 8-2. 읽히는 코드 — 갈림길·중첩·낭비

CI는 이 절을 검사하지 않는다. 복잡도는 숫자 하나로 옳고 그름이 갈리지 않으므로 **쓰는 사람이 지키고
리뷰하는 사람이 본다.** 기준은 하나다: *처음 보는 사람이 이 함수만 읽고 한 갈래를 고칠 수 있는가.*

### 나누기 전에 의심할 신호

| 신호 | 고치는 방법 |
|---|---|
| 함수가 화면 하나(40줄 안팎)를 넘고, 빈 줄마다 다른 일을 한다 | 일마다 이름 붙은 함수로 뺀다. 이름을 지을 수 없으면 나눌 자리가 아니다 |
| `for` 안의 `if` 안의 `if`처럼 셋 이상 겹친다 | 예외인 경우를 먼저 `return`·`continue`로 내보내고 본래 일을 맨 바깥에 둔다 |
| `if source == "a" … elif source == "b" …`가 종류만큼 늘어난다 | 이름에서 함수나 값으로 가는 **표**를 둔다. 새 종류는 표에 한 줄이다(`src/collectors/availability.py`의 `_PAGE_READERS`) |
| 판단과 저장·전송이 섞여 있다 | 판단은 값을 받아 값을 돌려주는 함수로 뺀다. 저장소 없이 시험할 수 있다 |
| 읽기·검사·계산이 한 덩어리다 | 단계로 가르고 앞 단계의 결과를 값으로 넘긴다 |
| 여러 단계가 같은 지역 변수 대여섯 개를 고친다 | 그 값을 가진 클래스로 묶고 단계를 메서드로 둔다(`src/core/services/search_sync.py`의 `_SyncRound`) |
| `x if a else y if b else z`처럼 조건식이 이어진다 | `if`/`elif`로 풀어 쓴다 |
| 같은 실패 처리(`건너뛰고 이유를 적는다`)가 갈래마다 되풀이된다 | 이유를 돌려주는 함수 하나로 모으고 처리는 한 곳에서 한다(`src/core/services/evaluation/gate.py`의 `_unusable`) |
| 참/거짓 인자가 함수의 절반을 켜고 끈다 | 함수를 둘로 나눈다 |

### 느린 코드의 신호

- 반복문 안에서 한 건씩 저장소나 외부 서비스를 부른다 → 식별자를 모아 한 번에 읽는다.
- 모든 쌍을 견준다 → 같을 수 있는 것끼리 **키로 묶고** 그 안에서만 견준다
  (`src/core/services/search_duplicates.py`).
- 부를 때마다 정규식 묶음·인증서·클라이언트처럼 비싼 것을 새로 만든다 → 한 번 만들어 함께 쓴다.
- `async` 함수가 파일·CPU 작업으로 오래 붙잡는다 → 같은 프로세스의 다른 요청이 모두 멈춘다. 스레드로 보낸다.

재지 않은 최적화는 하지 않는다. 느린 자리를 먼저 재고, 고친 뒤 다시 잰다.

### 나누지 않는 경우

- 숫자를 낮추려고 나누지 않는다. 한 번만 불리고 이름이 하는 일을 더 설명하지 못하는 함수는 읽는 사람이
  오가게만 만든다. 필드를 차례로 옮기는 긴 함수는 길어도 그대로 둔다.
- 아직 없는 요구를 위해 인자·계층·추상을 미리 만들지 않는다.
- 조각이 지역 변수를 여럿 되돌려줘야 하면 자를 자리가 틀린 것이다.

### 나누는 방법

나누는 일과 동작을 바꾸는 일을 한 커밋에 섞지 않는다. 옛 함수와 새 함수에 **같은 입력**(운영 자료의 표본과
무작위로 비운 값)을 넣어 결과가 같은지 견준 뒤 옛 함수를 지운다.

이 절의 근거: 구글의 [코드 리뷰 지침](https://google.github.io/eng-practices/review/reviewer/looking-for.html)과
[파이썬 문서](https://google.github.io/styleguide/pyguide.html), 파울러의
[보호 구문](https://refactoring.com/catalog/replaceNestedConditionalWithGuardClauses.html)·[단계 쪼개기](https://refactoring.com/catalog/splitPhase.html),
[PEP 20](https://peps.python.org/pep-0020/).

## 9. 이 문서의 범위

이 문서의 §1·§6~§8-1은 저장소의 **모든** 파이썬 코드(collector·API·도메인 서비스·스크립트)에
적용된다 — §6은 파일마다 서식이 갈리지만, 모든 파일이 §6 표의 세 서식 중 하나에 속한다는 점에서
적용 범위는 똑같이 저장소 전체다. 그 밖의 주제는 §2~5 표의 전담 문서가 갖는다.

자동 검사 대상도 계층을 가리지 않는다 — lint·타입 검사·테스트·커버리지·정적 규격 검사가
`src/` 전체와 `tests/` 전체에 걸쳐 돌고, collector 계층도 파싱 회귀 테스트와 `BaseCollector` 계약
테스트를 갖는다([`testing.md`](./testing.md), [`ci-cd.md`](./ci-cd.md)).

## 10. 문서(`docs/*.md`) 작성 규칙

문서 작성 규칙 전체(헤더 규격, 버전 부여 기준, "현재 상태만 서술", 이력을 `logs/`로 보내는 규칙)는
[`README.md`](./README.md) "문서 작성 원칙" 절이 단일 진실이다 — 여기서 중복 서술하지 않는다.
코드를 고치면 관련 문서도 같은 작업에서 함께 고친다는 원칙은 §6-1의 4번과 같은 규칙이다.
