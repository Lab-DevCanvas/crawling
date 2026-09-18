# `docs/coding-standards.md` 변경 이력

> 대응 문서: [`../docs/coding-standards.md`](../docs/coding-standards.md). 이 파일은 로그다 —
> 현재 코드 작성 규격 자체는 대응 문서를 본다.

## 2026-09-18 — §8 환경변수 규칙을 `get_settings()` 기준으로 교체

설정 계층이 `src/shared/config/`로 옮겨지면서, "모듈에서 `.env`를 읽을 때는 `load_dotenv()`로
`Project/crawling/.env`를 가리킨다"는 규칙이 실제 코드와 어긋나게 됐다 — 이제 `Settings`가
`.env`를 직접 읽으므로 모듈 쪽 `load_dotenv()` 호출이 없다. 해당 항목을 "모듈은 `os.environ`을
직접 읽지 않고 `get_settings()`를 쓴다"로 바꾸고, 세부 규칙은
[`secrets-and-config.md`](../docs/secrets-and-config.md)를 단일 진실로 링크만 남겼다.
이동 자체의 배경은 [`secrets-and-config.md`](./secrets-and-config.md) 같은 날짜 항목 참고.
