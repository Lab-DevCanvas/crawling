# `src/core/` — 도메인 계층

> 버전: 1.5 · 최종 갱신: 2026-10-10
> 역할/범위: 이 폴더 안에서 파일을 만들거나 고칠 때의 판단 기준만 담는다. 저장소 전체 규칙·명령어·
> 체크리스트는 루트 [`AGENTS.md`](../../AGENTS.md)가 갖는다.

## 이 폴더의 책임

저장 기술(MongoDB)과 전달 방식(HTTP)을 **모르는** 순수 도메인 계층이다. 세 갈래로 나뉜다 —
`types/persistence/`는 MongoDB 문서 구조를 그대로 명시하는 dataclass와 저장 기술과 무관한 문서 계약
상수(스키마/처리 버전, 키워드 검색 대상 필드)를 갖는 **유일 진실**이고, `services/`는 성격이
다른 두 갈래를 하위 패키지로 나눠 갖고(`collection/` — 수집 오케스트레이션과 규칙 정규화,
`refinement/` — AI 데이터 정제 파이프라인), `ports/`는 교체 가능한 의존(저장·실행·AI 공급자)의 추상 인터페이스
(`typing.Protocol`)를 갖는다. API 서버와 배치 스크립트가 이 폴더를 함께 쓴다.

## 이 폴더에서 절대 하지 말 것

- `fastapi`·`pymongo`·`bson`·`src.api`·`src.infra`를 import하지 않는다. 저장이 필요하면 `ports/`의 Protocol을 인자로 받는다.
- **AI 공급자 SDK(`anthropic`·`openai` 등)를 import하지 않는다.** AI가 필요하면 `ports/`의 Protocol을 인자로 받는다 — 어느 공급자인지 몰라야 공급자를 바꾸거나 여러 공급자를 엮을 때 이 폴더를 고치지 않는다. `scripts/check_layer_imports.py`가 막는다.
- 공급자 이름이나 공급자 전용 어휘(모델명, 그 공급자의 도구·응답 개념)를 주석과 docstring에도 적지 않는다 — 공급자를 모르는 계층이 특정 공급자를 설명하면 다음 사람이 그것에 맞춰 짠다.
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
| AI를 쓰는 새 기능 | `ports/<용도>_ai.py`에 **작업 Port**(도메인이 요구하는 일) + **능력 Port**(공급자가 할 수 있는 일) | 정책(프롬프트·인젝션 방어·품질 기준)은 `services/`의 도메인 서비스가 갖고, 공급자 구현은 `src/infra/`에 둔다. 두 겹으로 나누는 이유는 [`docs/architecture.md`](../../docs/architecture.md) "정책이 끼는 의존"이 갖는다 |
| 여러 AI 공급자를 엮는 구성 | 작업 Port를 똑같이 만족시키는 다른 구현 (예: `services/refinement/staged_extractor.py`) | 조립 지점에서 꽂는다 — 호출하는 도메인 모듈은 몇 단계인지 모른다 |
| 새 정제 단계 | `services/refinement/<단계>.py` | `services/refinement/refinement_runner.py`에 연결 + [`docs/data-refinement.md`](../../docs/data-refinement.md) 갱신 |
| 새 소스의 공통 스키마 매핑 | `services/collection/schema_mapping.py`에 `_<site>()` 추가 | `SOURCE_NORMALIZERS`에 등록 |
| 새 소스의 canonical 변환 | `services/collection/canonical_mapping.py`에 `_<site>()` 추가 | `CANONICAL_MAPPERS`에 등록 + `canonical_coverage.py`의 `COVERAGE`에 그 출처가 채우는 필드 경로와 행 설명을 적는다(둘이 어긋나면 테스트가 실패한다) |
| canonical 구조에 필드 추가 | `types/opportunity/models.py` | 저장 자리 외에, 어느 출처가 그것을 채우는지 또는 **왜 아무도 못 채우는지**를 `canonical_coverage.py`에 적는다 — 둘 다 없으면 테스트가 실패한다 |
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
