# `src/core/` — 도메인 계층

> 버전: 1.4 · 최종 갱신: 2026-10-07
> 역할/범위: 이 폴더 안에서 파일을 만들거나 고칠 때의 판단 기준만 담는다. 저장소 전체 규칙·명령어·
> 체크리스트는 루트 [`AGENTS.md`](../../AGENTS.md)가 갖는다.

## 이 폴더의 책임

저장 기술(MongoDB)과 전달 방식(HTTP)을 **모르는** 순수 도메인 계층이다. 세 갈래로 나뉜다 —
`types/persistence/`는 MongoDB 문서 구조를 그대로 명시하는 dataclass와 저장 기술과 무관한 문서 계약
상수(스키마/처리 버전, 키워드 검색 대상 필드)를 갖는 **유일 진실**이고, `services/`는 성격이
다른 두 갈래를 하위 패키지로 나눠 갖고(`collection/` — 수집 오케스트레이션과 공통 스키마 매핑,
`refinement/` — AI 데이터 정제 파이프라인), `ports/`는 저장·실행 동작의 추상 인터페이스
(`typing.Protocol`)를 갖는다. API 서버와 배치 스크립트가 이 폴더를 함께 쓴다.

## 이 폴더에서 절대 하지 말 것

- `fastapi`·`pymongo`·`bson`·`src.api`·`src.infra`를 import하지 않는다. 저장이 필요하면 `ports/`의 Protocol을 인자로 받는다.
- MongoDB 핸들(`Database`/`Collection`)을 인자로 받지 않는다 — 받는 순간 저장 기술이 도메인으로 새어 들어온다. 동작 단위 Port를 받는다.
- 구체 구현 클래스를 import하거나 생성하지 않는다. 조립은 `src/api/deps.py`와 `scripts/`에서만 한다.
- `os.environ`을 직접 읽지 않는다 → `from src.shared.config import get_settings`.
- pydantic 요청/응답 모델을 여기 만들지 않는다 → `src/api/schemas/`.
- Port에 "언젠가 쓸 것 같은" 메서드를 미리 넣지 않는다 — 호출자가 실제로 부르는 시그니처만 담는다.
- 전역 가변 캐시(모듈 전역 dict)를 두지 않는다 — 인스턴스가 캐시를 소유하고 수명도 소유자가 갖는다.

## 새 파일을 어디에 만드는가

| 만들려는 것 | 위치 | 함께 해야 할 것 |
|---|---|---|
| canonical Opportunity에 필드 추가 | `types/opportunity/models.py` | 관계형 저장 모델(`src/infra/postgres/opportunity_tables.py`)에 저장할 자리 + 마이그레이션. 자리를 두지 않기로 했다면 `tests/unit/test_opportunity_storage_contract.py`의 목록에 **이유를 적는다** |
| canonical Opportunity의 어휘에 값 추가 | `types/opportunity/enums.py` | 마이그레이션에 `ALTER TYPE ... ADD VALUE` 리비전(자동 생성이 못 잡는 변화다) |
| 새 컬렉션의 문서 구조 정의 | `types/persistence/<name>.py` (dataclass) | [`docs/mongodb-schema.md`](../../docs/mongodb-schema.md) 갱신 |
| 새 소스의 raw 문서 구조 | `types/persistence/raw/<source>.py` | `raw/__init__.py`의 `RAW_DTO_MAP` 등록 + `python scripts/gen_raw_item_schemas.py` |
| 새 저장소 계약 | `ports/<name>_repository.py` (Protocol) | `src/infra/repositories/`에 구현, `src/api/deps.py`에 배선 |
| 실행·저장 등 동작 단위 계약 | `ports/<동작>.py` (예: `crawl_storage.py`) | `src/infra/`에 어댑터 구현 |
| 새 정제 단계 | `services/refinement/<단계>.py` | `services/refinement/refinement_runner.py`에 연결 + [`docs/data-refinement.md`](../../docs/data-refinement.md) 갱신 |
| 새 소스의 공통 스키마 매핑 | `services/collection/schema_mapping.py`에 `_<site>()` 추가 | `SOURCE_NORMALIZERS`에 등록 |
| `common_activities`에 필드 하나 추가 | `types/persistence/common_activity.py`의 `CommonActivity` | 절차 전체(복원 등록·응답 노출·채우는 시점·버전 상수·코드젠)는 [`docs/mongodb-schema.md`](../../docs/mongodb-schema.md) "`common_activities`에 필드를 하나 추가하는 절차"가 소유한다 — 그대로 따른다 |

새 순수 함수에는 분기당 최소 1개의 단위 테스트를 `tests/unit/`에 함께 둔다.

## 이 폴더에 적용되는 검사

- `python scripts/check_layer_imports.py` — `src/core/` 전체의 금지 import(`fastapi`, `pymongo`, `bson`, `src.api`, `src.infra`).
- `python -m mypy src/ scripts/` — Protocol과 구현의 구조적 일치는 여기서 드러난다(명시적 상속이 없으므로).
- pre-commit `raw-item-schemas-drift` 훅이 `types/persistence/raw/` 변경 시 자동으로 돈다.

## 관련 문서

- [`docs/architecture.md`](../../docs/architecture.md) — 왜 Protocol인지, Port에 무엇을 넣는지, 조립 지점
- [`docs/layer-responsibilities.md`](../../docs/layer-responsibilities.md) — 레이어별 책임표
- [`docs/mongodb-schema.md`](../../docs/mongodb-schema.md) — 컬렉션 구조와 dedup 키
- [`docs/data-refinement.md`](../../docs/data-refinement.md) — 정제 파이프라인 각 단계
- [`docs/collector-integration.md`](../../docs/collector-integration.md) — 수집 결과가 적재되는 흐름

AI 검색 타입은 `src/core/types/ai_search.py`, 정책·표본 색인 로직은 `src/core/services/search_policy.py`와
`src/core/services/search_indexing.py`, 외부 동작 계약은 `src/core/ports/ai_search.py`가 맡는다.
