# `docs/coding-standards.md` 변경 이력

> 대응 문서: [`../docs/coding-standards.md`](../docs/coding-standards.md). 이 파일은 로그다 —
> 현재 코드 작성 규격 자체는 대응 문서를 본다.

## 2026-09-20 — v2.1 §6-1에 "정정 경위는 `logs/`로" 조항 추가

- §6-1의 정합성 유지 규칙이 정정 경위를 코드 쪽에 남기는 근거로 쓰이면서, 변경 서사를 본문·주석에
  두지 말고 `logs/`로 보내라는 문서 규칙(`docs/README.md` "문서 작성 원칙" 2·3)과 충돌했다.
  규칙에 예외를 두는 대신 조항을 개정해 **정정 기록도 `logs/`로 보낸다**로 통일하고, docstring과
  주석에는 현재 구조와 그 구조를 고르는 근거만 남기도록 5번 항목을 추가했다.
- 이 조항을 근거로 코드에 남아 있던 정정 경위 주석(`src/collectors/contest/campuspick/campuspick.py`)을
  현재 구조 서술로 바꿨고, 정정 사실 자체는 [`collector-integration.md`](./collector-integration.md)의
  같은 날짜 항목으로 옮겼다.

## 2026-09-18 — §8 환경변수 규칙을 `get_settings()` 기준으로 교체

설정 계층이 `src/shared/config/`로 옮겨지면서, "모듈에서 `.env`를 읽을 때는 `load_dotenv()`로
저장소 루트의 `.env`를 가리킨다"는 규칙이 실제 코드와 어긋나게 됐다 — 이제 `Settings`가
`.env`를 직접 읽으므로 모듈 쪽 `load_dotenv()` 호출이 없다. 해당 항목을 "모듈은 `os.environ`을
직접 읽지 않고 `get_settings()`를 쓴다"로 바꾸고, 세부 규칙은
[`secrets-and-config.md`](../docs/secrets-and-config.md)를 단일 진실로 링크만 남겼다.
이동 자체의 배경은 [`secrets-and-config.md`](./secrets-and-config.md) 같은 날짜 항목 참고.

## 2026-09-18 — v1.1 헤더 규격 정리 + 경로 표기를 저장소 루트 기준으로

실행법/의존성/환경변수 절의 경로 표기를 저장소 루트 기준으로 바꿨다. 저장소 밖 자료를 가리키는 서술(요구사항 관리 티켓 코드, 저장소 밖 문서, 인터뷰 회차, 다른 저장소 이름, 외부 협업 도구 페이지, clone하면 성립하지 않는 상위 경로 표기)을 전부 저장소 안의 사실로 다시 썼다. 같은 종류의 참조가 다시 들어오면 `scripts/check_external_refs.py`가 CI와 pre-commit에서 막는다.

## 2026-09-19 — v2.0 전문 재게재를 링크로 축약, 헤더 규격과 모순되던 §10 정정

이 문서가 다른 문서의 규칙을 "승계한다"며 전문을 다시 싣던 구조를 없앴다 — 같은 규칙이 두 곳에
있으면 한쪽만 고쳐졌을 때 어느 쪽이 맞는지 알 수 없기 때문이다. 문서의 목적 자체가 "공통 규칙 +
전담 문서로의 안내"로 재편되어 MAJOR를 올렸다.

- §4(에러 처리)·§5(로깅) 본문을 삭제하고, §2~5를 "주제별 단일 진실 문서" 표 하나로 합쳤다. 에러·
  로깅 규칙의 소유권은 `docs/error-handling-and-logging.md`에 있다.
- §9가 "collector 계층 자체의 자동 테스트는 여전히 이번 범위 밖"이라고 서술하던 것을 삭제했다 —
  실제로는 collector 파싱 회귀 테스트와 `BaseCollector` 계약 테스트가 이미 있고 CI에서 돈다.
- §10이 "문서 헤더는 최종 갱신일만 남기고 버전 번호는 두지 않는다"고 서술해 `docs/README.md`의
  헤더 규격(버전 필수)과 정면으로 모순되던 것을 삭제하고 `docs/README.md`로의 링크만 남겼다.
- 헤더에서 저장소 루트의 `CODING_STANDARDS.md` 사본을 언급하던 문장을 삭제했다(그런 파일이 없다).
- 코드 쪽에서 이 문서의 없어진 §4를 가리키던 docstring 3곳(`src/collectors/base.py`,
  `src/collectors/http.py`, `src/core/services/crawl_runner.py`)을
  `docs/error-handling-and-logging.md` §1로 고쳤다.
