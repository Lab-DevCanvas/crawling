# `docs/testing.md` 변경 이력

> 대응 문서: [`../docs/testing.md`](../docs/testing.md). 이 파일은 로그다 — 현재 테스트 구조와
> 규칙은 대응 문서를 본다.

## 2026-09-19 — v1.3 mypy 실행 범위 갱신

mypy 대상에 `scripts/`가 포함되고 루트 `main.py`가 사라져 명령이 `mypy src/ scripts/`가 됐다.
제외 대상은 `tests/` 하나이며, 왜 대상이 아닌지는 `pyproject.toml`의 `[tool.mypy]` 주석이 갖는다.

## 2026-09-18 — CI 서술을 `ci-cd.md`로 이관, mypy 설정 위치 변경

- "CI — GitHub Actions" 절이 `ci.yml`의 스텝 목록을 직접 갖고 있었다. lint·커버리지 게이트·생성물
  드리프트 검사가 추가되면서 CI 서술을 [`ci-cd.md`](../docs/ci-cd.md) 한곳으로 모았고, 이 문서에는
  "CI에서도 다시 돌아간다"는 사실과 링크만 남겼다.
- mypy 설정 파일이 `mypy.ini`에서 `pyproject.toml`의 `[tool.mypy]`로 옮겨져 해당 서술을 고쳤다
  (설정이 두 곳에 존재하지 않도록 `mypy.ini`는 삭제).

## 2026-09-18 — v1.1 헤더 규격 정리 + 실행 경로 표기 수정

저장소 밖 자료를 가리키는 서술(요구사항 관리 티켓 코드, 저장소 밖 문서, 인터뷰 회차, 다른 저장소 이름, 외부 협업 도구 페이지, clone하면 성립하지 않는 상위 경로 표기)을 전부 저장소 안의 사실로 다시 썼다. 같은 종류의 참조가 다시 들어오면 `scripts/check_external_refs.py`가 CI와 pre-commit에서 막는다.

## 2026-09-19 — v1.2 테스트 파일 목록을 배치 기준으로 대체

`tests/` 트리가 테스트 파일 14개만 나열하고 있었는데 실제로는 90개가 넘었다 — dashboard·metrics·
source_config API 테스트, presenter/service 테스트, 2단계 정제 파이프라인 테스트 전체, 정적 검사기
테스트가 통째로 빠져 있었다. 목록을 유지 가능한 형태가 아니라고 판단해, 개별 파일 나열 대신
"새 테스트를 어느 폴더에 둘 것인가"의 기준 표로 대체했다. 폴더 트리 자체의 소유권은
`docs/directory-structure.md`에 있다(같은 트리가 세 문서에 있던 중복 제거).

`tests/fixtures/`가 collector 응답 원문뿐 아니라 정적 검사기용 의도적 위반 샘플도 담는다는 사실과,
검사기 자체에 대응 테스트가 있다는 사실을 함께 수록했다.
