# 코드 작성 규격 (TACO)

> **이 문서의 역할/범위**: 네이밍, 에러 처리, 로깅, docstring, 의존성 관리, 환경변수 등 저장소 전체
> (collector 계층 + API 서버 계층)에 적용되는 기본 규칙을 정의한다. 목적: 에이전트(벤더)나 세션이
> 바뀌어도 코드 패턴이 제각각이 되지 않도록 하기 위함. 디렉토리 구조·`BaseCollector` 인터페이스처럼
> 더 구체화된 내용은 [`directory-structure.md`](./directory-structure.md)·
> [`collector-integration.md`](./collector-integration.md)로 이전됐다(아래 §2~3 참고) — 이 문서와
> 내용이 어긋나면 그쪽이 최신이다.
>
> **최종 갱신**: 2026-09-18
>
> 원칙: **확장성·유지보수(공통 인터페이스로 재사용 가능한 구조)가 1순위, 빠른 구현은 2순위**다.
> 규칙을 무한히 늘리지 않는다 — 여기 없는 것은 상식적으로 판단한다.
>
> 이 파일은 `docs/coding-standards.md`가 정본이다 — 저장소 루트(`CODING_STANDARDS.md`)에 남은
> 사본이 있다면 오래된 것이고, 저장소 밖(예: `Project/crawling` 바깥) 문서는 이 저장소만 clone하는
> 다른 개발자/에이전트가 볼 수 없으므로 근거로 삼지 않는다.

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

## 2~3. 디렉토리 구조 · `BaseCollector` 인터페이스 — 아래 문서 참고

디렉토리 구조와 `BaseCollector` 인터페이스 설명은 이 파일에 두지 않는다(두 곳에 같은 내용이 있으면
어긋날 위험이 크기 때문) — 아래 문서가 정본이다:

- 디렉토리 구조 전체 트리, 네이밍 규칙 확장판 → [`docs/directory-structure.md`](./directory-structure.md)
- `BaseCollector` 사용법, 신규 collector 추가 절차, MongoDB 연동 → [`docs/collector-integration.md`](./collector-integration.md)
- 기간 판정(`judge_period`) 규칙 → [`docs/collector-integration.md`](./collector-integration.md) §2,
  원본 함수는 `src/collectors/period.py`

## 4. 에러 처리

- `fetch_today()`/`fetch_all()`는 네트워크/파싱 실패 시 **예외를 그대로 던진다** — 내부에서 조용히
  삼키지 않는다.
- 재시도는 모듈이 아니라 `BaseCollector.run()`이 처리한다. 재시도를 모두 소진하면 `run()`이 마지막
  예외를 다시 던진다.
- 호출부(`if __name__ == "__main__":` 블록)는 `run()` 호출을 `try/except`로 감싸서 실패 메시지를 출력하고
  종료한다 — 이 부분만은 모듈마다 반복되는 상용구(boilerplate)로 남긴다(진입점이라 공통화의 이득이 적음).
- API 서버 계층의 에러 처리(도메인 예외 → HTTP 응답 매핑, 전역 예외 핸들러)는 이 규칙을 그대로
  승계하되 API 특성에 맞게 확장했다 → [`docs/error-handling-and-logging.md`](./error-handling-and-logging.md)

## 5. 로깅

- collector 계층은 표준 `logging` 모듈을 새로 도입하지 않는다 — 팀원 기존 코드와 동일하게
  `print(f"[Label] message")` 패턴을 그대로 쓴다. `BaseCollector.run()`이 수집 건수/저장 경로/재시도
  로그를 이미 통일된 형태로 출력하므로, 서브클래스에서 별도로 찍을 필요는 없다.
- `Label`은 `source`(사이트명, 예: `bokjiro`, `youthcenter`, `linkareer`)로 통일한다.
- API 서버 계층은 표준 `logging` 모듈을 쓴다(계층별 차이의 이유 포함) →
  [`docs/error-handling-and-logging.md`](./error-handling-and-logging.md)

## 6. Docstring — 실행법을 포함해 의무화

모듈(파일) 최상단 docstring은 아래 5가지를 **모두** 포함한다(3~5줄이 아니라, 이 목록을 채우면 자연히
그 정도 분량이 된다):

```python
"""
복지로 정책 정보 수집

방식: data.go.kr OpenAPI(B554287, 실키 인증) 호출 — 중앙부처 복지서비스 목록
추출 필드: 서비스명, 소관부처, 지원대상 요약, 상세 URL, 최초등록일

실행법:
    cd Project/crawling
    pip install -r requirements.txt
    python src/collectors/government_policy/bokjiro/bokjiro.py

필요 환경변수(Project/crawling/.env — .env.example 참고):
    DATA_GO_KR_SERVICE_KEY_DECODING

출력: MongoDB(raw_bokjiro + common_activities, src/core/services/crawl_runner.py 경유). 로컬 확인용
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

## 7. 의존성 관리

- `Project/crawling/requirements.txt`에 새 모듈에서 쓰는 패키지를 버전과 함께 등록한다.
- 팀원이 이미 쓰고 있는 패키지도 함께 등록해 문서화한다.

## 8. 환경변수 — `.env` / `.env.example`

- 실키 등 민감값은 `Project/crawling/.env`에 둔다(레포 루트 기준). **git에 올리지 않는다** —
  `Project/crawling/.gitignore`에 `.env`를 등록한다.
- `Project/crawling/.env.example`에는 실제 값 없이 **키 이름만** 적어 git에 커밋한다 — 새 팀원/agent가
  어떤 키가 필요한지 바로 알 수 있게 한다. 새 환경변수를 쓰는 모듈을 추가하면 `.env.example`에도
  키 이름을 함께 추가한다.
- 모듈은 `os.environ`을 직접 읽지 않는다. 값은 항상 `from src.shared.config import get_settings`로
  가져오고, 새 환경변수는 `Settings`에 필드로 추가한다.
- 설정 계층의 위치·구조와 비밀관리 규칙(Infisical 포함)의 단일 진실 →
  [`docs/secrets-and-config.md`](./secrets-and-config.md)

## 9. 이 문서의 범위

- collector 계층(`src/collectors/`) 전체와, API 서버 계층 중 이 문서에서 명시적으로 승계한다고 밝힌
  부분(§1 네이밍, §4 에러 처리 원칙, §6 docstring 정합성)에 적용된다.
- API 서버 고유 영역(레이어 분리, MongoDB 스키마, 테스트, Docker 등)은 `docs/` 문서 세트
  (`docs/README.md`가 목차)에서 다룬다 — 이 문서와 `docs/`가 서로 다른 얘기를 하면 `docs/` 쪽이
  더 최신/구체적이다.
- 테스트 프레임워크(pytest), CI, 타입체커(mypy 등) 도입 여부는 API 서버 쪽은 `docs/testing.md`에서
  다루기 시작했다 — collector 계층 자체의 자동 테스트는 여전히 이번 범위 밖.

## 10. 문서(`docs/*.md`) 작성 규칙 — 현재 상태만, 이력은 `logs/`로

이 저장소의 모든 `docs/*.md`(이 문서 포함)와 최상위 `README.md`는 **"현재 상태"만 결정론적으로
서술**한다 — 날짜별 변경 서사나 실행 이력을 본문에 넣지 않고, 코드/설계가 바뀌면 문서를 새 현재
상태로 덮어쓴다. 무엇이 왜 바뀌었는지는 저장소 루트 `logs/` 아래 그 문서와 같은 파일명으로 남긴다
(예: `docs/deployment-gcp.md`의 이력은 `logs/deployment-gcp.md`). 문서 헤더는 "최종 갱신"일만
간결히 남기고 작성일·버전 번호는 두지 않는다. 전체 규칙과 근거는 `docs/README.md` "문서 작성
원칙"·"이력은 `logs/`에 있다" 절이 단일 진실 공급원이다 — 여기서는 중복 서술하지 않는다.
