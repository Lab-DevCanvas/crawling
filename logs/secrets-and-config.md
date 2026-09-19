# `docs/secrets-and-config.md` 변경 이력

> 대응 문서: [`../docs/secrets-and-config.md`](../docs/secrets-and-config.md). 이 파일은 로그다 —
> 현재 설정/비밀관리 규칙 자체는 대응 문서를 본다.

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

`.env`/`.env.example` 위치를 상위 경로가 포함된 표기로 적고 있던 것을 저장소 루트 기준 표기로 바꿨다. 저장소 밖 자료를 가리키는 서술(요구사항 관리 티켓 코드, 저장소 밖 문서, 인터뷰 회차, 다른 저장소 이름, 외부 협업 도구 페이지, clone하면 성립하지 않는 상위 경로 표기)을 전부 저장소 안의 사실로 다시 썼다. 같은 종류의 참조가 다시 들어오면 `scripts/check_external_refs.py`가 CI와 pre-commit에서 막는다.
