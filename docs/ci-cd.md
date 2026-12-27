# CI/CD · 자동 검사 도구

> 버전: 3.33 · 최종 갱신: 2026-12-27
> 역할/범위: 이 저장소의 GitHub Actions 워크플로 7개가 각각 언제 무엇을 검사하는지, 그리고 같은
> 검사를 로컬에서 먼저 돌리는 방법(pre-commit, 정적 검사 스크립트, lint/타입/커버리지 설정)을
> 한곳에 모은다. "규격을 어기면 자동으로 걸리는" 장치의 단일 목차다. 각 검사가 강제하는
> **규칙 자체**는 여기서 정의하지 않는다 — 규칙 본문은 [`layer-responsibilities.md`](./layer-responsibilities.md),
> [`coding-standards.md`](./coding-standards.md), [`testing.md`](./testing.md)에 있고 이 문서는
> "그것을 무엇이 언제 검사하는가"만 다룬다.

> 아래 장치가 **지금 실제로 도는지**는 [`limitations.md`](./limitations.md)가 소유한다 — 이 문서는 무엇이 어떻게 걸려 있는지를 말하고, 그것이 멈춰 있는지는 그쪽이 말한다.

## 워크플로 7개

**하나는 손으로만 돈다.** `n8n-wire.yml`에는 시계가 없다(`workflow_dispatch`뿐) — 마케팅을
켜려면 **가장 먼저** 사람이 한 번 돌려야 하는 걸음이다. `secrets-refresh.yml`은 하루 한 번
스스로 돌고 손으로도 돌린다.

목차가 그 둘을 빠뜨리고 있던 동안 "자동으로 다 돈다"고 읽을 수 있었고, 손으로 돌려야 켜지는
걸음은 아무도 돌리지 않으면 **아무것도 실패하지 않은 채로** 켜지지 않는다.

배포 변경 판정과 완료 검증은 [실제 실행 커밋 기준](./deployment-gcp.md#커밋-기준-배포)을 따른다.

| 워크플로 | 트리거 | 하는 일 |
|---|---|---|
| [`ci.yml`](../.github/workflows/ci.yml) | PR, `main` push | lint·테스트·커버리지·타입·레이어 규칙·생성물 드리프트 검사 + SDK 코드젠 검사 |
| [`deploy-gcp.yml`](../.github/workflows/deploy-gcp.yml) | `main`의 CI 성공 시(`workflow_run`), 손으로도 | 서버 영향 변경일 때만 GCP VM에 재배포. **손으로 실행하면** 같은 커밋이라도 다시 띄운다 — 비밀값만 바꿨을 때 쓴다 |
| [`sdk-publish.yml`](../.github/workflows/sdk-publish.yml) | `main`의 CI 성공 시(`workflow_run`) | TypeScript SDK 버전 판단 + npm 배포 |
| [`server-verify.yml`](../.github/workflows/server-verify.yml) | 매일 UTC 10:00, **배포 직후**(`workflow_run`), 손으로도 | 배포된 서버를 외부에서 상시 검증 — 시계에만 맡기면 방금 올린 것이 실제로 서 있는지 최대 하루 뒤에 안다 |
| [`secrets-refresh.yml`](../.github/workflows/secrets-refresh.yml) | 매일 UTC 09:15, 손으로도 | 비밀값 저장소의 값을 기계들에 다시 내려 준다 |
| [`n8n-wire.yml`](../.github/workflows/n8n-wire.yml) | **손으로만**(`workflow_dispatch`) | n8n에 발행 워크플로를 넣고 켠다 — 마케팅을 켜려면 **가장 먼저** 해야 한다 |
| [`threads-token.yml`](../.github/workflows/threads-token.yml) | 주 1회(UTC 월 18:40), 손으로도 | Threads의 긴 토큰을 갱신해 비밀값 저장소에 덮어쓴다 — 그 토큰은 60일이면 끊기고, 끊긴 날 보이는 것은 그날의 발행 한 건이 실패하는 것뿐이다 |

### `ci.yml` — 머지 전 관문

`test` 잡이 아래를 순서대로 실행한다. 하나라도 실패하면 브랜치가 빨간불이 된다.

#### 언제 도는가 — 한 커밋에 판정은 하나다

- 가지의 커밋은 **`pull_request`가** 본다. 그쪽이 **합친 결과**를 보므로 머지 판정에 맞다 —
  가지 끝만 통과하고 합치면 깨지는 경우를 잡는다.
- `push`는 **`main`만** 본다. 그 성공이 배포를 깨운다(`deploy-gcp.yml`의 `workflow_run`).
- 같은 가지에 연달아 밀면 앞의 실행을 버린다(`concurrency`). `main`은 예외다 — 버린 실행은
  **배포가 일어나지 않은 상태**를 만들고, 아무것도 실패하지 않았으므로 알림이 없다.

전에는 `push`가 모든 가지를 보아서 PR이 열린 가지의 커밋마다 CI가 **두 번** 돌았다. 비용이
두 배인 것보다 나쁜 것은 신호가 흐려지는 것이었다: 같은 검사 이름이 한 실행에서는 초록, 다른
실행에서는 빨강으로 보여 "전부 통과했는가"에 답할 수 없다.

남는 구멍: PR을 아직 열지 않은 가지는 검사를 받지 않는다. 그 작업은 PR을 여는 순간 한꺼번에
검사받고, PR 없이는 `main`에 닿을 길이 없다. 기계가 보는 자리는
`tests/unit/test_workflow_ordering.py`다.

표가 아니라 **`.github/workflows/ci.yml`이 실제 목록을 소유한다** — 이 표는 그것을 사람이 읽을
수 있게 옮긴 것이다. 한동안 이 표가 관문 아홉 개를 빠뜨리고 없는 스텝 하나를 적은 채로 있었고,
"자동 검사의 단일 목차"라 자임한 문서가 그 상태였던 것이 더 나빴다. 같은 대조를 기계가 보는
자리는 `tests/unit/test_agents_md_gate_list.py`(AGENTS.md ↔ ci.yml)다.

| 스텝 | 명령 | 잡는 것 |
|---|---|---|
| lint | `ruff check .` | 미사용 import, import 정렬, 낡은 문법, 버그 유발 패턴, 줄 길이, `raise ... from` 누락, 남은 `print`, 상대 임포트, 시간대 없는 날짜·시각 |
| 포매팅 | `ruff format --check .` | 포매터를 돌리지 않고 커밋된 코드 |
| 두 앱의 라우터 등록 | `tests/unit/test_router_registration.py`(pytest) | 운영 API와 **평가 작업대** 어느 쪽에도 등록되지 않은 라우터, 그리고 운영 공개 스펙에 작업대 경로가 새는 것. 전용 스텝이 아니라 아래 pytest 안에서 돈다 |
| 테스트 + 커버리지 | `pytest --cov` 후 `coverage report --include=... --fail-under=...`를 폴더별로 | 기능 회귀, 테스트 없는 코드 유입 |
| 타입 | `mypy src/ scripts/ dags/` | 타입이 붙은 코드끼리의 실제 불일치 |
| 라우터 레이어 규칙 | `python scripts/check_router_schema_separation.py` | 라우터가 자기 책임 범위를 벗어난 것(구현된 규칙 전부 — 규칙 집합은 하나뿐이다) |
| 레이어 import 방향 | `python scripts/check_layer_imports.py` | 도메인 계층이 저장 기술·HTTP를 import하는 것 등 레이어 간 역방향 의존 |
| 저장소 밖 참조 검사 | `python scripts/check_external_refs.py` | 문서·주석이 저장소 밖 자료를 근거로 삼지 않는지 |
| 선언되지 않은 묶음 검사 | `python scripts/check_declared_deps.py` | 직접 들여오는 바깥 묶음이 모두 requirements에 선언돼 있는지 |
| 문서 신선도 검사 | `python scripts/check_doc_freshness.py` | 고친 문서가 판 머리말을 함께 올렸는지 — 모양만 맞고 날짜가 뒤처진 문서를 다음 사람이 현재 사실로 읽는다 |
| 막힘 문서 길 검사 | `python scripts/check_limitations_pointer.py` | 입구 문서들이 `limitations.md`를 가리키는지 — 소유자만 알고 입구는 모르면, 입구만 읽은 사람이 잘못된 전제로 일한다 |
| 저장소 안 경로 실재 검사 | `python scripts/check_repo_paths.py` | 문서·주석이 인용한 저장소 안 경로가 실재하지 않는 것(구조를 옮기고 인용을 안 고친 것) |
| 환경변수 직접 읽기 검사 | `python scripts/check_env_access.py` | `Settings` 밖에서 `os.environ`/`os.getenv`로 설정을 읽는 것(그 키는 `.env.example`에 나타나지 않는다), 그리고 `.env`를 모듈 바닥에서 올리는 것(불러오기만 해도 프로세스 환경이 바뀐다) |
| 토큰 추출 단일 지점 | `python scripts/check_token_transport.py` | `src/api/` 안에서 요청 헤더를 직접 들여다보는 것. 동작 테스트는 응답이 같으면 통과하므로 **지금 토큰을 어떻게 꺼내는가**를 보지 못한다 — 추출이 흩어진 상태는 TLS가 생겨 쿠키로 옮기려 할 때 비로소 드러나고, 그때 한 곳을 빠뜨리면 그 경로만 옛 방식으로 남는다 |
| 수집 예약 중복 | `python scripts/check_duplicate_schedule.py` | 같은 일을 OS cron과 DAG가 **동시에** 깨우는 것. 둘이 함께 돌면 같은 소스를 두 번 긁고, 그 중복은 실패가 아니라 조용한 낭비로 남는다 |
| 수집 경로 동일성 | `python scripts/check_collection_parity.py` | 수집을 깨우는 두 경로(cron·DAG)가 서로 다른 명령·다른 상한으로 갈라진 것 |
| 색인 경로 동일성 | `python scripts/check_index_parity.py` | 색인을 깨우는 경로들이 갈라진 것 — 한쪽만 고치면 "고쳤는데 그대로"가 된다 |
| 재시도 정책 | `python scripts/check_retry_policy.py` | 선언한 재시도 정책과 어긋난 DAG — 재시도의 소유권이 저장소에 있는 자리에 오케스트레이터 재시도를 겹치면 같은 실패가 두 번 세어진다 |
| 등록 누락 | `python scripts/check_registration.py` | 새 구조물(폴더·DAG·비밀값·런타임 선언)을 만들고 **등록할 자리**에 적지 않은 것. 등록 자리가 여러 곳이라 사람이 기억하던 일을 기계로 옮긴 자리다 |
| 문서 헤더·이력 로그 서식 | `python scripts/check_doc_format.py` | 문서 머리말과 `logs/` 이력 항목의 서식이 규격에서 벗어난 것 |
| 프로필 최소수집 | `python scripts/check_profile_minimization.py` | 받지 않기로 한 값(주민등록번호·계좌·증빙서류 등)의 이름이 계정 계열 **선언**에 들어온 것. 입력 거절은 들어온 이름을 보는 것이고 애초에 그런 자리를 만드는 것은 막지 못한다 — 자리가 생기면 값을 넣는 경로도 곧 생긴다. 금지 이름 목록은 도메인이 소유하고 검사기는 그것을 읽는다 |
| 제품 분석 이벤트 선언 | `python scripts/check_product_events.py` | 외부 분석 서비스로 보내는 이벤트가 선언(`pipelines/product_events.toml`)과 다른 것 — 선언에 없는 이름·속성, 변수로 넘긴 이름, 보내는 코드가 없는 선언, 문서의 이벤트 표에 없는 이벤트 |
| 콘솔 출력 인코딩 가드 | `python scripts/check_console_encoding.py` | 한국어를 출력하는 스크립트가 출력 인코딩을 고정하지 않은 것 — 리눅스 CI에서는 절대 터지지 않고 **UTF-8이 아닌 로컬 콘솔에서만** 깨지므로, 고치는 사람 없이 들어와 "정상인데 빨간불"인 훅이 된다 |
| 배포 서버 주소 단일 출처 | `python scripts/check_server_address.py` | 여러 자리가 각자 들고 있는 배포 서버 주소가 서로 어긋난 것, 또는 등록되지 않은 새 자리가 주소를 든 것. 주소는 고정 IP가 아니라 바뀌는데, 빠뜨린 자리 중 가장 나쁜 곳은 패키지로 배포되는 SDK의 기본 주소다 — 그쪽은 FE가 설치한 뒤에 드러난다 |
| 워크플로의 비밀값 직접 사용 | `python scripts/check_workflow_secrets.py` | 워크플로가 `secrets.<이름>`으로 비밀값을 직접 꺼내 쓰는 것. 그러면 같은 값이 두 곳에 살고, 어긋났을 때 어느 쪽이 쓰였는지 추적할 수 없다. 허용되는 것은 비밀값 저장소 접속용 부트스트랩과 배포 수단 자격증명뿐이다 |
| Infisical 비밀값 키 정합 | `python scripts/check_infisical_parity.py` | 저장소가 요구하는 비밀값 키가 Infisical에 **없는 것과 있지만 비어 있는 것**. 비밀값의 단일 출처가 Infisical이 되면서 **키 하나가 빠져도 아무것도 터지지 않게** 됐다 — 그 키를 쓰는 기능만 조용히 꺼진 채 배포가 성공한다. 자격증명이 없는 실행(포크 PR)에서는 건너뛴다 |
| 관계형 스키마 검증 | 격리된 PostgreSQL을 띄워 스키마를 적용 | 선언한 스키마가 실제 데이터베이스에 적용되지 않는 것. mongomock 기반 테스트로는 닿지 않는 자리다 |
| 생성물 드리프트 — 조합 선언 | `python scripts/gen_variants_reference.py --check` | 조합 선언(`pipelines/variants.toml`)을 고치고 `docs/rag-variants-reference.md` 재생성을 잊은 것 |
| 생성물 드리프트 — 구조 선언 | `python scripts/gen_deployment_overview.py --check` | `deploy/topology.toml`을 고치고 `docs/deployment-overview.md` 재생성을 잊은 것 |
| 생성물 드리프트 — 정책 선언 | `python scripts/gen_observability_policy.py --check` | `deploy/observability.toml`을 고치고 `docs/observability-policy.md` 재생성을 잊은 것 |
| 생성물 드리프트 — API 문서 | `gen_api_docs.py` 실행 후 `git diff --exit-code docs/api-reference.md` | 스펙을 고치고 문서 재생성을 잊은 것(같은 드리프트를 `tests/unit/test_api_reference_docs.py`도 잡으므로 pytest만 돌려도 드러난다) |
| 평가 지표 레퍼런스 드리프트 | `tests/unit/test_evaluation_reference_docs.py`(pytest) | 지표 선언(`pipelines/evaluation_metrics.toml`)을 고치고 `python scripts/gen_evaluation_report.py`로 `docs/evaluation-reference.md` 재생성을 잊은 것. 별도 워크플로 단계 없이 pytest가 잡는다 |

`sdk-codegen-check` 잡은 `sdk/`에서 `npm run codegen` + `tsc --noEmit` + `npm test`를 돌리고, 이어서
`git diff --exit-code README.md`로 **코드젠된 README가 커밋된 것과 같은지**까지 본다. 새 엔드포인트를
추가하면서 SDK 매핑 등록을 빠뜨린 것과, 스펙이 바뀌었는데 README를 재생성하지 않은 것을 머지 전에
드러낸다(실제 npm 배포는 하지 않는다).

`openapi.json` 자체가 현재 코드와 어긋났는지는 이 잡이 아니라 `tests/unit/test_openapi_spec.py`가
본다 — 이 잡은 **커밋된 `openapi.json`을 입력으로 쓰므로** 그 파일이 낡았다는 사실 자체는 구조적으로
알 수 없다. 두 게이트의 책임이 그렇게 갈려 있다.

커버리지 게이트는 **`src/`와 `scripts/`를 따로 판정한다.** 하나로 합치면 평균이 되어 한쪽이
나빠지는 것을 다른 쪽이 가린다. 대상 폴더의 단일 출처는 `pyproject.toml`의
`[tool.coverage.run] source`이고, 하한 수치는 `.github/workflows/ci.yml`의 `--fail-under`에 있다.

`src/` 하한은 실측치보다 조금 낮게 잡은 값이다 — 리팩터로 인한 소수점 흔들림에는 통과하되,
테스트 없는 코드가 통째로 들어오면 실패한다.

`scripts/` 하한도 지금은 `src/`와 같다. **실측을 방어선으로 고정해 더 내려가는 것만 막고,
테스트를 더할 때마다 하한을 함께 올린다** — 올리지 않으면 새로 들어온 코드가 통째로 덮이지
않은 채 하한을 통과한다. 실제로 평가 진입점 55문장이 그렇게 통과했다. `scripts/`를 대상에 넣은 이유: 서버에서
실제로 도는 코드이므로 타입 검사는 진작부터 대상이었는데 커버리지만 보지 않아 저장소 자신의
판단과 어긋나 있었고, 그 결과 배포 검증 스크립트가 테스트 0개로 들어와 한 달간 거짓 경보를
울릴 수 있었다.

`scripts/` 하한이 재는 것은 **판정·실행 로직**이다. 정적 검사기의 CLI 껍데기
(`scripts/check_*.py`)는 측정 대상에서 빠진다(`pyproject.toml`의 `[tool.coverage.run] omit`) —
그 파일들이 하는 일은 `scripts/checks/`의 판정 함수를 부르고 결과를 출력하고 종료 코드를 정하는
것뿐이고, 판정 자체는 그 모듈이 갖고 커버리지도 그쪽에서 측정된다. 문장의 대부분이 import와
`sys.path` 조정이라 **모듈을 import만 해도 숫자가 올라가므로**, 넣어 두면 아무것도 증명하지 않고
하한을 올릴 수 있는 통로가 된다. 유예가 아니라 적용 범위 정의다.

껍데기가 조용히 썩는 것(종료 코드 뒤집힘, stderr 대신 stdout, 출력 누락, `main()` 반환값을
종료 코드로 내보내지 않는 것)은 하한이 아니라 `tests/unit/test_checker_cli_contract.py`가 막는다.
그 테스트는 `scripts/check_*.py`를 glob으로 모아 전부 돌리므로 검사기를 새로 만들면 등록을
빠뜨릴 수 없다 — 제외와 그 테스트는 서로 모순이 아니다. 테스트가 계약을 지키고, 제외는 하한이
부풀지 않게 한다.

**현재 실측치는 문서에 적지 않는다**(적는 순간 다음 커밋부터 낡는다) — `pytest --cov`의 출력이
최신 사실이다.

### `ci.yml`의 `dag-parsing` 잡 — DAG가 올라가고 회차가 흐르는지

오케스트레이터 환경에서만 돌 수 있어 **별도 잡**이다. 환경을 가르는 이유는 의존성이다:
오케스트레이터를 설치하면 `fastapi`가 `requirements.txt`가 고정한 버전보다 낮아지고, 그 버전은
생성되는 API 스펙에 직접 영향을 준다 — 한 환경에 넣으면 **아무 코드 변경 없이 생성물이 달라진다.**

| 스텝 | 잡는 것 |
|---|---|
| 오케스트레이터 설치 | — |
| 오케스트레이터가 실제로 올라왔는지(`import`) | **관문이 가짜가 되는 것.** 아래 확인은 오케스트레이터가 없으면 건너뛰므로, 설치가 실패해도 초록으로 통과한다 |
| 회차 연기 이미지 빌드 | — |
| 연기 이미지가 실제로 만들어졌는지(`image inspect`) | 같은 이유. 빌드가 실패해도 건너뛰며 통과한다 |
| `pytest tests/dags` | 올라가지 않는 DAG, **흐르지 않는 그래프** |
| 건너뛴 확인이 있으면 실패 | 전제 둘이 통과했는데도 **아무것도 돌지 않은 상태** |

**왜 회차를 돌려 보는가**: 파싱 확인은 파일이 읽히고 DAG가 등록되는지만 본다. 그래프가 끝까지
흐르는지는 돌려 봐야 알고, 실제로 단위 테스트·타입 검사·검사기가 전부 초록인 상태에서 둘이
숨어 있었다 — 판정 작업이 물려받은 재시도 때문에 **회차가 끝나지도 실패하지도 않았고**, 성공한
수집의 출력을 버려 **0건을 가져온 소스가 성공과 구별되지 않았다.**

**연기 이미지**(`tests/dags/stub/`)는 아무 데도 접속하지 않고 진짜 진입점의 출력 모양만 흉내낸다.
진짜 수집 이미지로 돌리면 소스 사이트에 요청이 나가고 저장소에 쓰므로 매번 돌릴 수 없고,
돌리지 못하는 관문은 관문이 아니다. 빌드 맥락이 저장소 뿌리인 이유는 그 Dockerfile에 있다 —
콘솔 출력 가드를 복사하지 않고 가져온다.

로컬에서 돌리려면 컨테이너 실행 수단이 필요하다:

```bash
pip install -r requirements-airflow.txt pytest   # 이 저장소의 환경과 섞지 않는다(별도 venv)
docker build -t taco-collector-stub -f tests/dags/stub/Dockerfile .
PYTHONPATH=. python -m pytest tests/dags -q --noconftest
```

### `ci.yml`의 `orchestrator-memory` 잡 — 메모리 예산

오케스트레이터 이미지를 운영과 같은 상한으로 띄워 유휴 사용량이 60% 이하이고 스케줄러가 건강한지 본다
(`tests/deploy/measure_orchestrator_memory.sh`). 구성요소 목록은 단위 테스트가 보지만 실제 사용량은 띄워
봐야 안다.

### 재발 방지 대응표 — 2026-11 수집 정지 사고

사고에서 드러난 결함마다 그것을 잡는 자리를 적는다. 이 표에 자리가 없는 결함은 다시 난다.

| 결함 | 막는 자리 | 언제 |
|---|---|---|
| 운영 컨테이너에서 검증 명령을 돌림 | `tests/unit/test_orchestrator_components.py`(저장소 스크립트 안), [운영 규칙](./airflow-operations.md) | CI |
| 끝나지 않는 회차가 예정을 막음 | 모든 DAG의 회차 상한(`tests/unit/test_dag_thinness.py`) | CI, 운영 |
| 오케스트레이터 메모리 부족 | `orchestrator-memory` 잡, `tests/unit/test_orchestrator_components.py` | CI |
| 작업이 죽어 결과가 사라짐 | 결과 없는 소스를 실패로 판정(`tests/unit/test_orchestration_containers.py`) | 회차 |
| 배포가 실행 중 회차를 끊음 | 끝나기를 기다리는 배포(`tests/deploy/test_deploy_rehearsal.py`) | 배포 |
| 일일 한도를 넘겨 요청 | 남은 한도 헤더에서 중단(`tests/unit/test_detail_atomicity.py`) | CI |
| 상세 없는 항목 저장, 버전 증가 | 원자 저장 테스트(수집기 등록과 연동, `tests/unit/test_detail_atomicity.py`) | CI |
| 사이트 구조 변경으로 상세 전부 실패 | 대상 전부 실패면 `FAILED`로 빨간불 | 회차 |
| 요약이 비어 제목만 보임 | 외부 검증의 요약 비율 점검 | 매일 |
| 순환 수집이 굳음 | 외부 검증의 순환 점검 | 매일 |
| 원문 구조 변경으로 필드 하나만 빔 | 외부 검증의 상세 필드 채움률 점검 | 매일 |
| MongoDB 첫 연결 지연으로 소스 유실 | 배치 선택 제한과 저장 재시도(`tests/unit/test_collection_reliability.py`) | CI |
| 로그에 평문 키 | 비밀값 제거 스트림(`tests/unit/test_collection_reliability.py`) | CI |
| 문서가 낡은 상태를 말함 | `tests/unit/test_collection_state_in_docs.py` | CI |

**기계가 막지 못하는 것**: 사람이 운영 컨테이너에 직접 접속해 검증 명령을 치는 일은 규칙으로만 막는다.
그래도 회차 상한이 그 결과를 끊는다. 실패는 Discord 알림으로도 온다.

### `deploy-gcp.yml` — 배포 게이트

**오케스트레이터(Airflow)는 코드가 바뀌었을 때만 이 워크플로가 교체한다.** 손으로만 올리면 저장소의 DAG와
돌고 있는 DAG가 소리 없이 갈라진다. 실행 중인 회차는 끝나기를 기다린다. 기계와 방화벽을 새로 만드는
일과 권한을 넓히는 일은 자동으로 하지 않는다 — 그때는 사람이 `scripts/gcp_deploy_airflow.sh`를 직접 돌린다.
세 배포 스크립트가 각각 무엇을 하는지는 [Airflow 운영](./airflow-operations.md) "배포 경로"가
소유한다.

그래서 **배포 판정 경로에 `dags/`가 없는 것이 맞다** — 그 파일은 API 서버의 동작에 영향을 주지
않는다. 반대로 `pipelines/`는 **있어야 한다**: 그 안의 변형 선언을 API가 요청마다 읽으므로,
빠지면 선언만 바꾼 커밋이 배포되지 않고 서버가 옛 조합으로 계속 돈다(실제로 빠져 있었다).

`main`의 **CI가 성공했을 때만** 돈다(`workflow_run` + `conclusion == 'success'`). CI가 검증한 바로
그 커밋(`workflow_run.head_sha`)을 체크아웃해 배포하므로, 테스트가 깨진 커밋이 서버에 올라가지
않는다.

`workflow_run` 트리거에는 `paths` 필터를 쓸 수 없으므로, "서버 동작에 영향을 주는 변경일 때만
배포한다"는 조건은 워크플로 안의 판정 스텝이 대신한다 — 실행 중인 컨테이너의 커밋과 diff해서
`src/`·`scripts/`·`cron/`·`pipelines/`·`deploy/rag-maintenance/`·`requirements.txt`
·`requirements-dev.txt`·`Dockerfile`·`.env.example`·`docker-compose.rag-gcp.yml`·이 워크플로
자신이 바뀌었을 때만 배포하고, 그 외(`docs/`·`logs/`·`sdk/`만 바뀐 변경)는 건너뛴다.
경로 목록의 단일 출처는 `scripts/should_deploy.sh`다 — 여기 적힌 것은 그 목록의 설명이다. 실행 중인 컨테이너의 커밋을 알 수 없으면
건너뛰지 않고 배포한다 — 서버가 낡은 채로 남는 쪽이 불필요한 재시작보다 위험하기 때문이다.

**손으로 실행하는 길**(`workflow_dispatch`)은 경로 판정을 건너뛰고 항상 배포한다. 컨테이너는 뜰 때만
환경을 읽으므로, 비밀값 저장소에 키를 넣은 뒤 실행 중인 API가 그 값을 쓰게 하는 방법이 이것이다. `main`이
아니거나 그 커밋의 CI가 통과하지 않았으면 거절한다. 그 결과를 읽으려고 `permissions`에 `actions: read`를
둔다.

배포 스텝 앞에 **비밀값을 Infisical에서 받아 실행 환경으로 내보내는 단계**가 있다
(`scripts/export_infisical_env.py --environment prod`). 내보내기 전에 값을 로그에서 가리라고 먼저
지시한다 — Infisical에서 받은 값은 등록된 저장소 비밀값이 아니어서 자동으로 가려지지 않는다.

그다음부터 그 값은 평범한 환경변수이므로 **배포 스크립트는 Infisical을 모른다.** 자격증명이 없으면
그 단계는 아무것도 하지 않고 통과하고, 배포는 환경에 이미 있는 값으로 돈다. 어떤 값이 어디에
사는지는 [`secrets-and-config.md`](./secrets-and-config.md)가 소유한다.

실제 배포 동작에 필요한 GCP 서비스 계정·GitHub Secrets 사전 준비는
[`deployment-gcp.md`](./deployment-gcp.md)에 있다.

### `sdk-publish.yml` — SDK npm 배포

- 트리거: **`main`의 CI가 성공했을 때**(`workflow_run`). 이전에는 push에 직접 걸려 있어서, 테스트가
  깨지는 커밋이 main에 들어가도 그와 무관하게 SDK가 배포됐다 — 한번 올라간 패키지 버전은 되돌리기가
  어렵고 그걸 설치한 FE로 곧장 번지므로, 배포 서버 쪽과 같은 방식으로 CI 뒤에 세웠다. CI가 검증한
  바로 그 커밋(`workflow_run.head_sha`)을 체크아웃한다.
- `workflow_run`에는 경로 필터를 쓸 수 없지만 필요가 없다 — 아래 버전 판단이 "직전 배포 이후 실제로
  바뀐 것이 있는가"를 스냅샷으로 보고 없으면 `skip`한다. 경로 필터보다 정확한 기준이다.
- 버전 판단: `sdk/scripts/semver-from-diff.mjs`가 두 스냅샷을 본다.
  - `sdk/.openapi-snapshot.json`(직전 배포 시점의 `openapi.json`)과 현재 스펙을 비교한다. 참조
    (`$ref`)가 가리키는 스키마까지 따라 들어가 비교한다.
    - `major` — 경로·오퍼레이션 제거, 필드 제거, optional→required, 타입/enum 변경,
      새 required 파라미터·**필드** 추가, **기존 응답 상태코드 제거 또는 그 본문 스키마 변경**
    - `minor` — 새 경로·오퍼레이션 추가, 새 옵셔널 필드·파라미터 추가, 새 응답 상태코드 추가
    - `patch` — 그 외(설명 문구 등)

    **응답 비교와 "새 required 필드"는 나중에 더해졌다.** 그전에는 성공 응답의 스키마를 갈아치우는
    변경이 `patch`로, 기존 호출부가 절대 채울 수 없는 새 필수 필드가 `minor`로 배포됐다 — 버전
    번호만 보면 안전해 보이는데 FE 빌드가 깨진다. 지금은 그 판정이 `sdk/tests/`에 고정돼 있다.
  - 스펙이 같아도 `sdk/.sources-snapshot.json`과 **손으로 쓴 SDK 소스의 해시**가 다르면 `patch`다.
    이전에는 스펙 차이만 봤기 때문에 재시도·타임아웃·에러 변환처럼 FE 동작을 바꾸는 수정이
    **영원히 배포되지 않았다.** 해시 대상은 `sdk/scripts/sources-hash.mjs`가 소유한다.
    `package.json`과 잠금 파일은 **버전 줄만 빼고** 본다 — 통째로 빼 두었더니 진입점 매핑·실행
    의존성·`files` 목록 수정이 역시 배포되지 않았고, 통째로 넣으면 배포가 올린 버전 때문에 다음
    배포가 또 일어나는 고리가 생긴다.
  - 둘 다 같으면 `skip`, 스펙 스냅샷이 아직 없으면 `initial`(현재 `package.json` 버전 그대로 배포,
    `npm version`을 돌리지 않는다).
- 배포 방식은 **OIDC Trusted Publisher**(`id-token: write` 권한) — `NPM_TOKEN` 같은 장기 시크릿을
  두지 않는다. `npm ci` 전에 `npm install -g npm@11`로 npm을 올린다 — `setup-node@v4`+node 20이
  기본 번들하는 npm(10.x)은 OIDC 인증 교환을 지원하지 않고, `npm@latest`(12.x부터)는 `engines`가
  node `^22.22.2` 이상을 요구해 이 워크플로의 node 20 러너와 맞지 않는다. OIDC를 지원하는 첫
  버전대(11.5+)이면서 node 20과도 호환되는 11 계열로 고정해서 쓴다.
- **provenance(sigstore 서명)는 끈다**(`npm publish --provenance=false`) — OIDC 인증 자체는
  비공개 저장소에서도 되지만, provenance는 npm이 공개 저장소에만 지원한다. 이 저장소는 비공개라
  provenance를 켠 채로는 인증까지 통과해도 마지막 배포 단계에서 항상 거부된다. 저장소를 공개로
  전환하면 다시 켤 수 있다 — SDK 배포 편의만으로 결정할 사안이 아니라 별도 논의 대상이다.
- 버전을 올릴 때는 `npm version`이 **버전 커밋과 태그**를 만든다(`bump`가 `skip`·`initial`이 아닐 때만).
  그 명령은 작업 트리가 깨끗할 때만 도는데 바로 앞 빌드가 README를 다시 만들므로, **엔드포인트가
  늘거나 줄는 변경에서는** 그 파일이 수정된 상태가 되어 실패한다. 그래서 올리기 전에 재생성 결과를
  먼저 커밋한다(지금까지 터지지 않은 것은 스펙이 바뀌어도 엔드포인트 목록이 그대로였기 때문이다).
- **스냅샷 반영은 반드시 성공해야 한다.** 배포는 이미 끝난 뒤라, 스냅샷이 올라가지 못하면 저장소는
  "아직 배포 안 됨"으로 남고 다음 실행이 같은 버전을 다시 올리려다 거부당한다 — 사람이 손으로
  올려 줄 때까지 워크플로가 계속 빨간불이 된다. 그래서 거부되면 최신 `main` 위로 다시 얹어 세 번까지
  재시도한다. 그 커밋이 건드리는 것은 스냅샷과 버전 파일뿐이라 충돌할 여지가 거의 없다.
- 배포 성공 후 워크플로가 두 스냅샷과 `sdk/README.md`·`package.json`·`package-lock.json`을 갱신해
  다시 커밋하고, 태그까지 함께(`--follow-tags`) `main`에 올린다. 체크아웃이 특정 커밋을 가리키는
  상태이므로 `HEAD:main`으로 명시해 올리며, 그 사이 `main`이 더 나갔으면 **덮어쓰지 않고 실패한다.**
  커밋 메시지에 `[skip ci]`를 붙여 CI가 돌지 않게 하고, CI 성공이 이 워크플로의 트리거이므로 결과적으로
  자기 자신을 재트리거하지 않는다.

배포가 실제로 성공하려면 사람이 1회 해야 하는 npm 쪽 사전 준비(최초 수동 publish, Trusted
Publisher 등록, 계정 2FA)가 있다 — [`sdk.md`](./sdk.md)의 "npm 배포 사전 준비" 절 참고.

### `server-verify.yml` — 배포된 서버 상시 검증

- 매일 UTC 10:00(= KST 19:00, 두 번째 crawling cron이 KST 18시에 끝난 뒤) 외부에서 실행된다 —
  VM 내부 cron이 아니라 외부에서 도는 이유: VM 자체가 죽으면 VM 내부 검증도 함께 멈추므로
  외부에서 감시해야 "서버가 죽었다"는 사실 자체를 알 수 있다.
- `scripts/verify_deployment.py`가 확인하는 것(하드 실패 — 실패 시 워크플로가 실패하고 GitHub
  Issue가 자동 생성됨):
  1. `GET /health` 200 확인
  1-1. 프론트 `POST /api/ai/search`에 빈 객체를 보내 RAG의 `/ai/search` 메시지 누락 오류
     (422·`REQUEST_VALIDATION_FAILED`)를 확인한다. 모델 호출 없이 프록시 연결과 인증을 검사한다.
  2. `common_activities`에 최근 30시간 이내 `last_seen_at`을 가진 문서가 있는지(데이터가 계속
     쌓이는지 — 수집이 통째로 멈췄으면 여기서 잡힌다)
  2-1. **소스마다** 최근 수집 회차(`crawl_jobs`)가 망가지지 않았는지. 2번은 원장 전체를 보므로
     **소스 하나가 죽어도 다른 소스 한 건만 들어오면 통과한다** — 실제로 열세 소스 중 둘이 한 건도
     가져오지 않은 상태에서 모든 검사가 통과했다. 원장이 늘었는지는 보지 않는다: 수집이 성공했지만
     사이트에 새것이 없던 소스(잡코리아는 `시작` 항목만 모으는데 지금은 `시작`이 없다)는 건강한데,
     이것을 실패로 두면 거짓 경보가 매일 울려 진짜 고장도 같이 무시된다. 실패로 다루는 것은
     (가) 가장 최근 회차가 `failed`, (나) 창 안에 회차가 없음(원장에는 있는 소스), (다) 항목
     실패가 있는데 저장은 0건인 회차다. 성공한 회차가 0건을 저장했으면 `[정보] 새 항목이 없던
     소스`로 알리기만 한다. 창은 30시간이고, 드물게 도는 소스는 `SOURCE_FRESHNESS_HOURS`에 그
     소스만 더 긴 창을 적는다. 원장에 **한 번도** 들어온 적 없고 회차 기록도 없는 소스는 실패가
     아니라 경고다(아직 돈 적 없음일 수 있다)
  3. `common_activities`와 `raw_<source>` 컬렉션에 저장 레벨 중복(동일 upsert 키 2건 이상)이 없는지 —
     `ActivityRepository`/`RawRepository`의 upsert 로직과 DB 유니크 인덱스가 실제로 작동하는지 실측
  4. `raw_<source>_versions`(버전 이력) 컬렉션에 `(source_native_id, version)` 중복이 없는지 —
     이력은 **같은 `source_native_id`로 여러 건이 쌓이는 것이 정상**이므로 3번과 불변식이 다르다.
     같은 항목의 같은 버전이 두 번 보존되면 롤백이 어느 쪽을 복원할지 결정할 수 없게 된다
  5. 최근 갱신된 문서의 요약이 소스마다 채워져 있는지 — 수집이 돌아도 요약이 전부 비면 사용자에게 제목만
     보인다. 갱신 시각만 보는 점검은 이 상태를 정상으로 넘긴다.
  6. 오케스트레이터 스케줄러가 건강한지 — 수집 시각 점검은 최대 30시간 늦게 알린다.
- 실패가 이어지면 새 이슈를 열지 않고 열린 이슈에 이어 적는다. 하나의 사고가 하나의 이슈로 남는다.
  검증이 다시 통과하면 그 이슈를 닫는다.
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
| `ruff` / `ruff-format` | `ruff check .` / `ruff format --check .` — 판은 양쪽이 같아야 한다(`.pre-commit-config.yaml`의 `rev`와 `requirements-dev.txt`의 고정). 포매터는 판마다 결과가 달라, 느슨하면 로컬은 통과하고 CI만 실패한다 |
| `mypy` | `mypy src/ scripts/ dags/` |
| `router-layer-rules` | 라우터 레이어 규칙 검사 |
| `layer-imports` | 레이어 import 방향 검사 |
| `external-refs` | 저장소 밖 참조 검사 |
| `repo-paths` | 저장소 안 경로 실재 검사 |
| `env-access` | 환경변수 직접 읽기 검사 |
| `openapi-drift` / `api-docs-drift` / `source-enum-drift` / `raw-item-schemas-drift` | 생성물 드리프트 검사 |

드리프트 훅은 생성 스크립트를 다시 돌린다 — 결과 파일이 바뀌면 pre-commit이 커밋을 멈추므로,
바뀐 생성물을 그대로 `git add` 해서 다시 커밋하면 된다.

### 직접 실행

```bash
ruff check .                  # lint
ruff check --fix .            # 안전한 자동 수정(import 정렬 등)만 적용
ruff format .                 # 포매팅 적용
ruff format --check .         # 포매터 결과와 커밋된 코드가 같은지만 확인
pytest                        # 테스트(설정은 pyproject.toml의 [tool.pytest.ini_options])
pytest --cov=src --cov-report=term-missing   # 커버리지 실측
mypy src/ scripts/ dags/      # 타입 검사(tests/는 대상 밖 — 근거는 pyproject.toml의 [tool.mypy] 주석)
python scripts/check_router_schema_separation.py             # 라우터 규칙 전부(CI와 같은 것)
python scripts/check_router_schema_separation.py --rule inline_model  # 디버깅용 — 규칙 하나만 돌려보기
python scripts/gen_source_enum.py                            # 생성 Enum 재생성
python scripts/gen_raw_item_schemas.py                       # 소스별 raw 응답 모델 재생성
python scripts/check_external_refs.py                        # 저장소 밖 참조
python scripts/check_declared_deps.py                        # 선언되지 않은 묶음
python scripts/check_doc_freshness.py                        # 문서 신선도
python scripts/check_limitations_pointer.py                  # 막힘 문서 길
python scripts/check_repo_paths.py                           # 저장소 안 경로 실재 여부
python scripts/check_layer_imports.py                        # 레이어 import 방향
python scripts/check_env_access.py                           # 환경변수 직접 읽기(Settings 우회)
python scripts/check_token_transport.py                      # 토큰 추출 단일 지점
python scripts/check_profile_minimization.py                 # 프로필 최소수집
python scripts/check_product_events.py                       # 제품 분석 이벤트 선언
python scripts/check_console_encoding.py                     # 콘솔 출력 인코딩 고정
python scripts/check_duplicate_schedule.py                   # 수집 예약 중복(cron과 DAG)
python scripts/check_collection_parity.py                    # 수집 경로 동일성(셸과 DAG)
python scripts/check_index_parity.py                         # 색인 경로 동일성(값·신원·울타리)
python scripts/check_retry_policy.py                         # 재시도 정책
python scripts/check_registration.py                         # 등록 누락(문서·CI·배포 판정)
```

모든 도구 설정은 [`pyproject.toml`](../pyproject.toml) 한 파일에 있다(`[tool.ruff]`,
`[tool.pytest.ini_options]`, `[tool.coverage.*]`, `[tool.mypy]`). 도구별 설정 파일을 따로 두지
않는다 — 설정이 두 곳에 있으면 어느 쪽이 실제로 적용되는지 읽는 사람이 알 수 없기 때문이다.

## 정적 검사 스크립트

**스물세 개 중 둘은 관문이 아니다.** 그 둘을 왜 걸지 않는지는 코드가 사유와 함께 들고 있고
(`scripts/checks/registration.py`의 `GATE_EXEMPT`), 등록부 관문이 "걸거나 사유를 적어라"를
강제한다:

| 스크립트 | 어디서 도나 | 왜 관문이 아닌가 |
|---|---|---|
| `check_env_readiness.py` | 배포가 기계에서 한 번 돌려 **보고만** 한다(`scripts/gcp_deploy.sh`) | 관문이 아니라 보고기다 — 값을 빠뜨려 꺼진 기능이 있는 것은 전환 중의 정상 상태일 수 있다. 막으면 켜 나가는 중에 배포가 멈춘다. **보고는 이 프로세스의 환경변수와 저장소 `.env`만 읽고 비밀값 저장소는 보지 않는다**(출처를 보고 첫 줄에 적는다) — 그래서 자기 기계에서 돌린 "값 없음"은 서버의 사실이 아니다. 서버의 답은 배포가 거기서 한 번 더 돌려 얻는다 |
| `check_infisical_parity.py` | CI만 | 비밀값 저장소 자격증명이 필요해 로컬에서 돌 수 없다 |

그래서 **로컬에서 전부 초록이어도 `check_infisical_parity.py`는 아직 안 돌았다.** 그 하나는
CI가 처음 본다.

`scripts/checks/` 패키지가 규칙 구현을 갖고 있고, `scripts/check_*.py`가 CLI 진입점이다.

| 검사기 | 진입점 | 규칙 |
|---|---|---|
| 라우터 레이어 규칙 | `scripts/check_router_schema_separation.py` | 라우터가 책임 범위를 벗어난 것(규칙 목록의 단일 출처는 `scripts/checks/router_rules.py`의 `RULES`와 그 모듈 docstring 표). 규칙 집합은 하나뿐이고 `--rule`은 디버깅용으로 한 규칙만 돌려보는 수단이다 |
| 저장소 밖 참조 | `scripts/check_external_refs.py` | 요구사항 관리 티켓 코드, 저장소 밖 문서·스프레드시트, 회차 번호가 붙은 인터뷰 참조, 저장소 밖 결정권자 인용, 저장소 밖 설계 산출물(seed) 참조, 다른 저장소·프로젝트 이름, 외부 협업 도구 페이지, clone하면 성립하지 않는 상위 경로 표기, 저장소 밖 작업 프로세스 용어(패턴 목록의 단일 출처는 `scripts/checks/external_refs.py`의 `PATTERNS`). 범위는 `DEFAULT_ROOTS`가 소유한다 — `logs/`도 `sdk/`(`.ts`/`.mjs`/`.json`)도 루트 설정 파일도 포함한다 |
| 선언되지 않은 묶음 | `scripts/check_declared_deps.py` | `src`·`scripts`·`dags`·`tests`·`pipelines`가 직접 들여오는 바깥 묶음이 requirements 세 파일 중 하나에 선언돼 있는지. 함수 안에서 늦게 들여오는 것도 센다. 들여오는 이름과 묶음 이름이 다른 것(`bson`↔`pymongo`)은 `DISTRIBUTION_OF`가, 상위 묶음이 단단히 주어 선언하지 않는 것(`starlette`)은 `ALWAYS_PULLED_IN`이 단일 출처다 |
| 문서 신선도 | `scripts/check_doc_freshness.py` | 고쳤는데 판 머리말을 올리지 않은 현재 상태 문서. 비교 기준(`origin/main`)과 달라진 문서만 보므로 전에 쌓인 것은 막지 않는다 — 새로 쌓이는 것을 멈추는 것이 먼저다. 기준을 찾지 못하면 사유를 적고 통과한다(얕게 받은 저장소에서는 알 수 없는 것이고, 알 수 없을 때 위반을 만들면 사람이 할 수 있는 일이 없다) |
| 막힘 문서 길 | `scripts/check_limitations_pointer.py` | 입구 문서에 `limitations.md`로 가는 길이 없는 것. **내용은 보지 않는다** — 막힘의 내용을 입구에 베끼면 바뀔 때마다 여러 문서를 함께 고쳐야 하고, 걷어내는 것을 잊으면 거짓이 남는다. 링크는 한 번 걸면 내용이 어떻게 바뀌어도 낡지 않는다 |
| 관계형 저장소 스키마 | `alembic upgrade head` → `alembic check` → 되돌리기·재적용 | **실행마다 생성되는 PostgreSQL 서비스 DB에서만 돈다.** 공유 dev/prod 접속정보를 사용하지 않으며 포크 PR도 동일하게 검증한다. 모델만 보는 테스트로는 알 수 없는 것을 본다: 마이그레이션이 실제 DB에서 적용되는가(문법·의존 순서·제약), 적용 결과가 모델과 일치하는가, 그리고 되돌릴 수 있는가 |
| 문서 헤더·이력 로그 서식 | `scripts/check_doc_format.py` | 현재 상태 문서가 버전·갱신일과 역할/범위 두 줄로 시작하는지, 이력 로그가 대응 문서 인용 블록으로 시작하고 항목 제목 서식과 날짜 역순을 지키는지. 규칙 본문은 `docs/README.md`가 소유하고 이 검사기는 그것을 기계가 확인할 수 있는 형태로만 옮긴다. 자동 생성 문서와 작업 서사 로그는 대상이 아니며 그 판정 근거는 `scripts/checks/doc_format.py`에 있다 |
| 저장소 안 경로 실재 | `scripts/check_repo_paths.py` | 문서·주석이 인용한 저장소 안 경로(최상위 폴더로 시작하는 표기, 마크다운 상대 링크, 최상위 폴더를 뗀 표기)가 실재하는지. 뗀 표기는 "끝이 같은 파일이 저장소에 있는가"로 본다. 인정하는 최상위 폴더 이름은 손으로 적지 않고 커밋된 내용에서 읽는다. 검사 범위와 제외 사유(`logs/`, 자리표시자, `KNOWN_ABSENT`)의 단일 출처는 `scripts/checks/repo_paths.py` |
| 레이어 import 방향 | `scripts/check_layer_imports.py` | 레이어별 금지 import(단일 출처는 `scripts/checks/layer_imports.py`의 `LAYER_RULES`). `src/` 아래에 규칙도 없고 비대상 등록(`UNRULED_FILES`)도 없는 파일이 있으면 그것도 위반이다 — 새 폴더가 조용히 검사 밖에 놓이지 않는다 |
| 토큰 추출 단일 지점 | `scripts/check_token_transport.py` | `src/api/` 안에서 `request.headers`를 읽거나 `Authorization` 헤더 이름을 쓰는 것. 응답 헤더에 값을 **싣는** 것은 대상이 아니고(상관관계 ID가 그렇게 들어간다), `src/infra/`도 아니다(거기서 그 헤더는 외부 공급자에게 보내는 것이라 방향이 반대다). docstring 언급은 위반이 아니다 — 설계 근거를 적을 자리가 사라지면 안 된다. 제외되는 한 자리와 그 이유의 단일 출처는 `scripts/checks/token_transport.py` |
| 프로필 최소수집 | `scripts/check_profile_minimization.py` | 계정 어휘·요청 모델·관계형 테이블 선언에 금지 이름이 들어온 것(부분 일치로 본다 — 완전 일치로만 보면 이름을 조금 바꿔 빠져나간다). 금지 목록을 읽지 못하면 **통과시키지 않고 실패한다** — 조용히 통과하면 이름이 바뀐 순간 아무것도 검사하지 않는 상태로 영원히 초록불이 된다. 마이그레이션은 훑지 않는다: 그것은 테이블 선언에서 생성되고 두 쪽의 일치를 관계형 스키마 검증이 확인한다 |
| 제품 분석 이벤트 선언 | `scripts/check_product_events.py` | `.track(...)` 호출의 이름·속성이 선언과 같은지, 속성에 내보내지 않기로 한 이름이 없는지, 선언한 서버 이벤트를 실제로 보내는지, 선언한 이벤트가 문서의 표에 있는지. 규칙은 `scripts/checks/product_events.py`, 이유는 [`product-analytics.md`](./product-analytics.md) 5절에 있다 |
| 환경변수 직접 읽기 | `scripts/check_env_access.py` | `Settings` 밖에서 `os.environ`/`os.getenv`로 설정을 읽는 것(`ast` 기반이라 docstring 언급은 잡지 않는다)과, `load_dotenv()`를 모듈 바닥에 두는 것 — 그 자리에 두면 그 파일을 **불러오기만 해도** `.env`가 프로세스 환경에 들어앉고 되돌려지지 않아, 같은 프로세스의 뒷 코드가 자기가 주지 않은 설정을 본다(`scripts/env_file.py`의 `load_env_file()`을 `main()` 안에서 부른다). 범위(`src/`·`scripts/`·`tests/`)와 제외 사유(단일 진입점인 `src/shared/config/settings.py` 자신)의 단일 출처는 `scripts/checks/env_access.py` |
| 콘솔 출력 인코딩 | `scripts/check_console_encoding.py` | 한국어를 출력하는 진입점이 `force_utf8_output()`을 부르지 않는 것. 부르지 않으면 윈도우 기본 코드페이지에서 그 출력이 죽어 **하던 일은 끝났는데 종료 코드만 1이 되는** 관문이 된다. 검사 범위는 `scripts/`와 회차 연기 이미지의 진입점이다 — 죽는 조건은 무엇이 출력되는가이지 파일이 어느 폴더에 있는가가 아니다(단일 출처는 `scripts/checks/console_encoding.py`의 `WATCHED_DIRS`) |
| 수집 예약 중복 | `scripts/check_duplicate_schedule.py` | 같은 일을 깨우는 자리가 **둘 다 켜져 있는** 것. 저장소에 둘 다 있는 것은 전환 중의 정상 상태이므로, 활성 crontab 항목이 있으면 수집 DAG가, 배포 스크립트가 상시 색인 워커를 띄우면 색인 DAG가 멈춘 상태로 태어나야 한다. 색인 쪽은 저장소 잠금이 뒤쪽을 **거절**하므로 데이터는 지켜지지만 그 DAG 회차가 매번 실패로 끝나고, 사유가 "종료 코드 1"뿐이어서 원인을 가리키지 않는다 — 고칠 곳은 코드가 아니라 배포 상태인데 화면은 코드가 틀렸다고 말한다(단일 출처는 `scripts/checks/duplicate_schedule.py`) |
| 수집 경로 동일성 | `scripts/check_collection_parity.py` | 지금 쓰는 셸 경로와 DAG 배선이 **다른 명령을 띄우는** 것. 전환 뒤 "결과가 전과 같다"를 말할 근거가 거기서 나온다. 축이 둘이다 — 모양(인자가 빠지거나 더해지는 것)과 값(두 경로가 각자 들고 있는 기본값). 모양만 보면 배선이 셸의 값을 받아 쓰므로 **값이 함께 흘러가 통과한다.** 셸을 지운 뒤에는 아무것도 요구하지 않는다(단일 출처는 `scripts/checks/collection_parity.py`) |
| 색인 경로 동일성 | `scripts/check_index_parity.py` | 색인이 배포가 세운 묶음에 **닿지 못하는** 것. 축이 셋이다 — 값(묶음 이름·환경파일 집합·서비스 이름, 그 기계의 감시 유닛이 읽는 자리까지), 신원(배포가 특권으로 닿는 디렉터리를 비특권 셸이 들여다보는 것), 울타리(색인 명령이 보낼 모양을 검사받지 않고 나가는 것). 값만 보던 때 경로는 맞았는데 **신원이 틀려** 색인 회차가 전부 거절됐다. 골든은 지금 그 기계를 세우는 배포 셸이다(단일 출처는 `scripts/checks/index_parity.py`) |
| 재시도 정책 | `scripts/check_retry_policy.py` | 선언한 정책과 어긋나는 재시도 설정. 이 저장소의 재시도는 **거의 전부 0**이고 그것은 고른 정책이다 — 색인은 재시도의 소유권을 저장소(작업 상태 테이블)에 두었고, 거기에 오케스트레이터 재시도를 겹치면 같은 실패가 두 번 세어져 공고가 설계보다 빨리 '포기'로 간다. 그 상태는 아무것도 빨갛게 만들지 않는다. 범위와 정책 표의 단일 출처는 `scripts/checks/retry_policy.py` |
| 등록 누락 | `scripts/check_registration.py` | 새로 더한 구조물이 **등록되어야 하는 자리에** 등록됐는지 — 새 최상위 폴더는 디렉터리 문서에, 런타임 선언 폴더는 배포 판정 경로와 이미지에, 새 검사기는 CI·pre-commit·`AGENTS.md` 세 자리 전부에, 새 DAG는 파싱 확인에. 이 저장소에서 반복된 결함의 **공통 원인 하나**를 막는다 — 빠뜨려도 아무것도 실패하지 않아 사람이 물어볼 때까지 남았다. 예외는 **이유와 함께** 등록하고, 가리키는 것이 사라지면 그것도 위반이다(부류와 예외의 단일 출처는 `scripts/checks/registration.py`의 `RULES`) 같은 검사기가 평가 지표도 본다 — `평가 지표 등록`(선언과 등록표의 구현이 한쪽에만 있는 지표), `무예산 경로`(예산이 필요한 지표가 기본 묶음에 구현을 얻은 것), `기준선 정합`(기준선에 있는데 선언에 없는 지표). |

검사기들이 "어떤 파일을 보는가"(확장자 없는 루트 파일 처리, 커밋되지 않는 코드젠·빌드 산출물과
의존성 제외, 에이전트 로컬 도구 설정 제외)는 `scripts/checks/scope.py`가 단일 출처다 — 순회
코드를 여러 벌 두면 한쪽만 넓힐 때 다른 쪽에 구멍이 남기 때문이다.

### 검사 범위 — 무엇이 대상이고 무엇이 대상이 아닌가

**검사가 통과했다고 저장소의 모든 파일이 규칙을 지킨다는 뜻은 아니다.** 각 검사기의 범위는 자기
`DEFAULT_ROOTS`가 소유하고, 전체를 관통하는 경계는 다음과 같다.

대상은 이 저장소가 만드는 것 — 코드(`src/`·`scripts/`·`sdk/`·`tests/`), 그것을 설명하는 문서
(`docs/`·`logs/`·루트 `README.md`·`AGENTS.md`·`cron/`), 그 둘을 돌리는 설정(`deploy/`·`.github/`과
`Dockerfile`·`pyproject.toml`·`.env.example`·`.gitignore`·`.dockerignore` 같은 루트 설정 파일)이다.
무시 규칙 파일(`.gitignore`·`.dockerignore`)도 저장소 경로를 적으므로 같이 본다 — 폴더를 옮기면
그 규칙이 조용히 낡아 커밋하지 말아야 할 것이 커밋되기 때문이다.

대상이 아닌 것과 그 이유:

| 대상 밖 | 이유 |
|---|---|
| `.claude/` | 저장소를 여는 개발 도구가 자기 동작을 설정하는 파일 묶음이다 — 이 저장소가 만드는 제품이 아니고, 도구를 바꾸면 통째로 사라지며 제품의 동작에 관여하지 않는다. 문서 헤더 규격과 이력 로그 대응도 같은 이유로 적용되지 않는다(`docs/README.md`). 목록에서 빠뜨린 것과 구분되게 `scripts/checks/scope.py`의 `AGENT_LOCAL_PATHS`가 명시적으로 걸러낸다 |
| 코드젠·빌드 산출물과 내려받은 의존성(SDK의 코드젠 결과·빌드 결과·npm 패키지, 파이썬 바이트코드 캐시) | clone한 사람이 보는 저장소에 들어 있지 않다 — 저장소의 내용이 아니므로 규칙이 말을 걸 대상 자체가 아니다. 경로 목록의 단일 출처는 `scripts/checks/scope.py`의 `UNCOMMITTED_PATHS` |
| 커밋되지 않는 로컬 파일(`.env`, `res/`) | 위와 같은 이유다 |
| 바이너리와 수집 픽스처 원문(`tests/fixtures/`의 HTML/JSON/XML) | 사람이 쓴 글이 아니라 사이트가 돌려준 응답 원문이다 — 검사 대상 확장자(`TEXT_SUFFIXES`)에서 빠진다 |

이 경계는 유예가 아니라 적용 범위 정의다. 규칙을 지킬 수 없는 파일을 예외로 빼는 것이 아니라,
규칙이 애초에 무엇에 대해 말하는지를 정하는 것이다.

**범위가 조용히 좁아지는 것은 따로 막는다.** 위 목록을 손으로만 관리하면 새 최상위 항목이
생겨도 아무도 알려주지 않는다 — 검사기는 초록불인데 그 폴더는 애초에 보지 않는 상태가 된다.
"통과했다"와 "보지 않았다"를 구분할 수 없으면 검사기가 있다는 사실이 잘못된 안심을 준다.
그래서 `tests/unit/test_checker_scope.py`가 커밋된 최상위 항목을 저장소에서 직접 읽어, 각 항목이
**검사 범위에 있거나 대상이 아닌 이유가 적혀 있거나** 둘 중 하나임을 요구한다. 이유가 부실하면
그것도 실패한다 — 그 목록이 결정의 기록이 아니라 도피처가 되지 않게 하기 위해서다.

상대 임포트 금지는 별도 스크립트가 아니라 ruff `TID252`(`pyproject.toml`의
`[tool.ruff.lint.flake8-tidy-imports] ban-relative-imports = "all"`)가 lint 스텝에서 강제한다.

레이어 import 검사가 말하는 "저장 기술"의 단일 출처는 `scripts/checks/layer_imports.py`의
`STORAGE_DRIVERS`다 — 문서 저장소와 관계형 저장소 드라이버가 함께 들어 있고, 새 저장소를
도입하면 그 이름을 여기에만 더한다. 계층마다 되풀이 적지 않으므로 한 계층이 조용히 빠지는 일이
없고, `tests/unit/test_layer_imports.py`가 "구현체를 두는 `src/infra` 말고 모든 계층이 드라이버
전부를 금지하는가"를 따로 검증한다.

시간대 없는 `date.today()`/`datetime.now()` 금지도 마찬가지로 별도 스크립트가 아니라 ruff
`DTZ`(`pyproject.toml`의 `[tool.ruff.lint] select`)가 강제한다 — 규칙 본문은
[`coding-standards.md` §8-1](./coding-standards.md)에 있다. CI runner와 배포 서버는 UTC로 돌고
개발 PC는 KST라, 이 규칙이 없으면 로컬에서만 통과하고 CI에서 하루 중 특정 시간대에만 깨지는
코드가 들어온다.

각 규칙에는 통과 케이스와 위반 픽스처 테스트가 `tests/unit/test_check_router_schema_separation.py`,
`tests/unit/test_external_refs.py`, `tests/unit/test_repo_paths.py`,
`tests/unit/test_layer_imports.py`, `tests/unit/test_env_access.py`,
`tests/unit/test_absolute_imports.py`에 짝으로 붙어 있다.

## 줄 길이 규칙이 두 숫자인 이유

`pyproject.toml`에 길이 값이 둘 있다. 포매터의 `line-length = 100`은 **문자 수**로 코드를 접고,
`[tool.ruff.lint.pycodestyle] max-line-length = 120`은 **표시폭**으로 센다(한글 등 동아시아 문자
1자 = 2칸). 두 값을 같게 두면 포매터가 이미 정리한 줄이 한글 주석·docstring이라는 이유만으로
E501에 걸린다. 그래서 "포매터가 접는 코드는 100자, 사람이 쓰는 줄은 표시폭 120칸"이 이 저장소의
줄 길이 규칙이고, 둘 다 CI에서 강제된다.

배포 워크플로는 검증된 커밋을 운영 API와 RAG API·워커에 함께 배포한다. 실제 구성과
복구·버전 확인 방식은 [배포 문서](./deployment-gcp.md)를 따른다. 주소 검사는 배포 호스트를
대상으로 하며 loopback 테스트 터널과 unspecified 바인딩 주소는 배포 호스트로 보지 않는다.
