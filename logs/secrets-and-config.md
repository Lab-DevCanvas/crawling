# `docs/secrets-and-config.md` 변경 이력

> 대응 문서: [`../docs/secrets-and-config.md`](../docs/secrets-and-config.md). 이 파일은 로그다 —
> 현재 설정/비밀관리 규칙 자체는 대응 문서를 본다.

## 2026-10-10 — v2.1 명시된 선택 설정 배포 누락 방지

주석 처리된 선택 키도 값이 명시되면 전달하고 부트스트랩 비밀값은 제외한다.

## 2026-10-03 — 단일 출처가 실제로 완성됐다(중복 삭제 + 재발 방지 검사기)

새 자격증명으로 **CI와 배포가 비밀값 저장소 경로로 실제로 성공하는 것을 확인한 뒤** 중복을 지웠다.
순서를 지킨 이유: 먼저 지우면 배포가 값을 받을 데가 없어진다.

지우기 전에 두 가지를 확인했다 — 저장소에 여덟 자리(두 환경 × 네 키) 값이 **실제로 있는지**, 그리고
워크플로가 그 값을 직접 꺼내 쓰는 자리가 **남아 있지 않은지.** 후자에서 두 곳이 걸렸다
(관계형 스키마 검증, 상시 서버 검증). 그대로 지웠으면 두 워크플로가 조용히 "값 없음"으로
건너뛰었을 것이다 — 실패가 아니라 **검증을 건너뛴 채 초록불**이 되는 모양이라 더 나쁘다.

### 재발 방지

문서로 "직접 쓰지 말라"고 적는 것만으로는 막히지 않는다. 새 워크플로를 쓰는 사람은 기존 것을
복사해 시작하고, 거기 그런 줄이 있으면 그대로 따라간다. 그래서 검사기를 넣었다 — 허용되는 것은
**저장소 접속용 부트스트랩**과 **배포 수단 자격증명**뿐이고, 둘 다 이유를 적게 했다.

검사기는 반대 방향도 본다: 허용 목록에 있는데 어느 워크플로도 쓰지 않으면 알려 준다. 쓰지 않게 된
비밀값이 저장소에 남아 있는 것 자체가 정리되지 않은 상태이기 때문이다.

## 2026-10-03 — 자격증명 사용 횟수 제한에 걸렸다(그리고 원인을 집어 주게 고쳤다)

배선을 검증하는 동안 로그인을 몇 번 했고, 그것으로 **자격증명의 사용 횟수가 소진됐다.** CI에서
처음 드러났는데 돌아온 말이 "접근 거부"여서 자격증명이 틀린 것으로 읽혔다 — 응답 본문을 읽어야
비로소 횟수 제한임이 보였다.

소진된 값은 아예 무효가 되어 횟수를 늘려도 되살아나지 않는다. 새로 발급하는 것 말고는 길이 없다.

고친 것: 실패 메시지에 **원인 추정을 덧붙인다.** 짚을 것이 없으면 원문을 그대로 둔다 — 틀린
추정을 붙이면 엉뚱한 곳을 고치게 되므로, 아는 경우에만 말한다. 발급 시 횟수를 제한하지 말라는
것도 문서에 적었다.

## 2026-10-03 — v2.0 비밀값의 단일 출처를 Infisical로 옮겼다

이전까지 비밀값은 저장소 비밀값(GitHub Secrets)과 로컬 `.env` 두 곳에 **각자** 살았다. 같은 값이
두 곳에 있으면 어긋날 수 있고, **어긋났을 때 어느 쪽이 쓰였는지 로그에 드러나지 않는다** — 한쪽만
고치고 배포하면 "고쳤는데 안 바뀌는" 현상이 생긴다.

Machine Identity(Universal Auth)로 받아오게 했다. 사람 계정 토큰을 쓰지 않은 이유: 그 사람이
조직을 떠나거나 자격증명을 바꾸면 배포가 조용히 멈춘다.

**자체 호스팅은 검토해서 뺐다.** 지금 서버는 1GB 머신이고 수집 한 번에 메모리가 터져 컨테이너
런타임이 죽은 이력이 있다. 거기에 비밀값 저장소까지 얹으면 그 사고가 되풀이된다.

### 남긴 결정 둘과 그 근거

**비밀값은 Infisical 하나로 모으고 저장소 비밀값의 중복분은 지운다.** 장애에 약해지는 쪽을
감수했다 — 두 곳에 두면 어긋남을 추적할 수 없고, 그 비용이 더 크다고 봤다.

**서버는 Infisical에 직접 접속하지 않는다.** 배포 때 받아 `.env`로 떨어뜨린다. 서버가 실행마다
부르면 ① Infisical이 내려갈 때 정기 수집이 함께 멈추고 ② 자격증명이 서버에 상주해야 하고
③ 1GB 머신에 프로세스가 하나 더 붙는다. 대신 값을 바꾸면 재배포가 한 번 필요하다.

### 단일 출처가 만든 새 위험과 그 대비

**키 하나가 빠져도 아무것도 터지지 않는다.** 그 키를 쓰는 기능만 조용히 꺼진 채 배포가 성공한다.
그래서 정합 검사를 CI에 넣었다 — 실제로 처음 돌렸을 때 `.env.example`이 요구하는 키 하나가
Infisical에 없는 것이 드러났다(아직 값을 구하지 못한 키라, 이유를 적어 선언 목록에 넣었다).

"비어 있는 것이 정상인 키"에 **이유를 함께 적게** 한 것은 임시 예외가 영구히 남는 것을 막기
위함이다. 이유 없이 등록할 수 있게 두면 진짜로 빠진 키도 함께 묻힌다.

## 2026-09-20 — v1.3 저장소에 배선이 없는 외부 도구 서술 제거

이 문서가 특정 외부 비밀관리 SaaS를 "팀 공유 실행법"으로 규정하고 실행 명령까지 싣고 있었는데,
저장소 전체에 그 도구의 배선이 하나도 없었다(`requirements.txt`·`Dockerfile`·`docker-compose.yml`·
`cron/`·`.github/workflows/` 어디에도). 동시에 `limitations.md`는 그 도구를 쓸지 "정해지지
않았다"고 적어, 같은 저장소가 같은 사실을 두 가지로 말하고 있었다.

현재 사실로 통일했다. 지금 실제로 동작하는 주입 경로(로컬 `.env`, 배포는 GitHub Secrets →
워크플로 → 컨테이너 환경변수) 하나만 이 문서가 소유하고, "팀 공유 비밀관리 도구 미정"은
`limitations.md`가 소유한다. 실행할 수 없는 명령 예시는 뺐다 — 저장소에 배선이 없는 명령을
실행법으로 적으면 따라 한 사람이 실행할 수 없다.

같은 이유로 `.env.example`의 안내 주석, 모듈 docstring 4곳(`src/api/main.py`,
`scripts/run_collectors.py`, `scripts/reindex_search.py`, `scripts/run_refinement.py`),
루트 `README.md`와 `docs/README.md`의 목차 설명도 실제 주입 경로로 고쳤다.

`API_BASE_URL` 설정 승격도 이 문서의 범위다. `scripts/verify_deployment.py`가 `os.environ`으로
직접 읽던 키라 `Settings`에도 `.env.example`에도 없었다 — `Settings.api_base_url` 필드로 올리고
`.env.example`에 같은 이름의 선택 항목을 추가해 1:1 대응을 회복했다. 그 스크립트는 이제
`get_settings()`로 두 값을 읽는다. MongoDB 연결 실패를 건너뛰던 분기도 없앴다 — `Settings`에
기본값이 있어 "설정되지 않음" 상태 자체가 없고, 배포 검증에서 DB를 못 보는 상태를 조용히
넘기면 "통과"가 아무것도 보장하지 않기 때문이다.

## 2026-09-20 — v1.2 배포 경로 사실 정정, 미결정 사항의 소유권을 limitations로

`src/shared/config/settings.py`의 모듈 docstring이 "실제 배포/팀 공유는 Infisical이 주입하는
환경변수를 읽는다"고 단정하고 있었다. 저장소에는 Infisical 배선이 없고, 실제 배포 경로는 GitHub
Secrets → 배포 워크플로 → 컨테이너 환경변수다. docstring을 실제 경로로 고치고, 도구 선택이 아직
정해지지 않았다는 사실은 `docs/limitations.md`를 가리키게 했다.

이 문서 쪽에서도 "CI/배포에서 Infisical을 쓸지 클라우드 시크릿 매니저를 쓸지 미정"이라는 서술을
지우고, 지금 동작하는 주입 경로를 적은 뒤 미결정 사항은 `limitations.md` §1이 소유한다고 링크만
남겼다.

## 2026-09-18 — 설정 계층을 `src/api/core/config.py`에서 `src/shared/config/`로 이동

**문제**: `Settings`/`get_settings()`가 `src/api/core/config.py`에 있어서, 설정값이 필요한
`src/core/services/ai_client.py`·`refinement_runner.py`가 `from src.api.core.config import
get_settings`로 API 계층을 거꾸로 import하고 있었다(api → core 방향 계층 규칙 위반). 같은 이유로
collector와 `crawl_runner.py`는 `Settings`를 아예 쓰지 못하고 `os.environ`을 직접 읽었다 —
환경변수 이름과 기본값이 `Settings`와 collector 코드 두 곳에 흩어졌다.

**조치**:

- `src/shared/config/` 패키지 신설(`settings.py`에 구현, `__init__.py`가 공개 진입점).
  `src/shared`는 모든 계층이 import해도 되는 최하위 계층이라 역방향 의존이 생기지 않는다.
- `src/api/core/config.py`는 삭제했다 — 하위호환 re-export shim을 남기지 않았다. 경로가 둘이면
  어느 쪽이 규격인지 읽는 쪽이 헷갈리기 때문.
- 흩어져 있던 `os.environ` 직접 읽기 3곳(`crawl_runner.py`의 collector API 키 2개,
  `base.py`의 로컬 JSON 저장 플래그)과 collector 2곳의 `__main__` 블록을 `get_settings()`로
  모았다. 환경변수 이름과 기본값·판정 규칙(`"1"`/`"true"`만 참)은 그대로 유지했다.
- `Settings`가 `env_file`로 `.env`를 직접 읽으므로 collector 단독 실행 경로의 `load_dotenv()`
  호출은 불필요해져 제거했다.
- `.env.example`을 `Settings.model_fields`와 1:1로 맞췄다. 기본값을 그대로 쓰는 선택 항목
  (`APP_NAME`/`CORS_ALLOW_ORIGINS`/`DEDUP_SIMILARITY_THRESHOLD`)은 주석 처리된 키로 추가했고,
  어떤 코드도 읽지 않던 `BIZINFO_CRTFC_KEY`는 제거했다(해당 collector가 생길 때 필드와 함께 다시
  추가한다).
- `get_settings()`가 `lru_cache` 싱글턴이라 테스트에서 환경변수를 바꿔도 반영되지 않으므로,
  `tests/conftest.py`에 테스트마다 캐시를 비우는 autouse fixture를 추가했다.

**문서**: 설정 계층 설명은 대응 문서 한 곳에만 상세히 두고, 다른 문서
(`directory-structure.md`·`layer-responsibilities.md`·`architecture.md`·`coding-standards.md`·
`collector-integration.md`·`data-refinement.md`)는 한 줄 + 링크로만 참조하게 정리했다.

## 2026-09-18 — v1.1 `.env` 경로 표기를 저장소 루트 기준으로

`.env`/`.env.example` 위치를 상위 경로가 포함된 표기로 적고 있던 것을 저장소 루트 기준 표기로 바꿨다. 저장소 밖 자료를 가리키는 서술(요구사항 관리 티켓 코드, 저장소 밖 문서, 저장소 밖 인터뷰 기록, 다른 저장소 이름, 외부 협업 도구 페이지, clone하면 성립하지 않는 상위 경로 표기)을 전부 저장소 안의 사실로 다시 썼다. 같은 종류의 참조가 다시 들어오면 `scripts/check_external_refs.py`가 CI와 pre-commit에서 막는다.
