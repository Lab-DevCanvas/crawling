# `docs/testing.md` 변경 이력

> 대응 문서: [`../docs/testing.md`](../docs/testing.md). 이 파일은 로그다 — 현재 테스트 구조와
> 규칙은 대응 문서를 본다.

## 2026-09-20 — v1.5 POST로 받는 소스의 fixture 갱신 절차, 드리프트 테스트 두 구간

fixture 갱신 절차가 `scripts/dump_fixture.py`를 유일한 수단으로 제시했는데 그 스크립트가 GET만
지원해, 목록 원문이 POST 응답인 두 소스(`allcon` 목록, `jobkorea` 일간 일정)는 문서대로 해도
갱신할 수 없었다. 스크립트에 POST·추가 헤더·인증서 검증 끄기·리다이렉트 추적을 더하고, 절차를
"GET인 소스"와 "POST인 소스" 두 갈래로 나눠 적었다. 폼 필드가 스무 개를 넘는 소스가 있어 폼
데이터는 명령줄이 아니라 JSON 파일로 준다.

`openapi.json` 드리프트 절을 "코드 → 스펙", "스펙 → 문서" 두 구간 표로 바꿨다 — 뒤쪽 구간을
`tests/unit/test_api_reference_docs.py`가 새로 지킨다.

## 2026-09-20 — v1.4 fixture 갱신 절차를 실행 가능하게 고침

"사이트 구조가 바뀌면 해당 collector를 직접 실행해 새 응답을 저장하고 fixture를 교체한다"고
적혀 있었지만 그대로 따라갈 수 없었다 — collector를 실행해서 남는 것은 `BaseCollector.save()`가
쓰는 파싱 후 items이고, 파싱 테스트가 먹는 것은 응답 원문 문자열이라 저장소에 원문을 덤프하는
경로가 아예 없었다.

원문 덤프 전용 진입점 `scripts/dump_fixture.py`를 만들고(받아서 그대로 쓰기만 한다 — 파싱도
적재도 하지 않는다), 이 문서에는 URL을 어디서 확인하는지부터 파서 수정·커밋까지 4단계로 적었다.
헤더는 collector가 실제로 보내는 것(`src/collectors/http.py`의 상수)을 프리셋으로 고르게 했다 —
헤더가 다르면 사이트가 다른 HTML을 돌려주므로, 그러지 않으면 저장한 원문이 collector가 보는
것과 달라진다.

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

저장소 밖 자료를 가리키는 서술(요구사항 관리 티켓 코드, 저장소 밖 문서, 저장소 밖 인터뷰 기록, 다른 저장소 이름, 외부 협업 도구 페이지, clone하면 성립하지 않는 상위 경로 표기)을 전부 저장소 안의 사실로 다시 썼다. 같은 종류의 참조가 다시 들어오면 `scripts/check_external_refs.py`가 CI와 pre-commit에서 막는다.

## 2026-09-19 — v1.2 테스트 파일 목록을 배치 기준으로 대체

`tests/` 트리가 테스트 파일 14개만 나열하고 있었는데 실제로는 90개가 넘었다 — dashboard·metrics·
source_config API 테스트, presenter/service 테스트, 2단계 정제 파이프라인 테스트 전체, 정적 검사기
테스트가 통째로 빠져 있었다. 목록을 유지 가능한 형태가 아니라고 판단해, 개별 파일 나열 대신
"새 테스트를 어느 폴더에 둘 것인가"의 기준 표로 대체했다. 폴더 트리 자체의 소유권은
`docs/directory-structure.md`에 있다(같은 트리가 세 문서에 있던 중복 제거).

`tests/fixtures/`가 collector 응답 원문뿐 아니라 정적 검사기용 의도적 위반 샘플도 담는다는 사실과,
검사기 자체에 대응 테스트가 있다는 사실을 함께 수록했다.
