# `src/infra/` — 저장소·외부 API 구현 계층

> 버전: 1.1 · 최종 갱신: 2026-10-01
> 역할/범위: 이 폴더 안에서 파일을 만들거나 고칠 때의 판단 기준만 담는다. 저장소 전체 규칙·명령어·
> 체크리스트는 루트 [`AGENTS.md`](../../AGENTS.md)가 갖는다.

## 이 폴더의 책임

`src/core/ports/`의 Protocol을 실제 MongoDB·PostgreSQL·Google API로 만족시키는 구현체와 DB 연결을 갖는다. MongoDB 쿼리
문법이 저장소에서 유일하게 등장해도 되는 곳이고, 한 컬렉션에 대한 접근 진입점은 그 컬렉션의
`<domain>_repository.py` 하나다. API 서버와 배치 스크립트가 같은 클래스를 공유한다 — 그래서
repository는 `src/api/`가 아니라 여기에 있다. `db.py`는 `MongoClient` 싱글턴과 중앙 인덱스 생성을,
`crawl_runner.py`/`crawl_storage.py`/`raw_document_reader.py`는 배치 경로의 Port 어댑터를 담당한다.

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
| 배치가 쓰는 동작 어댑터 | `<동작>.py` (예: `crawl_storage.py`) | `src/core/ports/<동작>.py`의 Protocol 충족 |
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
