# `docs/testing.md` 변경 이력

> 대응 문서: [`../docs/testing.md`](../docs/testing.md). 이 파일은 로그다 — 현재 테스트 구조와
> 규칙은 대응 문서를 본다.

## 2026-09-18 — CI 서술을 `ci-cd.md`로 이관, mypy 설정 위치 변경

- "CI — GitHub Actions" 절이 `ci.yml`의 스텝 목록을 직접 갖고 있었다. lint·커버리지 게이트·생성물
  드리프트 검사가 추가되면서 CI 서술을 [`ci-cd.md`](../docs/ci-cd.md) 한곳으로 모았고, 이 문서에는
  "CI에서도 다시 돌아간다"는 사실과 링크만 남겼다.
- mypy 설정 파일이 `mypy.ini`에서 `pyproject.toml`의 `[tool.mypy]`로 옮겨져 해당 서술을 고쳤다
  (설정이 두 곳에 존재하지 않도록 `mypy.ini`는 삭제).

## 2026-09-18 — v1.1 헤더 규격 정리 + 실행 경로 표기 수정

저장소 밖 자료를 가리키는 서술(요구사항 관리 티켓 코드, 저장소 밖 문서, 인터뷰 회차, 다른 저장소 이름, 외부 협업 도구 페이지, clone하면 성립하지 않는 상위 경로 표기)을 전부 저장소 안의 사실로 다시 썼다. 같은 종류의 참조가 다시 들어오면 `scripts/check_external_refs.py`가 CI와 pre-commit에서 막는다.
