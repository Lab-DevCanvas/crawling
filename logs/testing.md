# `docs/testing.md` 변경 이력

> 대응 문서: [`../docs/testing.md`](../docs/testing.md). 이 파일은 로그다 — 현재 테스트 구조와
> 규칙은 대응 문서를 본다.

## 2026-09-18 — CI 서술을 `ci-cd.md`로 이관, mypy 설정 위치 변경

- "CI — GitHub Actions" 절이 `ci.yml`의 스텝 목록을 직접 갖고 있었다. lint·커버리지 게이트·생성물
  드리프트 검사가 추가되면서 CI 서술을 [`ci-cd.md`](../docs/ci-cd.md) 한곳으로 모았고, 이 문서에는
  "CI에서도 다시 돌아간다"는 사실과 링크만 남겼다.
- mypy 설정 파일이 `mypy.ini`에서 `pyproject.toml`의 `[tool.mypy]`로 옮겨져 해당 서술을 고쳤다
  (설정이 두 곳에 존재하지 않도록 `mypy.ini`는 삭제).
