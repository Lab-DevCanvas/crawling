# `src/collectors/` — 수집 계층

> 버전: 1.4 · 최종 갱신: 2026-11-02
> 역할/범위: 이 폴더 안에서 파일을 만들거나 고칠 때의 판단 기준과, 새 수집 소스를 추가할 때 밟는
> 단계 목록만 담는다. 각 단계의 상세와 소스 13종의 수집 방식은
> [`docs/collector-integration.md`](../../docs/collector-integration.md)가 소유한다. 저장소 전체
> 규칙·명령어·체크리스트는 루트 [`AGENTS.md`](../../AGENTS.md)가 갖는다.

## 이 폴더의 책임

외부 사이트/OpenAPI에서 원본 데이터를 가져와 dict 목록으로 돌려주는 것까지만 한다. 모든 수집기는
`base.py`의 `BaseCollector(ABC)`를 상속해 `source`·`fetch_today()`·`fetch_all()`만 구현하고,
재시도·로컬 저장 정책은 베이스 클래스가 공통으로 처리한다. 소스 등록의 단일 지점은
`registry.py`의 `SOURCE_REGISTRY`, 인스턴스 조립은 `factory.py`, 공통 HTTP 정책은 `http.py`,
단독 실행 본문은 `cli.py`다.

## 이 폴더에서 절대 하지 말 것

- **MongoDB를 모른다.** `pymongo`·`bson`·`src.infra`·`src.api`·`fastapi`를 import하지 않는다. 적재는 호출자(`src/core/services/collection/crawl_runner.py`)가 한다.
- `httpx.get`/`httpx.post`를 직접 부르지 않는다 → `http.py`의 `get()`/`post()`에 `source=`를 넘긴다(그 소스의 타임아웃이 자동으로 붙는다).
- 새 User-Agent 문자열이나 타임아웃 리터럴을 수집기 안에 적지 않는다 → `http.py`의 헤더 상수와 `request_policy(source)`.
- `KST`나 "오늘" 계산을 다시 정의하지 않는다 → `constants.py`의 `KST`, `period.py`의 `today_kst()`.
- 네트워크 호출과 파싱을 한 함수에 섞지 않는다 — `_parse_*`는 원본 문자열만 받는 순수 함수여야 fixture 회귀 테스트가 가능하다.
- 정규화(공통 스키마 변환)를 수집기 안에서 하지 않는다 → `src/core/services/collection/schema_mapping.py`.
- 전역 가변 캐시를 두지 않는다 — 캐시는 인스턴스가 소유하고, 그 수명은 collector가 소유한다.
- `os.environ`을 직접 읽지 않는다 → `from src.shared.config import get_settings`.
- 고정 상수(외부 규격상 못 바꾸는 값)와 조정 가능한 실행 정책을 섞지 않는다 — 전자는 `constants.py`, 후자는 `Settings`.
- 상세 실패를 빈 값으로 바꾸지 않는다 → 예외로 올리고 `self.details.enrich()`에 맡긴다(`outcome.py`). 상세 요청은 `http.py`의 `get_detail()`로 보낸다. 재시도 루프를 수집기에 쓰지 않는다.
- 예외 문구를 그대로 출력하지 않는다 → `http.py`의 `describe_error()`. URL에 키가 있다.
- 만료가 아닌 항목(`always_open`/`unknown`)을 저장에서 빼지 않는다 — "모른다"는 "끝났다"가 아니다.

## 새 수집 소스를 추가하는 절차

각 단계의 근거·코드 예시·주의점은 [`docs/collector-integration.md`](../../docs/collector-integration.md)
§5가 소유한다. 여기서는 순서와 손댈 위치만 적는다.

1. `<category>/<site>/<source>.py`(파일명은 아래 **source 네이밍**으로 정한 source명과 같다) — `<Site>Collector(BaseCollector)` 작성. 네트워크(`_fetch_*_raw`)와 순수 파싱(`_parse_*`)을 분리한다. 파일이 300줄을 넘거나 책임이 셋 이상이면 `client.py` / `parser.py` / `collector.py` 패키지로 나눈다.
2. `<category>/<site>/__main__.py` — `run_source_cli("<source>")` 네 줄. 단독 실행은 `python -m src.collectors.<category>.<site>`.
3. 기간 판정이 필요하면 `period.py`의 `judge_period()`로 기간 필드를 채운다. 클래스에 `fetches_detail`을 선언한다(참이면 `tests/unit/test_detail_atomicity.py` 표에도 더한다).
4. `src/core/services/collection/schema_mapping.py`에 `_<site>(item)` 매핑 함수를 추가하고 `SOURCE_NORMALIZERS`에 등록한다.
5. `src/core/types/persistence/raw/<source>.py`에 raw DTO(dataclass)를 추가하고 `RAW_DTO_MAP`에 등록한다.
6. `registry.py`의 `_NATIVE_ID_FIELDS`에 원본 고유 ID 필드를 등록한다 — 원본에 그런 ID가 없으면 `None`으로 두고 같은 파일의 `CONTENT_HASH_DEDUP_SOURCES`에 이유와 함께 이름을 적는다(내용 해시로 dedup한다는 선언이다).
7. `factory.py`의 `_builders()`에 한 줄 추가한다(API 키가 필요하면 키가 없을 때 `None`을 반환하는 빌더).
8. 코드젠 4종을 전부 다시 돌린다 — `scripts/gen_source_enum.py` / `scripts/gen_raw_item_schemas.py` / `scripts/gen_openapi_spec.py` / `scripts/gen_api_docs.py`. 소스 하나가 늘면 `RawSource` Enum과 raw 응답 유니온이 바뀌고, 그 둘이 `openapi.json`·`docs/api-reference.md`까지 연쇄로 바꾼다(빠뜨리면 어느 검사가 잡는지는 `docs/collector-integration.md` §5의 8단계에 있다).
9. 새 환경변수가 필요하면 `Settings` 필드와 `.env.example` 키를 함께 추가한다.
10. `tests/unit/`에 정규화·순수 로직 테스트와 `_parse_*`의 fixture 회귀 테스트(`tests/fixtures/`에 저장한 실제 응답 기반)를 추가한다.
11. `docs/collector-integration.md` §4의 소스별 수집 흐름 표에 새 행을 추가한다.

이 순서를 지키면 `src/api/`는 전혀 건드리지 않고도 새 소스가 `/activities`에서 바로 조회된다 —
`common_activities`가 이미 소스 불문 공통 스키마이기 때문이다.

**source 네이밍**: 그 사이트의 첫 수집기는 사이트명을 그대로 쓰고(`linkareer`), 같은 사이트에 다른
카테고리 수집기를 덧붙일 때는 `<site>_<category>`로 구분한다(`linkareer_activity`) — raw 컬렉션과
dedup 공간을 분리하기 위함이다. 모듈 파일명은 이 source명과 같다(`linkareer_activity.py`).

## 이 폴더에 적용되는 검사

- `python scripts/check_layer_imports.py` — `fastapi`·`pymongo`·`bson`·`src.api`·`src.infra` 금지.
- `tests/unit/test_collector_factory.py` — `factory.py`의 빌더 목록과 `SOURCE_REGISTRY` 키 집합의 일치.
- `tests/unit/test_raw_dto_registry.py` — native_id 등록 누락, DTO 등록 누락.
- `tests/unit/test_generated_source_enum.py` — `RawSource` 재생성 누락.
- `tests/unit/test_<source>_parsing.py` — fixture 기반 파싱 회귀.
- 이 계층의 로깅 방식은 stdout 진행 출력이다 — 그래서 ruff `T20`(print 금지)의 적용 범위 밖이고,
  `pyproject.toml`의 `per-file-ignores`가 그 범위를 명시한다.

## 관련 문서

- [`docs/collector-integration.md`](../../docs/collector-integration.md) — 공통 인프라, 소스 13종의 수집 흐름, 추가 절차의 상세
- [`docs/mongodb-schema.md`](../../docs/mongodb-schema.md) — raw 컬렉션 구조와 dedup 키
- [`docs/error-handling-and-logging.md`](../../docs/error-handling-and-logging.md) — 수집 계층의 실패 격리와 로깅
- [`docs/testing.md`](../../docs/testing.md) — fixture 기반 파싱 회귀 테스트
- [`docs/secrets-and-config.md`](../../docs/secrets-and-config.md) — 새 환경변수 추가 절차
- [`cron/README.md`](../../cron/README.md) — OS cron으로 수집을 돌리는 방법. **되돌릴 때만 쓴다** — 정기 수집은 오케스트레이터가 소유한다(`docs/airflow-operations.md`)
