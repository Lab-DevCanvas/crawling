# `docs/ci-cd.md` 변경 이력

> 대응 문서: [`../docs/ci-cd.md`](../docs/ci-cd.md). 이 파일은 로그다 — 현재 CI/CD 구성과 검사
> 도구는 대응 문서를 본다.

## 2026-09-29 — v3.0 서버 검증의 버전 이력 컬렉션 오판정 수정

`server-verify`가 2026-09-02부터 거의 매일 실패해 GitHub Issue가 29건 쌓여 있었다. 원인은 데이터가
아니라 검증 스크립트였다 — 이름이 `raw_`로 시작하는 컬렉션을 전부 훑으면서 `raw_<source>_versions`
(버전 이력)까지 "`source_native_id`가 유일한가"로 검사했다. 이력은 같은 native_id로 여러 건이
쌓이는 것이 존재 이유이고, `RawRepository._ensure_indexes()`가 그 컬렉션에만 유니크가 아닌 인덱스를
만드는 것으로 이미 그 사실을 명시하고 있었다. 즉 **정상 동작을 매일 고장으로 보고**하고 있었다.

컬렉션을 두 종류로 가르고 각자의 불변식을 검사하게 바꿨다 — 최신본은 `source_native_id` 유일,
이력은 `(source_native_id, version)` 유일. 후자는 지금까지 아무도 검사하지 않던 축인데, 겹치면
롤백이 어느 버전을 복원할지 결정할 수 없으므로 실제로 검사할 값이 있다.

분류를 순수 함수로 떼어내 `tests/unit/test_verify_deployment.py`가 실제 DB 없이 고정한다. 이
스크립트에는 지금까지 테스트가 하나도 없었다 — 한 달간 거짓 경보를 울린 것이 그 대가다.

## 2026-09-27 — v2.9 저장 드라이버 목록을 단일 출처로 묶고 관계형 드라이버 추가

`"pymongo", "bson"`이 레이어 규칙 9곳에 되풀이돼 있었다. 저장소를 하나 더 쓰기로 했으므로
(docs/schema-redesign-plan.md) 그대로 두면 드라이버를 더할 때 아홉 곳을 고쳐야 하고 한 곳을
빠뜨려도 조용히 통과한다. `STORAGE_DRIVERS` 하나로 묶고 관계형 드라이버를 더했다.

테스트에 손으로 베낀 금지 목록(`_CORE_FORBIDDEN`)이 있던 것도 같이 없앴다 — 같은 파일에 이미
규칙표에서 목록을 꺼내는 헬퍼가 있었는데 쓰이지 않고 있었다. 위반 픽스처에 관계형 드라이버
import를 더해 검출을 실증했고, "infra 말고 모든 계층이 드라이버 전부를 금지하는가"를 보는
테스트를 새로 넣어 계층이 조용히 빠지는 것을 막았다.

## 2026-09-20 — v2.8 `deploy-gcp.yml`에 `permissions` 명시

"직전 성공 배포 커밋 조회" 스텝이 `Resource not accessible by integration (HTTP 403)`으로 실패했다.
이 워크플로만 `permissions` 블록이 없어 저장소 기본 권한(읽기 전용)을 받았는데, 그 스텝이 쓰는
Actions API는 `actions: read`를 요구한다. 토큰은 자동 발급이라 등록할 비밀값이 없고, 필요한 두
권한(`contents: read`, `actions: read`)만 명시해 최소 권한을 유지한다.

## 2026-09-20 — v2.7 lint에 `DTZ`(시간대 없는 날짜·시각 금지) 추가

시간대 없는 `date.today()`/`datetime.now()`를 lint에서 막는다. 개발 PC(KST)와 CI runner·배포
서버(UTC)의 시간대가 달라, 이런 호출은 하루 중 특정 구간에만 결과가 갈린다 — 실제로 collector
저장 테스트 2건이 CI에서만 실패했다. 별도 검사 스크립트를 만들지 않고 ruff 규칙군으로 켠 이유는
상대 임포트 금지(TID252)와 같다: ruff가 이미 보는 것을 중복 구현하지 않는다.

## 2026-09-20 — v2.6 경로 검사의 틈 메움, 무시 규칙 파일을 검사 범위에 포함

**경로 검사가 최상위 폴더를 뗀 표기를 보지 못했다.** `scripts/check_repo_paths.py`는 최상위
폴더명으로 시작하는 표기만 봤기 때문에 `core/services/x.py`처럼 앞을 생략한 인용은 낡아도
드러나지 않았다(실제로 `docs/architecture.md`에 그런 인용이 남아 있었다). 뗀 표기도 검출 대상에
넣되, 루트 기준 표기와 달리 "끝이 같은 파일이 저장소에 있는가"로 판정한다 — 저장소에 없는 폴더
이름으로 시작하는 표기(로컬 산출물·빌드 결과)는 저장소의 내용이 아니라 판정 대상이 아니다.
저장소 전수 대조로 드러난 낡은 인용 3건(collector docstring)도 함께 고쳤다.

**무시 규칙 파일을 검사 범위에 넣었다.** 이 문서는 검사 대상에 "루트 설정 파일"이 포함된다고
서술했지만 실제 저장소 경로를 적고 있는 `.gitignore`·`.dockerignore`는 두 검사기의 어느
`DEFAULT_ROOTS`에도 없었다 — 폴더를 옮기면 이 두 파일만 조용히 낡는다. 범위에 넣고 그때 드러난
위반(clone에는 없는 경로 인용 1건)은 이유를 적어 `KNOWN_ABSENT`에 등재했다.

생성물 드리프트 표에는 같은 어긋남을 pytest도 잡는다는 사실을 덧붙였다.

## 2026-09-20 — v2.5 환경변수 직접 읽기 검사 추가, 검사 범위 서술 정정

**검사 하나를 추가했다.** `scripts/check_env_access.py`(규칙 구현은 `scripts/checks/env_access.py`)가
`Settings` 밖에서 `os.environ`/`os.getenv`로 설정을 읽는 코드를 잡는다. `ast` 기반이라 문자열로만
그 이름을 언급하는 docstring은 위반이 아니다. CI 스텝과 pre-commit 훅(`env-access`), 위반 픽스처
테스트(`tests/unit/test_env_access.py` + `tests/fixtures/bad_env_access.py`)까지 함께 붙였다.

**검사 범위 서술이 사실과 달랐다.** 저장소 밖 참조 검사의 범위를 "커밋되는 텍스트 전부"라고
적고 있었지만 실제로는 `DEFAULT_ROOTS`가 정하는 목록이고, 거기에 없는 것들이 있다. 그대로 두면
다음 사람이 "검사 통과 = 저장소 전체가 깨끗"이라고 잘못 안심한다. 무엇이 대상이고 무엇이
대상이 아닌지, 그리고 **대상이 아닌 이유**를 표로 적은 "검사 범위" 절을 새로 뒀다.

## 2026-09-20 — v2.4 검사 커버리지 구멍 메우기

- "검사가 돈다 = 규칙이 지켜진다"고 읽히지만 실제로는 검사 밖이던 자리들을 메웠다.
- 레이어 import 검사가 `src/api/`의 `responses`·`params`·`errors`·`middleware`·`logging_setup.py`를
  보지 않았다. 문서가 규정하는 제약 중 import로 판정 가능한 것을 규칙으로 넣고(상태코드 상수와
  `Query`를 쓰는 `fastapi`는 정당한 사용이라 금지 목록에서 뺐다), 규칙이 성립하지 않는 조립
  지점(`main.py`·`deps.py`)은 이유와 함께 비대상으로 등록했다. 나아가 `src/` 아래에 규칙도 등록도
  없는 파일이 있으면 그 자체를 위반으로 보고하게 해, "빠진 것이 의도인지 누락인지 알 수 없는"
  상태가 다시 생기지 않게 했다. 위반은 0건.
- 저장소 밖 참조 검사가 `sdk/`와 루트 설정 파일을 보지 않았고 `.ts`/`.mjs`/`.json`도 대상이
  아니었다. 범위를 "커밋되는 텍스트 전부"로 넓히면서 드러난 위반 3건을 고쳤다.
- 저장소 안 경로 검사가 `sdk/`와 `pyproject.toml`을 보지 않아, per-file-ignore가 가리키는 파일이
  옮겨져도 아무 검사도 걸리지 않는 상태였다. 범위를 넓히며 드러난 낡은 경로 인용 1건을 고쳤다.
- 라우터 규칙 검사가 하위 폴더를 재귀하지 않아, 폴더 하나만 만들면 하드 규칙 5종이 통째로 꺼졌다.
  재귀로 바꾸고 그 동작을 테스트로 고정했다.
- 상대 임포트 금지가 규정만 있고 검사가 없었다 — ruff `TID252`로 강제한다. 위반은 0건.

## 2026-09-20 — v2.3 검사 이름을 낡지 않게 · 라우터 규칙 집합 단일화 · 작업 프로세스 용어 패턴 추가

- CI 스텝과 pre-commit 훅 이름이 실제로 도는 규칙을 일부만 나열해, 규칙이 늘 때마다 조용히
  낡았다. 개수나 목록 대신 규칙의 단일 출처 파일을 가리키는 이름으로 바꿨다.
- 라우터 검사의 "실행하는 규칙"과 "구현된 규칙"을 나눠 두던 두 집합을 하나로 합쳤다. 두 집합이
  다를 수 있다는 것은 곧 "위반이 남은 동안 규칙을 꺼둔다"는 유예 장치이고, 이는 규칙에 예외를
  만들지 않는다는 원칙과 충돌한다. `--rule`은 디버깅용으로만 남겼다.
- 레이어 import 검사에 `src/shared/`(다른 계층을 하나도 모른다)와 `src/api/presenters/`·
  `src/api/schemas/` 규칙을 추가했다 — 문서가 규정하지만 검사에는 없던 것들이다. 위반은 0건.
- 저장소 안 경로 검사가 최상위 폴더 목록을 손으로 들고 있어 이미 없는 이름이 남아 있었다.
  이제 커밋된 내용에서 읽는다.
- 저장소 밖 참조 검사에 저장소 밖 작업 프로세스 용어 패턴 5종을 추가했다(정확한 문자열은
  `scripts/checks/external_refs.py`가 단일 출처). `logs/`의 과거 기록을 먼저 저장소 안의 말로
  다시 쓴 뒤 켰고, 정상 용법(`백그라운드`, `10단계` 같은 표기)에 걸리지 않는 것을 회귀 케이스로
  고정했다.

## 2026-09-19 — v2.2 저장소 밖 설계 산출물 참조 패턴 추가

- `scripts/checks/external_refs.py`의 `PATTERNS`에 저장소 밖 설계 산출물을 가리키는 표현을 잡는
  패턴을 추가하고, 저장소 밖 결정권자 인용 패턴에도 표현 하나를 더했다(정확한 문자열은 그 파일이
  단일 출처다). 위반 픽스처(`tests/fixtures/bad_external_refs.md`)와 정상 용법 회귀 케이스
  (테스트 헬퍼 `_seed()`)를 짝으로 붙였다.
- 같은 성격의 저장소 밖 작업 프로세스 용어 몇 가지는 이번에 패턴으로 넣지 않았다 —
  `src/`·`scripts/`·`tests/`·`docs/`에는 이미 한 건도 없지만 `logs/`의 과거 기록에 66건이
  남아 있고, `logs/`는 검사 범위에서 빼지 않는다는 기존 방침을 유지했기 때문이다. 그 기록을
  다시 쓰는 작업이 끝나면 같은 자리에 패턴을 추가할 수 있다.

## 2026-09-19 — v2.1 저장소 안 경로 실재 검사 추가 · 커버리지 실측치 제거

- `scripts/check_repo_paths.py`(문서·주석이 인용한 저장소 안 경로가 실재하는지)를 CI 스텝·
  pre-commit 훅·정적 검사 스크립트 표에 추가했다.
- 커버리지 실측치(86%)를 본문에서 뺐다. 같은 숫자가 `.github/workflows/ci.yml` 주석에도 복제돼
  두 곳이 함께 낡고 있었고, 실제 값은 87.5%로 이미 어긋나 있었다. 이제 두 곳 다 "명령 출력이 최신
  사실"이라는 기존 방침만 적는다.

## 2026-09-19 — v2.0 유예 중이던 검사를 모두 켜고 "보류 중인 검사" 절을 없앰

`ruff format --check`, ruff `E501`, ruff `B904` 세 검사가 "구현은 돼 있으나 위반이 남아 CI에
연결하지 않은" 상태로 남아 있었다. 저장소가 "규칙에 예외를 만들지 않는다"(루트 `AGENTS.md`)를
선언하는 이상 유예 목록 자체가 규칙을 무력화하므로, 셋 다 실제로 켜고 그 절을 삭제했다.

- `ruff format .`를 저장소 전체에 한 번 적용하는 단독 커밋을 만든 뒤 `ruff format --check .`를
  `ci.yml` lint 스텝에 추가했다. pre-commit의 `ruff-format` 훅에 붙어 있던 "저장소 전체 일괄
  재포맷은 하지 않는다"는 주석도 지웠다.
- `E501`은 포매터와 기준이 달라서 걸리던 것이었다(포매터는 문자 수, E501은 표시폭으로 한글을
  2칸으로 센다). `ignore`에서 빼고 `[tool.ruff.lint.pycodestyle] max-line-length = 120`으로
  "사람이 쓰는 줄의 표시폭 상한"이라는 규칙을 명시했다. 일괄 포매팅 후 남은 위반 249건 중 120칸을
  넘던 30여 건은 문구를 줄이거나 줄을 나눠 해소했다(6개 collector에 복제돼 있던 period_status
  설명은 `src/collectors/period.py` 참고로 통일).
- `B904`는 `src/collectors/job/`의 9곳에 `from e`를 붙여 해소했다. 예외 메시지는 바뀌지 않아
  메시지 계약 테스트는 그대로 통과한다.
- mypy 대상에 `scripts/`를 넣었다(`mypy src/ scripts/`). 배포 검증·배치 실행 코드라 검사 대상이
  맞다. 걸린 12건은 `sys.stdout.reconfigure` 호출 형태 변경 등으로 고쳤고, `tests/`만 대상 밖으로
  남기되 그 근거를 `pyproject.toml` 주석에 규칙으로 적었다.

"보류 중인 검사" 절이 사라진 자리에는 줄 길이 값이 왜 둘인지를 설명하는 절만 남겼다.

## 2026-09-18 — v1.2 레이어 import 방향 검사를 CI·pre-commit에 연결

`src/core/services/`의 위반 7건을 Port 경유로 없애고 DB 연결을 `src/infra/db.py`로 옮겨 위반을
0으로 만든 뒤, `python scripts/check_layer_imports.py`를 `ci.yml`의 `test` 잡과 pre-commit 훅
(`layer-imports`)에 추가했다. 규칙표(`scripts/checks/layer_imports.py`의 `LAYER_RULES`)는 통과를
위해 한 줄도 느슨하게 만들지 않았다. "보류 중인 검사" 표에서 해당 행을 삭제하고, 직접 실행 목록의
"(보류 중)" 표기도 지웠다. `tests/unit/test_layer_imports.py`에 저장소 전체 위반 0건 테스트를 추가.

## 2026-09-18 — v1.1 `typed_response` 규칙과 raw 응답 모델 드리프트 훅 연결

라우터 규칙이 4종에서 5종이 됐다 — `typed_response`(반환 애너테이션 없음 / 타입 없는 `dict`·`Any`
반환 / `response_model=` 누락 금지). 앞선 두 규칙과 같은 순서를 밟았다: 마지막 위반이던
`GET /raw/{source}/{native_id}`의 `-> dict`를 판별 유니온 응답 모델로 바꿔 위반을 0으로 만든 뒤
`DEFAULT_RULES`에 넣었다. pre-commit에는 생성물 드리프트 훅 `raw-item-schemas-drift`를 추가해,
소스별 raw dataclass를 고치고 `scripts/gen_raw_item_schemas.py` 재생성을 잊은 채 커밋하는 것을
막는다(같은 누락은 CI에서도 `tests/unit/test_generated_raw_item_schemas.py`가 잡는다).

## 2026-09-18 — v1.0 라우터 규칙 2종을 CI에 연결, 문서 헤더를 버전 규격으로 정리

"보류 중인 검사" 표의 첫 줄(라우터 `response_construction`·`responses_doc`, 위반 11건)을 없앴다 —
라우터 5개를 presenter/responses 모듈로 옮겨 위반을 0으로 만든 뒤(`logs/layer-responsibilities.md`
같은 날짜 절 참고) `scripts/checks/router_rules.py`의 `DEFAULT_RULES`에 두 규칙을 추가했다. 이제
구현된 규칙 4종 전부가 CI `test` 잡과 pre-commit 훅에서 돈다 — pre-commit 훅 이름도 실제 검사
범위에 맞게 고쳤다. 남은 보류 검사(저장소 밖 참조, 레이어 import 방향, `ruff format --check`,
`E501`, `B904`)는 그대로다.

문서 머리말도 다른 표준 문서와 같은 `버전 · 최종 갱신` + `역할/범위` 두 줄 규격으로 맞추고, 이
문서에 처음으로 버전 `1.0`을 부여했다(서술 내용은 동일 — `docs/README.md`의 문서 작성 규칙 4).

## 2026-09-18 — 문서 신설: CI/CD·자동 검사 목차를 한곳으로

그전까지 CI 서술이 세 문서에 흩어져 있었다 — `docs/testing.md`가 `ci.yml`을, `docs/sdk.md`가
`sdk-publish.yml`·`server-verify.yml`을, `docs/deployment-gcp.md`가 `deploy-gcp.yml`을 각각
따로 설명했다. 그래서 "무엇이 자동으로 검사되는가"를 알려면 세 곳을 다 읽어야 했고, 트리거 조건
같은 같은 사실이 여러 곳에 중복돼 있었다. 워크플로 4개 + 로컬 검사 도구를 `docs/ci-cd.md` 한
문서로 모으고, 나머지 세 문서의 해당 서술은 링크로 대체했다.

같은 작업에서 도입한 툴링도 이 문서에 반영했다:

- `pyproject.toml` 신설(ruff/pytest/coverage/mypy 설정 통합, `mypy.ini` 삭제)
- `ci.yml`에 `ruff check`, 커버리지 게이트(`--cov-fail-under=84`, 실측 86%), `docs/api-reference.md`
  생성물 드리프트 검사 추가
- `deploy-gcp.yml`을 main push가 아니라 CI 성공(`workflow_run`)에 연결 — 그전에는 테스트가
  깨진 커밋도 그대로 배포됐다. `workflow_run`에는 `paths` 필터를 못 쓰므로, 기존 paths 필터의
  의도(서버 영향 변경일 때만 재배포)는 직전 성공 배포 커밋과의 diff 판정으로 옮겼다.
- `.pre-commit-config.yaml` 신설, `requirements-dev.txt` 분리
- 정적 검사기를 `scripts/checks/` 패키지로 나누고 규칙 3종(응답 모델 직접 생성 / 인라인
  `responses=` 문서화 / `raise HTTPException`)과 검사기 2종(저장소 밖 참조, 레이어 import 방향)
  추가

새 검사 중 현재 위반이 남아 있는 것들(라우터 규칙 2종 11건, 저장소 밖 참조 427건, 레이어 import
10건, `ruff format` 86개 파일, `E501` 516곳, `B904` 9곳)은 CI에 연결하지 않고 "보류 중인 검사"
표로 남겼다 — 켜면 즉시 빨간불이 되기 때문이다. 위반을 정리한 뒤 그 표의 방법대로 켠다.

## 2026-09-18 — v1.2 저장소 밖 참조 검사를 CI·pre-commit에 연결

"보류 중인 검사" 표에 있던 저장소 밖 참조 검사를 실제로 켰다 — `ci.yml`의 `test` 잡에 스텝을, `.pre-commit-config.yaml`에 `external-refs` 훅을 추가했다. 검사 패턴도 보강했다(저장소 밖 결정권자 인용, 다른 저장소·프로젝트 이름, 외부 협업 도구 페이지, 상위 경로 표기 추가). 검사 범위에 `logs/`·`cron/`·루트 `README.md`·`docker-compose.yml`을 포함시켰고, 패턴별 위반 픽스처를 `tests/fixtures/bad_external_refs.md`에 한 줄씩 추가해 오탐/미탐을 `tests/unit/test_external_refs.py`가 검증한다.

## 2026-09-19 — v1.3 `ci.yml` 스텝 표에서 빠져 있던 검사 1개 보완

`ci.yml`의 `test` 잡은 7개 스텝을 도는데 표에는 6행뿐이었다 — `python scripts/check_external_refs.py`
행이 없었다. 같은 문서의 "정적 검사 스크립트" 절과 pre-commit 훅 표에는 이미 들어 있어 문서 내부가
서로 어긋나 있던 상태다.
