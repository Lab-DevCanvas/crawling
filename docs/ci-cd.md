# CI/CD · 자동 검사 도구

> 버전: 1.3 · 최종 갱신: 2026-09-19
> 역할/범위: 이 저장소의 GitHub Actions 워크플로 4개가 각각 언제 무엇을 검사하는지, 그리고 같은
> 검사를 로컬에서 먼저 돌리는 방법(pre-commit, 정적 검사 스크립트, lint/타입/커버리지 설정)을
> 한곳에 모은다. "규격을 어기면 자동으로 걸리는" 장치의 단일 목차다. 각 검사가 강제하는
> **규칙 자체**는 여기서 정의하지 않는다 — 규칙 본문은 [`layer-responsibilities.md`](./layer-responsibilities.md),
> [`coding-standards.md`](./coding-standards.md), [`testing.md`](./testing.md)에 있고 이 문서는
> "그것을 무엇이 언제 검사하는가"만 다룬다.

## 워크플로 4개

| 워크플로 | 트리거 | 하는 일 |
|---|---|---|
| [`ci.yml`](../.github/workflows/ci.yml) | 모든 브랜치 push, PR | lint·테스트·커버리지·타입·레이어 규칙·생성물 드리프트 검사 + SDK 코드젠 검사 |
| [`deploy-gcp.yml`](../.github/workflows/deploy-gcp.yml) | `main`의 CI 성공 시(`workflow_run`) | 서버 영향 변경일 때만 GCP VM에 재배포 |
| [`sdk-publish.yml`](../.github/workflows/sdk-publish.yml) | `main`에 `openapi.json`/`sdk/**` push | TypeScript SDK 버전 판단 + npm 배포 |
| [`server-verify.yml`](../.github/workflows/server-verify.yml) | 매일 UTC 10:00 | 배포된 서버를 외부에서 상시 검증 |

### `ci.yml` — 머지 전 관문

`test` 잡이 아래를 순서대로 실행한다. 하나라도 실패하면 브랜치가 빨간불이 된다.

| 스텝 | 명령 | 잡는 것 |
|---|---|---|
| lint | `ruff check .` | 미사용 import, import 정렬, 낡은 문법, 버그 유발 패턴, 남은 `print` |
| 테스트 + 커버리지 | `pytest --cov=src --cov-fail-under=84` | 기능 회귀, 테스트 없는 코드 유입 |
| 타입 | `mypy src/` | 타입이 붙은 코드끼리의 실제 불일치 |
| 라우터 레이어 규칙 | `python scripts/check_router_schema_separation.py` | 라우터가 자기 책임 범위를 벗어난 것(구현된 규칙 5종 전부) |
| 레이어 import 방향 | `python scripts/check_layer_imports.py` | 도메인 계층이 저장 기술·HTTP를 import하는 것 등 레이어 간 역방향 의존 |
| 저장소 밖 참조 검사 | `python scripts/check_external_refs.py` | 문서·주석이 저장소 밖 자료를 근거로 삼지 않는지 |
| 생성물 드리프트 | `gen_api_docs.py` 실행 후 `git diff --exit-code docs/api-reference.md` | 스펙을 고치고 문서 재생성을 잊은 것 |

`sdk-codegen-check` 잡은 `sdk/`에서 `npm run codegen` + `tsc --noEmit`을 돌려, 새 엔드포인트를
추가하면서 SDK 매핑 등록을 빠뜨린 것을 머지 전에 드러낸다(실제 npm 배포는 하지 않는다).

커버리지 임계값 `84`는 현재 실측치(`src/` 기준 86%)보다 조금 낮게 잡은 값이다 — 리팩터로 인한
소수점 흔들림에는 통과하되, 테스트 없는 코드가 통째로 들어오면 실패한다.

### `deploy-gcp.yml` — 배포 게이트

`main`의 **CI가 성공했을 때만** 돈다(`workflow_run` + `conclusion == 'success'`). CI가 검증한 바로
그 커밋(`workflow_run.head_sha`)을 체크아웃해 배포하므로, 테스트가 깨진 커밋이 서버에 올라가지
않는다.

`workflow_run` 트리거에는 `paths` 필터를 쓸 수 없으므로, "서버 동작에 영향을 주는 변경일 때만
배포한다"는 조건은 워크플로 안의 판정 스텝이 대신한다 — 직전에 성공한 배포 커밋과 diff해서
`src/`·`scripts/`·`cron/`·`requirements.txt`·`Dockerfile`·이 워크플로 자신이 바뀌었을 때만
배포하고, 그 외(docs/logs/sdk 전용 변경)는 건너뛴다. 판단 기준이 될 직전 배포 기록이 없으면
건너뛰지 않고 배포한다 — 서버가 낡은 채로 남는 쪽이 불필요한 재시작보다 위험하기 때문이다.

실제 배포 동작에 필요한 GCP 서비스 계정·GitHub Secrets 사전 준비는
[`deployment-gcp.md`](./deployment-gcp.md)에 있다.

### `sdk-publish.yml` — SDK npm 배포

- 트리거: `main`에 `openapi.json` 또는 `sdk/**` 변경이 push될 때.
- 버전 판단: `sdk/scripts/semver-from-diff.mjs`가 `sdk/.openapi-snapshot.json`(직전 배포 시점의
  `openapi.json` 스냅샷)과 현재 `openapi.json`을 비교해 `major`(경로/필드 제거, optional→required,
  타입 변경) / `minor`(경로·필드 추가) / `patch`(그 외) / `skip`(변경 없음) / `initial`(최초 배포)을
  판단한다.
- 배포 방식은 **OIDC Trusted Publisher**(`id-token: write` 권한) — `NPM_TOKEN` 같은 장기 시크릿을
  두지 않는다. `npm ci` 전에 `npm install -g npm@11`로 npm을 올린다 — `setup-node@v4`+node 20이
  기본 번들하는 npm(10.x)은 OIDC 인증 교환을 지원하지 않고, `npm@latest`(12.x부터)는 `engines`가
  node `^22.22.2` 이상을 요구해 이 워크플로의 node 20 러너와 맞지 않는다. OIDC를 지원하는 첫
  버전대(11.5+)이면서 node 20과도 호환되는 11 계열로 고정해서 쓴다.
- **provenance(sigstore 서명)는 끈다**(`npm publish --provenance=false`) — OIDC 인증 자체는
  비공개 저장소에서도 되지만, provenance는 npm이 공개 저장소에만 지원한다. 이 저장소는 비공개라
  provenance를 켠 채로는 인증까지 통과해도 마지막 배포 단계에서 항상 거부된다. 저장소를 공개로
  전환하면 다시 켤 수 있다 — SDK 배포 편의만으로 결정할 사안이 아니라 별도 논의 대상이다.
- 배포 성공 후 워크플로가 `sdk/.openapi-snapshot.json`과 `sdk/README.md`를 갱신해 다시 커밋한다
  (커밋 메시지에 `[skip ci]`를 붙여 자기 자신을 재트리거하지 않는다).

배포가 실제로 성공하려면 사람이 1회 해야 하는 npm 쪽 사전 준비(최초 수동 publish, Trusted
Publisher 등록, 계정 2FA)가 있다 — [`sdk.md`](./sdk.md)의 "npm 배포 사전 준비" 절 참고.

### `server-verify.yml` — 배포된 서버 상시 검증

- 매일 UTC 10:00(= KST 19:00, 두 번째 crawling cron이 KST 18시에 끝난 뒤) 외부에서 실행된다 —
  VM 내부 cron이 아니라 외부에서 도는 이유: VM 자체가 죽으면 VM 내부 검증도 함께 멈추므로
  외부에서 감시해야 "서버가 죽었다"는 사실 자체를 알 수 있다.
- `scripts/verify_deployment.py`가 확인하는 것(하드 실패 — 실패 시 워크플로가 실패하고 GitHub
  Issue가 자동 생성됨):
  1. `GET /health` 200 확인
  2. `common_activities`에 최근 30시간 이내 `last_seen_at`을 가진 문서가 있는지(데이터가 계속
     쌓이는지 — cron이 멈췄으면 여기서 잡힌다)
  3. `common_activities`와 모든 `raw_*` 컬렉션에 저장 레벨 중복(동일 upsert 키 2건 이상)이 없는지 —
     `ActivityRepository`/`RawRepository`의 upsert 로직과 DB 유니크 인덱스가 실제로 작동하는지 실측
- 정보성 점검(실패시키지 않음, 로그만 남김): 제목이 같은데 `source`가 다른 문서 그룹을 찾아 보고한다.

## 로컬에서 먼저 돌리기

### 설치

```bash
pip install -r requirements-dev.txt   # 실행/테스트 의존성 + ruff + pre-commit
pre-commit install                    # 커밋할 때마다 자동 실행되게 훅 등록
```

`pre-commit install`을 한 번 해두면 `git commit` 때마다 [`.pre-commit-config.yaml`](../.pre-commit-config.yaml)의
훅이 돈다. 이미 있는 파일 전체에 한 번 돌려보려면 `pre-commit run --all-files`.

| 훅 | 대응하는 CI 스텝 |
|---|---|
| `ruff` / `ruff-format` | `ruff check .` |
| `mypy` | `mypy src/` |
| `router-layer-rules` | 라우터 레이어 규칙 검사 |
| `layer-imports` | 레이어 import 방향 검사 |
| `external-refs` | 저장소 밖 참조 검사 |
| `openapi-drift` / `api-docs-drift` / `source-enum-drift` / `raw-item-schemas-drift` | 생성물 드리프트 검사 |

드리프트 훅은 생성 스크립트를 다시 돌린다 — 결과 파일이 바뀌면 pre-commit이 커밋을 멈추므로,
바뀐 생성물을 그대로 `git add` 해서 다시 커밋하면 된다.

### 직접 실행

```bash
ruff check .                  # lint
ruff check --fix .            # 안전한 자동 수정(import 정렬 등)만 적용
ruff format <파일>            # 포매팅(저장소 전체 일괄 적용은 하지 않는다 — 아래 참고)
pytest                        # 테스트(설정은 pyproject.toml의 [tool.pytest.ini_options])
pytest --cov=src --cov-report=term-missing   # 커버리지 실측
mypy src/                     # 타입 검사
python scripts/check_router_schema_separation.py             # 라우터 규칙(CI가 켠 규칙 = 구현된 전부)
python scripts/check_router_schema_separation.py --rule inline_model  # 규칙 하나만 돌려보기
python scripts/gen_source_enum.py                            # 생성 Enum 재생성
python scripts/gen_raw_item_schemas.py                       # 소스별 raw 응답 모델 재생성
python scripts/check_external_refs.py                        # 저장소 밖 참조
python scripts/check_layer_imports.py                        # 레이어 import 방향
```

모든 도구 설정은 [`pyproject.toml`](../pyproject.toml) 한 파일에 있다(`[tool.ruff]`,
`[tool.pytest.ini_options]`, `[tool.coverage.*]`, `[tool.mypy]`). 도구별 설정 파일을 따로 두지
않는다 — 설정이 두 곳에 있으면 어느 쪽이 실제로 적용되는지 읽는 사람이 알 수 없기 때문이다.

## 정적 검사 스크립트

`scripts/checks/` 패키지가 규칙 구현을 갖고 있고, `scripts/check_*.py`가 CLI 진입점이다.

| 검사기 | 진입점 | 규칙 |
|---|---|---|
| 라우터 레이어 규칙 | `scripts/check_router_schema_separation.py` | 인라인 pydantic 모델 / 핸들러 안 응답 모델 생성 / 인라인 `responses=` 문서화 / `raise HTTPException` / 타입 없는 반환·`response_model=` 누락 |
| 저장소 밖 참조 | `scripts/check_external_refs.py` | 요구사항 관리 티켓 코드, 저장소 밖 문서·스프레드시트, 회차 번호가 붙은 인터뷰 참조, 저장소 밖 결정권자 인용, 다른 저장소·프로젝트 이름, 외부 협업 도구 페이지, clone하면 성립하지 않는 상위 경로 표기(패턴 목록의 단일 출처는 `scripts/checks/external_refs.py`의 `PATTERNS`) |
| 레이어 import 방향 | `scripts/check_layer_imports.py` | 레이어별 금지 import(각 모듈 docstring의 규칙표가 단일 출처) |

각 규칙에는 통과 케이스와 위반 픽스처 테스트가 `tests/unit/test_check_router_schema_separation.py`,
`tests/unit/test_external_refs.py`, `tests/unit/test_layer_imports.py`에 짝으로 붙어 있다.

## 보류 중인 검사 (구현은 돼 있으나 CI에 연결하지 않음)

현재 코드에 위반이 남아 있어 켜면 즉시 빨간불이 되는 검사들이다. 위반을 정리한 뒤 아래 방법으로
켠다.

| 검사 | 현재 위반 | 켜는 방법 |
|---|---|---|
| `ruff format --check` | 86개 파일 | `ci.yml`의 lint 스텝 뒤에 `ruff format --check .`를 추가한다. 켜기 전에 `ruff format .`로 한 번 일괄 포매팅하는 커밋이 필요하다 |
| ruff `E501`(줄 길이) | 516곳 | `pyproject.toml`의 `[tool.ruff.lint] ignore`에서 `E501`을 뺀다 |
| ruff `B904`(`raise ... from`) | 9곳(`src/collectors/job/`) | 같은 `ignore` 목록에서 `B904`를 뺀다 |

위반 개수를 지금 다시 세려면 위 "직접 실행"의 각 명령을 그대로 돌리면 된다 — 이 표의 숫자가
아니라 명령의 출력이 항상 최신 사실이다.

레이어 import 방향 검사도 여기 있었으나, `src/core/services/`의 위반 7건을 Port 경유로 바꾸고
DB 연결을 `src/infra/db.py`로 옮겨(배치 스크립트가 `src.api`를 import하지 않게) 위반을 0으로
만든 뒤 CI와 pre-commit에 연결했다.

라우터 규칙(`response_construction`·`responses_doc`)은 여기 있었으나, 라우터 5개를
presenter/responses 모듈로 옮겨 위반을 0으로 만든 뒤 `DEFAULT_RULES`에 추가해 켰다.
`typed_response`(타입 없는 반환/`response_model=` 누락 금지)도 같은 순서를 밟았다 — 마지막 위반이던
`GET /raw/{source}/{native_id}`의 `-> dict`에 판별 유니온 응답 모델을 만들어준 뒤 켰다. 이제
`scripts/checks/router_rules.py`가 구현한 규칙 5종 전부가 CI와 pre-commit에서 돈다.
