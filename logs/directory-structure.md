# `docs/directory-structure.md` 변경 이력

> 대응 문서: [`../docs/directory-structure.md`](../docs/directory-structure.md). 이 파일은 로그다 —
> 현재 디렉토리 트리와 네이밍 규칙은 대응 문서를 본다. 이 파일이 생기기 전의 구조 이전 이력은
> [`migration.md`](./migration.md)에 있다.

## 2026-09-18 — `src/api/presenters/`, `src/api/responses/`, `src/api/params/` 추가

`src/api/routers/activities.py`에서 응답 변환·에러 응답 문서화·쿼리 파라미터 선언을 분리하면서 세
폴더를 새로 만들었다(이유는 `logs/layer-responsibilities.md` 같은 날짜 항목). 트리에 세 폴더를
추가하고, 네이밍 규칙 표에 "라우터 부속 모듈은 대응 라우터와 같은 파일명"(`responses/activities.py`,
`params/activities.py`)과 "presenter는 `<domain>_presenter.py`, 함수는 `to_<응답 모델>()`" 두 행을
추가했다.

## 2026-09-18 — 루트 도구 설정 파일과 정적 검사 패키지 반영

트리에 `pyproject.toml`(도구 설정 단일 파일), `requirements-dev.txt`, `.pre-commit-config.yaml`,
`scripts/checks/`와 새 검사 진입점 스크립트를 추가했다. `mypy.ini`는 설정이 `pyproject.toml`의
`[tool.mypy]`로 옮겨지면서 삭제돼 트리에서 뺐다.
