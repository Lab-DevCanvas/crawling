# 코드 작성 규격 (TACO)

> 버전: 2.1 · 최종 갱신: 2026-09-20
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

## 6. Docstring — 실행법을 포함해 의무화

모듈(파일) 최상단 docstring은 아래 5가지를 **모두** 포함한다(3~5줄이 아니라, 이 목록을 채우면 자연히
그 정도 분량이 된다):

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

- **출처**(사이트/API URL 또는 API명), **수집 방식**(API 호출인지 크롤링인지, 무엇을 파싱하는지),
  **주요 추출 필드**, **실행법**(정확한 명령어), **필요 환경변수**(없으면 "없음(공개 페이지/엔드포인트)"라고
  명시), **출력 경로**를 모두 적는다.
- 상세한 HTML 구조·역공학 노트는 **필수는 아니다** — 셀렉터가 까다롭거나 향후 유지보수에 필요하다고
  판단되면 그때 추가한다.

### 6-1. Docstring 정합성 유지 규칙

**모듈의 역할이나 내부 동작이 바뀌면(엔드포인트 변경, 반환 필드 변경, fetch_all 구현 추가 등), docstring도
같은 커밋/작업에서 함께 갱신한다.** 이 프로젝트를 다루는 agent는:

1. 기존 모듈을 수정하기 전에 그 파일의 docstring을 먼저 읽고, 코드를 고친 뒤 docstring이 여전히
   맞는 설명인지 스스로 점검한다(실행법·환경변수·출력 경로·비고가 실제 동작과 일치하는지).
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
- 설정 계층의 위치·구조와 비밀관리 규칙(Infisical 포함)의 단일 진실 →
  [`docs/secrets-and-config.md`](./secrets-and-config.md)

## 9. 이 문서의 범위

이 문서의 §1·§6~§8은 저장소의 **모든** 파이썬 코드(collector·API·도메인 서비스·스크립트)에
적용된다. 그 밖의 주제는 §2~5 표의 전담 문서가 갖는다.

자동 검사 대상도 계층을 가리지 않는다 — lint·타입 검사·테스트·커버리지·정적 규격 검사가
`src/` 전체와 `tests/` 전체에 걸쳐 돌고, collector 계층도 파싱 회귀 테스트와 `BaseCollector` 계약
테스트를 갖는다([`testing.md`](./testing.md), [`ci-cd.md`](./ci-cd.md)).

## 10. 문서(`docs/*.md`) 작성 규칙

문서 작성 규칙 전체(헤더 규격, 버전 부여 기준, "현재 상태만 서술", 이력을 `logs/`로 보내는 규칙)는
[`README.md`](./README.md) "문서 작성 원칙" 절이 단일 진실이다 — 여기서 중복 서술하지 않는다.
코드를 고치면 관련 문서도 같은 작업에서 함께 고친다는 원칙은 §6-1의 4번과 같은 규칙이다.
