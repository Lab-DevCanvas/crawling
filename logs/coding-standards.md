# `docs/coding-standards.md` 변경 이력

> 대응 문서: [`../docs/coding-standards.md`](../docs/coding-standards.md). 이 파일은 로그다 —
> 현재 코드 작성 규격 자체는 대응 문서를 본다.

## 2026-09-18 — §8 환경변수 규칙을 `get_settings()` 기준으로 교체

설정 계층이 `src/shared/config/`로 옮겨지면서, "모듈에서 `.env`를 읽을 때는 `load_dotenv()`로
저장소 루트의 `.env`를 가리킨다"는 규칙이 실제 코드와 어긋나게 됐다 — 이제 `Settings`가
`.env`를 직접 읽으므로 모듈 쪽 `load_dotenv()` 호출이 없다. 해당 항목을 "모듈은 `os.environ`을
직접 읽지 않고 `get_settings()`를 쓴다"로 바꾸고, 세부 규칙은
[`secrets-and-config.md`](../docs/secrets-and-config.md)를 단일 진실로 링크만 남겼다.
이동 자체의 배경은 [`secrets-and-config.md`](./secrets-and-config.md) 같은 날짜 항목 참고.

## 2026-09-18 — v1.1 헤더 규격 정리 + 경로 표기를 저장소 루트 기준으로

실행법/의존성/환경변수 절의 경로 표기를 저장소 루트 기준으로 바꿨다. 저장소 밖 자료를 가리키는 서술(요구사항 관리 티켓 코드, 저장소 밖 문서, 인터뷰 회차, 다른 저장소 이름, 외부 협업 도구 페이지, clone하면 성립하지 않는 상위 경로 표기)을 전부 저장소 안의 사실로 다시 썼다. 같은 종류의 참조가 다시 들어오면 `scripts/check_external_refs.py`가 CI와 pre-commit에서 막는다.
