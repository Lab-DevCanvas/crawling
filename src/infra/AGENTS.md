# `src/infra/` — 저장소 구현 계층

> 버전: 2.1 · 최종 갱신: 2026-10-07
> 역할/범위: 이 폴더 안에서 파일을 만들거나 고칠 때의 판단 기준만 담는다. 저장소 전체 규칙·명령어·
> 체크리스트는 루트 [`AGENTS.md`](../../AGENTS.md)가 갖는다.

## 이 폴더의 책임

`src/core/ports/`의 Protocol을 실제 저장 기술로 만족시키는 구현체와 연결을 갖는다. **저장 기술의
문법이 저장소에서 유일하게 등장해도 되는 곳**이다 — 문서 저장소 쿼리도, 관계형 테이블 정의도
여기 말고 다른 계층에 나타나면 레이어 검사기가 막는다(루트 `AGENTS.md`의 계층표).

저장소가 둘이라 폴더가 갈린다.

| 폴더 | 담는 것 |
|---|---|
| `repositories/`, `db.py`, `crawl_runner.py`, `crawl_storage.py`, `raw_document_reader.py` | 문서 저장소 — 원본과 그 버전 이력, 수집 단계 결과 |
| `postgres/` | 관계형 저장소 — 정제가 끝난 구조화 Opportunity |

두 저장소는 서로를 모른다. 무엇을 어느 쪽에 두는지와 그 근거는
[`docs/schema-redesign-plan.md`](../../docs/schema-redesign-plan.md)가 소유한다.

한 컬렉션에 대한 접근 진입점은 그 컬렉션의 `<domain>_repository.py` 하나다. API 서버와 배치 스크립트가 같은 클래스를 공유한다 — 그래서
repository는 `src/api/`가 아니라 여기에 있다. `db.py`는 `MongoClient` 싱글턴과 중앙 인덱스 생성을,
`crawl_runner.py`/`crawl_storage.py`/`raw_document_reader.py`는 배치 경로의 Port 어댑터를 담당한다.

## 관계형 저장소에 무언가를 더할 때

| 무엇을 | 어디에 | 함께 해야 할 것 |
|---|---|---|
| 새 테이블 | `postgres/opportunity_tables.py` | 마이그레이션 리비전 생성(아래) + `tests/unit/test_postgres_schema.py`가 요구하는 대조 통과 |
| 계정 계층의 새 테이블 | `postgres/account_tables.py` | 같은 절차. **메타데이터가 따로다** — 기존 검사 둘이 개편 메타데이터 전체를 돌며 개편 리비전·canonical 구조와 대조하므로, 같은 메타데이터에 얹으면 그 검사들이 계정 테이블을 개편 대상으로 오해한다. 새 메타데이터를 만들면 `migrations/env.py`의 목록에 더해야 한다(빠뜨리면 `alembic check`가 실제 차이가 아닌 것을 차이로 보고한다) |
| 기존 테이블에 칼럼 | 같은 파일 | 도메인 구조(`src/core/types/opportunity/models.py`)에도 대응 필드가 있어야 한다 — `tests/unit/test_opportunity_storage_contract.py`가 양방향으로 막는다 |
| 어휘(ENUM)에 값 | `src/core/types/opportunity/enums.py` | **마이그레이션에 `ALTER TYPE ... ADD VALUE` 리비전을 따로 만든다.** 자동 생성은 이 변화를 잡지 못한다 |

마이그레이션은 `DATABASE_URL`이 있을 때만 만들 수 있다.

```bash
python -m alembic revision --autogenerate -m "<무엇을 바꿨는지>"
python -m alembic upgrade head
```

접속 문자열이 없으면 위 명령은 무엇을 채워야 하는지 적으며 실패한다 — 조용히 넘어가지 않는다.

## 이 폴더에서 절대 하지 말 것

- `fastapi`나 `src.api`를 import하지 않는다(자기를 쓰는 상위 계층을 역참조하지 않는다).
- 비즈니스 규칙(페이지 크기 상한, 상태 전이 판정 등)을 여기 두지 않는다 → `src/api/services/`.
- 한 컬렉션에 대한 두 번째 진입점을 만들지 않는다. 책임이 불어나면 `<domain>_<책임>.py` 부속 모듈로 나누되, 호출자가 보는 클래스와 공개 메서드 시그니처(Port 포함)는 그대로 유지한다.
- 같은 필터 규칙을 조회 경로마다 복제하지 않는다 → `<domain>_query_builder.py`의 순수 함수를 공유한다.
- 문서 구조 계약에 해당하는 상수(스키마 버전, 검색 대상 필드)를 여기 정의하지 않는다 → `src/core/types/persistence/`.
- 새 컬렉션을 만들면서 인덱스 검토를 미루지 않는다 — 인덱스 누락은 에러도 테스트 실패도 없이 그냥 느려질 뿐이라 나중에 알아채기 어렵다.
- `os.environ`을 직접 읽지 않는다 → `from src.shared.config import get_settings`.

## 새 파일을 어디에 만드는가

| 만들려는 것 | 위치 | 함께 해야 할 것 |
|---|---|---|
| 새 컬렉션 접근 | `repositories/<domain>_repository.py` | `src/core/ports/<domain>_repository.py`에 Protocol, `__init__`에서 인덱스 보장 |
| 커진 repository의 책임 분리 | `repositories/<domain>_<책임>.py` | 진입점 repository가 위임만 한다(공개 계약 불변) |
| 계정·인증 어댑터 | `auth/<무엇>.py` | `src/core/ports/`의 계정 Port 충족. 토큰 서명·세션 저장·제공자 검증이 각각 따로 있다. 정책(수명·역할 판정·프로필 규칙)은 여기 두지 않는다 — `src/core/services/account/`가 갖는다 |
| 배치가 쓰는 동작 어댑터 | `<동작>.py` (예: `crawl_storage.py`) | `src/core/ports/<동작>.py`의 Protocol 충족 |
| 새 AI 공급자 어댑터 | `ai_<공급자>.py` | `src/core/ports/`의 능력 Port 충족. **벤더 SDK를 import하는 곳은 여기뿐이다.** 주소는 `ai_endpoints.py`로 조립하고 기본값은 `Settings`에서 받는다(구현에 기본값을 두면 설정을 갈아도 옛 주소를 쓰는 경로가 남는다). 키·모델도 받는다 — 여기서 설정을 직접 읽지 않는다. SDK 이름을 `scripts/checks/layer_imports.py`의 `AI_PROVIDER_SDKS`에 등록해야 도메인 쪽 금지가 실제로 걸린다 |
| 프롬프트·인젝션 방어 변경 | 여기가 아니다 — `src/core/services/`의 도메인 서비스 | 공급자 구현에 두면 공급자를 더할 때마다 다시 구현해야 하고, 한 번 빠뜨리면 그 경로의 방어만 조용히 사라진다 |
| 중앙 인덱스 추가 | `db.py`의 `ensure_indexes()` | [`docs/mongodb-schema.md`](../../docs/mongodb-schema.md) 인덱스 목록 갱신 |

테스트는 `tests/unit/test_<domain>_repository.py`에 mongomock으로 둔다(실제 MongoDB 불필요).

## 이 폴더에 적용되는 검사

- `python scripts/check_layer_imports.py` — `fastapi`·`src.api` 금지.
- `python -m mypy src/` — Protocol을 구조적으로 만족하는지(명시적 상속이 없으므로 여기서만 드러난다).
- `.github/workflows/server-verify.yml` — 배포된 서버에서 upsert 키 중복이 실제로 없는지 매일 실측한다.

## 관련 문서

- [`docs/mongodb-schema.md`](../../docs/mongodb-schema.md) — 컬렉션 구조, dedup 키, 인덱스, 버전 이력, 검색 설계
- [`docs/layer-responsibilities.md`](../../docs/layer-responsibilities.md) — repository 위치 규칙과 부속 모듈 분해 기준
- [`docs/architecture.md`](../../docs/architecture.md) — Port 구현과 조립 지점
- [`docs/testing.md`](../../docs/testing.md) — mongomock fixture

AI 검색 어댑터와 pgvector 저장소의 현재 구조는 [AI 검색](../../docs/ai-search.md)을 따른다.
