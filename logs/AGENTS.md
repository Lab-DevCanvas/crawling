# `AGENTS.md` 세트 변경 이력

> 대응 문서: 저장소 루트의 [`../AGENTS.md`](../AGENTS.md)와 계층별 `AGENTS.md` 5개
> ([`src/api`](../src/api/AGENTS.md), [`src/core`](../src/core/AGENTS.md),
> [`src/infra`](../src/infra/AGENTS.md), [`src/collectors`](../src/collectors/AGENTS.md),
> [`src/shared`](../src/shared/AGENTS.md)). 여섯 파일이 하나의 진입점 세트라 이력도 한 파일에 모은다.
> 이 파일은 로그다 — 현재 규범 자체는 대응 문서를 본다.

## 2026-10-01 — v1.3 도메인 / v1.1 infra AI 검색 책임 추가

도메인 검색 정책·색인 배치와 PostgreSQL·Google 어댑터의 책임을 반영했다.

## 2026-09-27 — v2.0 문서 지도에 스키마 개편 계획 추가

"데이터 스키마를 앞으로 어떻게 바꾸는가"를 찾는 자리를 지도에 넣었다. 현재 구조를 찾는 자리와
헷갈리지 않게 질문 문장을 미래형으로 적었다.

## 2026-09-20 — v1.9 하드 규칙 표에 KST 기준 날짜 규칙 추가

"지금/오늘"을 시간대 없이 구하는 것을 금지하는 규칙이 `ruff`의 `DTZ`로 강제되기 시작해, 하드 규칙
표에 한 줄과 담당 검사기를 적었다. 규칙 본문은 `docs/coding-standards.md` §8-1이 소유한다.

## 2026-09-20 — v1.8 임포트 접두사와 티켓 코드 서술을 실제 규칙 범위에 맞춤

"항상 `src.` 접두사"라고 적혀 있었으나 강제되는 규칙은 상대 임포트 금지(ruff TID252)이고,
`scripts.`·`tests.` 접두사 임포트도 정상이다. `scripts/checks/` 아래에 새 모듈을 만드는 사람이
이 문장만 보면 접두사를 틀리게 고를 수 있었다. 하드 규칙 표의 "티켓 코드"도 검사기가 실제로 잡는
범위(요구사항 관리 티켓 코드)로 좁혔다.

## 2026-09-20 — v1.7 검증 명령 목록을 CI와 일치, 규칙 표의 검사 범위 서술 정정

검증 블록이 "CI의 test 잡이 도는 것과 같은 순서·같은 명령"이라고 단언하면서 CI의 마지막 스텝인
생성물 드리프트 검사를 빠뜨리고 있었다. pre-commit을 설치하지 않은 사람이 이 목록대로만 돌리면
로컬은 전부 통과하고 CI에서만 빨간불이 된다. 드리프트 명령을 목록 끝에 더해 CI와 같게 맞췄고,
같은 드리프트를 pytest에서도 잡도록 `tests/unit/test_api_reference_docs.py`를 추가했다.

하드 규칙 표의 저장소 밖 참조 행이 검사 대상으로 회차가 붙은 인터뷰 인용을 적었지만 검사 패턴에
그 표기가 없어 표가 거짓이었다. 패턴에 그 두 표기를 더해 실제로 막게 하고, 표의 서술은 패턴
자신에 걸리지 않도록 "저장소 밖 인터뷰 기록"으로 바꿨다.

## 2026-09-20 — 루트 AGENTS.md v1.6

세 가지를 고쳤다.

**`os.environ` 규칙의 검사기가 틀려 있었다.** 하드 규칙 표가 "설정은 `Settings` 단일 진입점으로만
읽는다(`os.environ` 직접 읽기 금지)"의 검사기로 `tests/unit/test_env_example_alignment.py`를
지목했지만, 그 테스트는 `.env.example` 키 집합과 `Settings.model_fields`를 비교할 뿐 `os.environ`
사용은 전혀 보지 않는다. 그래서 규칙이 참이 아니었고 실제 위반(`scripts/verify_deployment.py`)이
남아 있었다. 규칙을 참으로 만드는 쪽을 택해 `scripts/check_env_access.py`를 새로 만들고, 표를 두
줄로 나눠 각 줄이 실제로 그것을 막는 검사기를 가리키게 했다.

**`.claude/`를 현재 상태 문서 목록에서 뺐다.** 저장소를 여는 개발 도구가 자기 동작을 설정하는
파일 묶음이라 이 저장소가 만드는 제품이 아니다 — 그런데 목록에 들어 있어서 문서 헤더 규격이
적용되는 것처럼 읽혔고, 동시에 어떤 자동 검사의 범위에도 없어 규칙과 검사가 어긋나 있었다.
예외를 적는 대신 적용 범위를 이유와 함께 명문화하는 쪽으로 정리했다(`docs/README.md`가 소유).

**이력 로그 체크리스트가 결정 불가였다.** "바꾼 문서마다 `logs/<같은 파일명>.md`"를 글자 그대로
따르면 `cron/README.md`의 로그는 `logs/README.md`인데 그 이름은 이미 `docs/README.md`의
로그다. 파일명 규칙을 `docs/README.md`가 소유하게 하고 체크리스트는 그쪽으로 넘겼다.

## 2026-09-20 — 루트 AGENTS.md v1.5 · `src/api` v1.3 · `src/collectors` v1.2

세 파일이 각각 다른 규칙 개정을 따라간 갱신이다.

- 루트 `AGENTS.md`: 하드 규칙 표의 docstring 행을 파일 성격별 세 서식으로 바꿨다
  (`docs/coding-standards.md` §6 개정 반영). 문서 규칙 절은 헤더 두 줄이 어느 문서에 적용되는지를
  나열하고, 이력 로그와 자동 생성 문서의 형식을 각각 한 줄로 덧붙였다. 상대 임포트 금지도 하드
  규칙 표에 한 행으로 올렸다 — ruff `TID252`가 이미 강제하고 있는데 표에 없었다.
- `src/api/AGENTS.md`: 산출물 목록 링크가 "신규 도메인" 표만 가리키고 있어, 기존 라우터에
  엔드포인트 하나만 붙이는 경우의 표(`docs/layer-responsibilities.md`)도 함께 가리키게 했다.
  레이어 import 검사 범위 서술도 네 폴더에서 `src/api/` 전 계층으로 넓혔다(검사기 쪽 변경 반영).
- `src/collectors/AGENTS.md`: 1단계 파일 경로를 `<site>.py`에서 `<source>.py`로 고치고(실제
  파일명은 source명 기준이다), source 네이밍을 `<site>_<category>`로 일반화했다. 8단계는
  `gen_source_enum.py` 하나만 적고 있었는데 실제로는 코드젠 4종이 전부 연쇄로 바뀌므로 넷을 모두
  적었다.

## 2026-09-20 — 루트 AGENTS.md v1.4 체크리스트에 라우터 등록 추가

작업 종료 전 체크리스트 3항목에 "라우터를 새로 만들었다면 `src/api/main.py`에 등록했는가"를
넣었다. 등록을 빠뜨리면 엔드포인트가 앱에 없고, 그러면 생성물도 바뀌지 않아 드리프트 검사가
조용히 통과한다 — 자동 검사가 잡지 못하는 종류의 누락이라 체크리스트가 유일한 방어선이다.

## 2026-09-20 — `src/api/AGENTS.md` v1.2 산출물 표 중복 제거

- "새 엔드포인트를 추가할 때 무엇을 만드는가"의 표를 지우고
  [`../docs/layer-responsibilities.md`](../docs/layer-responsibilities.md)의 "신규 도메인 …을
  추가할 때" 표로 링크만 하도록 바꿨다 — 같은 목록이 두 곳에 서로 다른 내용으로 있었고, 루트
  `README.md`가 소유 문서로 지목하는 쪽은 그 문서다.
- 그 표에 새로 들어간 `app.include_router(...)` 등록만 이 폴더에서도 한 문단으로 짚는다(등록
  누락은 드리프트 검사가 잡지 못하는 종류의 실패라서다).

## 2026-09-20 — v1.3 검증 명령 블록 정리 · shared 금지 import 명시

루트 `AGENTS.md`(v1.3), `src/api/AGENTS.md`(사실 정정).

- 검증 명령 블록이 "CI가 도는 것과 같은 순서"라면서 `pytest -q`와 커버리지 게이트를 나란히 적어
  무엇이 정식 관문인지 읽는 사람이 판단할 수 없었다. CI는 커버리지 게이트 하나만 돌리므로 그
  명령만 남기고, 디버깅용 명령(`--rule` 하나만 돌리기)은 "관문이 아니다"라고 표시해 따로 뺐다.
- 계층표의 shared 행이 "다른 계층 전부"라고만 적어 검사가 무엇을 막는지 알 수 없었다. 실제
  금지 import 목록을 적었다 — 같은 규칙이 이번에 `scripts/checks/layer_imports.py`에
  추가돼 CI가 강제한다.
- `src/api/AGENTS.md`: 없어진 `--all-rules` 옵션을 안내하고 있어 실행되지 않는 명령이 됐다.
  기본 실행으로 고치고, 레이어 import 검사가 이제 `presenters/`·`schemas/`까지 본다는 사실을
  반영했다.

## 2026-09-19 — v1.2 저장소 안 경로 검사 배선 · `--all-rules` 안내 정정 · 신규 절차 링크

루트 `AGENTS.md`(v1.2), `README.md`(v1.4), `src/core/AGENTS.md`(v1.2).

- 루트 `AGENTS.md`: `--all-rules`를 "구현된 전체 규칙"이라 안내해 기본값보다 넓은 것처럼 보였으나
  실제로 `DEFAULT_RULES`와 `ALL_RULES`는 같은 집합이라 두 명령의 출력이 같다 —
  `docs/ci-cd.md`의 올바른 서술("CI가 켠 규칙 = 구현된 전부")에 맞추고, 대신 실제로 쓸모 있는
  `--rule <이름>`(규칙 하나만 돌리기)을 안내한다. 명령어 목록과 하드 규칙 표에
  `scripts/check_repo_paths.py`를 추가했다.
- `README.md`: 신규 API 도메인 추가를 "4개 파일(schema/repository/service/router)"이라 적었으나
  실제 규격은 `docs/layer-responsibilities.md`의 9개 산출물이다 — 개수를 적지 않고 그 표로
  링크하게 바꿨다. `common_activities` 필드 추가 절차 링크도 함께 넣었다.
- `src/core/AGENTS.md`: "새 파일을 어디에 만드는가" 표에 `common_activities` 필드 추가 행을 넣고
  절차 본문은 `docs/mongodb-schema.md`가 소유하게 했다(상세는 문서, 진입 안내는 AGENTS).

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
