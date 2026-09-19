# 설정/비밀관리 표준 — `.env` + Infisical

> 버전: 1.2 · 최종 갱신: 2026-09-20
> 역할/범위: 환경변수를 어디서 읽고, 로컬 개발과 팀 공유 환경에서 각각 어떻게 값을
> 주입하는지를 정의한다 — 이 저장소의 설정 계층에 대한 단일 진실 문서다. 실제 Settings
> 클래스 구현은 `src/shared/config/settings.py`, `.env` 파일 규칙 자체는
> `docs/coding-standards.md` §8을 승계한다.

## 원칙: 코드는 항상 "환경변수"만 안다

`Settings` 클래스(pydantic-settings) 입장에서, 값이 `.env` 파일에서 왔는지 Infisical이
주입했는지는 구분되지 않는다 — 둘 다 프로세스 환경변수로 보이기 때문이다. 이 원칙 덕분에 로컬
개발(.env)과 팀 공유(Infisical) 전환 시 애플리케이션 코드를 전혀 바꿀 필요가 없다.

## 로컬 개발: `.env` / `.env.example`

- 실제 값은 저장소 루트의 `.env`(git에 올리지 않음, `.gitignore` 등록됨).
- 키 이름만 있는 템플릿은 저장소 루트의 `.env.example`(git 커밋 대상) — 새 팀원/agent가 어떤
  키가 필요한지 바로 알 수 있게 한다.
- 새 환경변수를 쓰는 코드를 추가하면 **반드시 `.env.example`에도 키 이름을 함께 추가**한다.
  `.env.example`의 키 집합은 `Settings`의 필드 집합과 1:1로 대응한다(필드명 = 키 이름 소문자) —
  어느 키가 있는지는 `.env.example` 자체가 목록이므로 여기에 다시 나열하지 않는다.

## 팀 공유 MongoDB: Atlas 무료 클러스터(M0)

로컬 `mongo` 컨테이너 대신 팀이 공유하는 MongoDB Atlas 무료 클러스터를 기본값으로 쓴다. 접속
문자열(`mongodb+srv://<user>:<password>@<cluster-host>/?appName=Cluster0`, 계정 비밀번호 포함)은
git에 올리지 않으므로 운영 담당자에게 받아 각자 로컬 `.env`의 `MONGODB_URI`에 붙여넣는다.
Atlas의 Network Access(IP 접근 허용 목록)는 전체 허용(0.0.0.0/0)으로 설정돼 있어 팀원 로컬 IP를
따로 등록할 필요가 없다 — 데모/팀 프로젝트 규모에서 편의성을 우선한 결정이며, 운영 환경으로 갈 때는
반드시 좁혀야 한다.

`mongodb+srv://` 스킴은 `dnspython` 패키지가 있어야 파싱된다(`requirements.txt`에 등록돼 있음 —
설치가 안 됐다면 `pip install -r requirements.txt`를 다시 실행).

## 환경변수를 읽는 단일 진입점 — `src/shared/config`

`src/shared/config/settings.py`의 `Settings` 클래스 하나만 환경변수를 정의한다. API 서버,
collector, 도메인 서비스 어느 계층이든 `os.environ`을 직접 읽지 않고 항상 `get_settings()`로
값을 가져온다.

```python
from src.shared.config import get_settings

settings = get_settings()  # lru_cache로 프로세스당 1회만 생성
client = MongoClient(settings.mongodb_uri)
```

`src/api`가 아니라 `src/shared`에 두는 이유: 설정은 API 서버만의 관심사가 아니다. `src/core`와
`src/collectors`도 설정값이 필요한데, 이들이 `src/api`를 import하면 api → core/collectors 방향인
계층 의존이 역전된다(계층 규칙은 [`layer-responsibilities.md`](./layer-responsibilities.md) 참고).
`src/shared`는 모든 계층이 import해도 되는 최하위 계층이므로 설정 계층을 여기에 둔다.

`Settings`는 `env_file`로 저장소 루트의 `.env`를 직접 읽으므로, collector를 단독 스크립트
(`python -m src.collectors.government_policy.bokjiro`)로 실행할 때도 `load_dotenv()` 호출이 필요 없다.
프로세스 환경변수가 `.env` 파일 값보다 우선한다.

`get_settings()`는 `lru_cache`로 싱글턴을 재사용한다 — 환경변수를 바꿔가며 검증하는 테스트는
`get_settings.cache_clear()`를 호출한다(`tests/conftest.py`가 테스트마다 자동으로 비운다).

## 팀 공유: Infisical (실행 시 주입)

Infisical 프로젝트 자체의 계정 생성/설정은 이 문서의 범위가 아니다(이 표준 문서 세트는 코드/문서
작업이며, 외부 서비스 계정 생성은 팀이 별도로 진행). 이 문서는 **Infisical이 이미 설정돼 있다는
전제 하에, 어떻게 실행하는지**만 규정한다.

```bash
# API 서버
infisical run --env=dev -- uvicorn src.api.main:app --reload

# collector 일괄 실행(cron에서도 동일 패턴)
infisical run --env=prod -- python scripts/run_collectors.py
```

- Infisical 프로젝트에는 `.env.example`에 있는 키 이름과 **동일한 이름**으로 값을 등록한다(코드가
  변수명을 그대로 참조하므로 이름이 어긋나면 인식되지 않음).
- 로컬 `.env`는 Infisical 없이도 바로 개발 가능한 폴백으로 계속 유지한다 — Infisical 계정이 아직
  없는 팀원도 `.env`만 채우면 동일하게 개발할 수 있어야 한다.
- 배포·CI 환경의 비밀값은 지금 GitHub Secrets에 등록된 값이 배포 워크플로를 거쳐 컨테이너
  환경변수로 들어온다. 여기에 비밀관리 도구를 물릴지는 아직 정해지지 않았고, 그 미결정 사항은
  [`limitations.md`](./limitations.md) §1 "배포·CI의 비밀값 주입 도구"가 소유한다 — 확정되면
  이 절에 주입 절차를 적는다.

## 새 환경변수를 추가할 때 체크리스트

1. `.env.example`에 키 이름 + 한 줄 설명 추가.
2. 로컬 `.env`(git에 없음)에도 실제 값 채워 넣기.
3. Infisical 프로젝트에도 같은 이름으로 등록(팀 공유 시점).
4. `src/shared/config/settings.py`의 `Settings`에 필드 추가(필드명은 환경변수명을 소문자로 바꾼
   것과 일치해야 한다 — 예: `YOUTHCENTER_API_KEY` → `youthcenter_api_key`).
5. 이 값을 쓰는 모듈의 docstring에도 "필요 환경변수" 항목으로 반영(`docs/coding-standards.md` §6).
