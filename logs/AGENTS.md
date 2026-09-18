# `AGENTS.md` 세트 변경 이력

> 대응 문서: 저장소 루트의 [`../AGENTS.md`](../AGENTS.md)와 계층별 `AGENTS.md` 5개
> ([`src/api`](../src/api/AGENTS.md), [`src/core`](../src/core/AGENTS.md),
> [`src/infra`](../src/infra/AGENTS.md), [`src/collectors`](../src/collectors/AGENTS.md),
> [`src/shared`](../src/shared/AGENTS.md)). 여섯 파일이 하나의 진입점 세트라 이력도 한 파일에 모은다.
> 이 파일은 로그다 — 현재 규범 자체는 대응 문서를 본다.

## 2026-09-19 — v1.1 구조 변경과 검사 명령 반영

루트 `AGENTS.md`의 검증 명령에 `ruff format --check .`를 추가하고 `mypy src/`를
`mypy src/ scripts/`로 고쳤다. 저장소 개요의 정제 파이프라인 경로도
`src/core/services/refinement/`로 바뀌었다.

계층별 문서 셋도 같은 작업에서 갱신했다.

- `src/collectors/AGENTS.md`: "lint 예외"라는 표현을 없앴다 — `T20`이 꺼진 것은 예외가 아니라
  이 계층의 로깅 방식이 stdout 진행 출력이라는 범위 정의다. 신규 소스 추가 6단계의
  `CONTENT_HASH_DEDUP_SOURCES` 개명도 반영했다.
- `src/core/AGENTS.md`: `services/`가 `collection/`·`refinement/` 두 하위 패키지로 나뉜 것과,
  새 파일을 어디에 만드는지 표의 경로를 갱신했다.
- `src/api/AGENTS.md`: `main.py`가 쓰는 기반 설비가 `logging_setup.py`와 `middleware/`에 있다는
  문장을 추가했다(`src/api/core/` 해체).

## 2026-09-19 — v1.0 진입점 문서 세트 신설

`docs/` 전수 정비가 끝난 뒤, "저장소를 처음 여는 에이전트가 무엇을 먼저 읽어야 하는가"에 대한
답이 저장소 안에 없었다. `docs/README.md`가 목차 역할을 하지만 문서 18종의 목차라서, 작업을
시작하기 전에 알아야 할 최소 집합(명령어, 어기면 CI가 막는 규칙, 끝내기 전 체크리스트)을 추리는
일이 매번 에이전트 몫이었다. 그 추리를 없애려고 진입점 문서를 만들었다.

- 루트 `AGENTS.md` — 저장소 개요, 실제로 동작하는 명령어 전체, 계층 의존 방향 표, 하드 규칙 12개
  (규칙 한 줄 + 검사 주체 + 상세 문서 링크), 작업 종료 전 체크리스트 7항목, 문서·커밋 규칙,
  문서 지도.
- 계층별 `AGENTS.md` 5개 — 그 폴더 안에서만 성립하는 판단 기준(책임, 하지 말 것, 새 파일을 어디에
  만드는지, 적용되는 검사, 관련 문서). `src/collectors/AGENTS.md`에는 신규 수집 소스 추가 11단계를
  단계 목록으로 넣었다.

**중복을 피한 방법**: 규칙 본문은 전부 `docs/`가 소유하고 `AGENTS.md`는 이름 + 한 줄 요약 + 링크만
갖는다. 루트는 저장소 전체, 계층 파일은 그 폴더 안의 판단만 담아 서로 겹치지 않게 했다.

**버전 헤더를 적용한 이유**: 이 여섯 파일은 생성물이 아니라 사람이 손으로 관리하는 규범 문서이고,
코드 구조가 바뀌면 함께 갱신돼야 한다. `docs/*.md`·루트 `README.md`와 같은 헤더 규격을 쓰면 갱신
누락이 날짜로 드러난다.

**정합성 장치**: 루트 `README.md`와 `docs/README.md`에서 `AGENTS.md`로 가는 링크를 추가하고,
`scripts/checks/external_refs.py`의 `DEFAULT_ROOTS`에 루트 `AGENTS.md`를 넣어 저장소 밖 참조 검사
대상에 포함시켰다(계층별 파일은 `src/` 아래라 이미 대상이었다). `.pre-commit-config.yaml`의
`external-refs` 훅 트리거 패턴에도 `AGENTS.md`를 추가했다.
