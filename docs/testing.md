# 테스트 표준

> **이 문서의 역할/범위**: `tests/` 디렉토리 구조, 무엇을 어떤 수준(unit/api)으로 테스트하는지,
> 실제 MongoDB 없이 API를 검증하는 방법(mongomock)을 정의한다. 예외 시나리오를 어떻게 테스트에
> 반영하는지는 [`error-handling-and-logging.md`](./error-handling-and-logging.md)와 함께 본다.
>
> **작성일**: 2026-08-24 · **최종 갱신**: 2026-08-27 · **버전**: 2.1.0

## 디렉토리 구조

```text
tests/
├── conftest.py          # 공용 fixture: fake_db(mongomock), client(TestClient + fake_db 주입)
├── unit/                 # 외부 의존성(DB/네트워크) 없는 순수 로직
│   ├── test_period.py               # judge_period() 5개 상태 분기
│   ├── test_base_collector.py       # BaseCollector 재시도/저장 계약
│   ├── test_job_collectors.py       # 사람인/잡코리아 파싱 헬퍼 + BaseCollector 계약
│   ├── test_activity_collectors.py  # 대외활동 collector 3종 BaseCollector 계약
│   ├── test_normalize.py            # collector 결과 → common_activities 정규화 매핑
│   ├── test_raw_repository.py       # RawRepository dedup/native_id 폴백/타입 조회(mongomock)
│   ├── test_raw_dto_registry.py     # RAW_DTO_MAP ↔ RAW_ID_FIELDS 키 정합성
│   ├── test_run_collectors.py       # scripts/run_collectors.py의 저장 로직(store_collector_result, mongomock)
│   ├── test_activity_repository.py  # ActivityRepository 타입 조회(find_many_typed 등, mongomock)
│   ├── test_common_activity_dto.py  # CommonActivity ↔ ActivityRead 필드명 집합 정합성
│   ├── test_generated_source_enum.py  # RawSource(생성된 Enum) ↔ SOURCE_REGISTRY 정합성
│   ├── test_crawl_runner.py         # build_collectors()를 가짜 collector로 치환해 run_source/run_all의 적재·실패 격리 검증
│   ├── test_crawl_job_repository.py # CrawlJobRepository 상태 전이(pending→running→completed/failed, mongomock)
│   ├── test_openapi_spec.py         # openapi.json ↔ 실제 app.openapi() 드리프트 검증
│   └── test_<source>_parsing.py     # 소스별 collector 파싱 회귀 테스트(fixture 기반, 아래 참고)
├── api/                   # FastAPI 라우터 + 전체 레이어(TestClient + mongomock)
│   ├── test_activities.py
│   ├── test_raw.py                  # /raw/{source} 라우터: Enum 검증, 목록/단건 조회, 삭제
│   └── test_crawl_jobs.py           # /crawl-jobs 라우터: 트리거→상태 조회, run_source/run_all monkeypatch로 네트워크 없이 검증
└── fixtures/               # collector가 실제로 받은 응답 원문(HTML/JSON)을 저장해둔 파일
```

- **unit/**: 네트워크·DB 없이 밀리초 단위로 도는 테스트.
- **api/**: 라우터부터 레포지토리까지 전 계층을 `TestClient`로 검증하되, 실제 MongoDB 대신
  `mongomock`을 쓴다 — 팀원이 로컬에 Mongo를 설치하지 않아도 `pytest`만으로 API를 검증할 수 있게
  하기 위함(데모/온보딩 속도 우선).

## collector 파싱 회귀 테스트 (fixture 기반)

각 collector는 "네트워크 호출"(`_fetch_*_raw`)과 "파싱"(`_parse_*`, 순수 함수)을 분리한다
(`docs/collector-integration.md` §3 체크리스트 1번). `_parse_*`는 raw HTML/JSON 문자열을 인자로
받아 파싱 결과를 반환할 뿐 네트워크 호출이 없으므로, 실제 사이트를 다시 호출하지 않고도 회귀
테스트가 가능하다.

```python
# tests/unit/test_<source>_parsing.py 패턴
def test_parse_list_extracts_expected_fields():
    html = (FIXTURES_DIR / "<source>_list.html").read_text(encoding="utf-8")
    items = <Site>Collector._parse_list(html)
    assert items[0]["title"]
    assert items[0]["period_status"] in {"ongoing", "upcoming", "always_open", "unknown", "expired"}
```

fixture(`tests/fixtures/<source>_list.html` 등)는 실제 사이트에서 한 번 받아 저장해둔 원본이다 —
사이트 구조가 바뀌어 새로 받아야 하면, 해당 collector를 직접 실행해 새 응답을 저장하고 fixture를
교체한다. 사이트 구조 변경 자체를 감지하는 용도는 아니다(그건 여전히 사람이 주기적으로 직접
실행해 확인한다) — 이 테스트가 잡는 것은 "파싱 로직 리팩터링이 기존 동작을 깨뜨렸는지"다.

## 실행법

```bash
cd Project/crawling
pip install -r requirements.txt
pytest -q
```

## mongomock 기반 fixture (실제 Mongo 불필요)

```python
# tests/conftest.py
@pytest.fixture
def fake_db():
    client = mongomock.MongoClient()
    database = client["taco_infocroll_test"]
    database["common_activities"].create_index(
        [("source", 1), ("source_native_id", 1)], unique=True, name="uniq_source_source_native_id"
    )
    return database


@pytest.fixture
def client(fake_db, monkeypatch):
    original_get_db = db_module.get_db
    monkeypatch.setattr(db_module, "get_db", lambda: fake_db)
    app.dependency_overrides[original_get_db] = lambda: fake_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
```

두 곳을 함께 패치하는 이유: `app.dependency_overrides`는 라우터의 `Depends(get_db)`만 바꾸고,
`on_startup`(lifespan)의 `ensure_indexes()`는 Depends를 거치지 않고 직접 `get_db()`를 호출하므로
`db_module.get_db` 자체도 monkeypatch해야 실제 Mongo 접속 시도가 일어나지 않는다.

## 최소 테스트 케이스 예시

```python
# tests/api/test_activities.py 발췌
def test_upsert_is_idempotent_on_source_and_native_id(client):
    first = client.put("/activities", json=SAMPLE_ACTIVITY).json()
    updated_payload = {**SAMPLE_ACTIVITY, "title": "제목 변경됨"}
    second = client.put("/activities", json=updated_payload).json()

    assert first["id"] == second["id"]  # 같은 문서로 upsert됐는지(중복 생성 안 됨)
    listing = client.get("/activities", params={"source": "linkareer"}).json()
    assert listing["total"] == 1
```

이 테스트가 `mongodb-schema.md`의 dedup key 규칙(`source` + `source_native_id`)이 실제로
지켜지는지를 검증하는 지점이다 — 문서와 코드가 어긋나면 이 테스트가 가장 먼저 깨진다.

## 정적 타입 검사(mypy) — 느슨한 설정

`mypy.ini`(저장소 루트)가 설정을 정의한다. `disallow_untyped_defs = False`로 기존 코드에 전부
타입 어노테이션을 강제하지는 않지만, `check_untyped_defs = True`라 타입이 있는 코드끼리는 실제
불일치(예: `None`이 될 수 있는 값을 그대로 인덱싱)를 잡는다. 새 코드를 작성할 때는 함수 시그니처에
타입을 붙이는 것을 기본으로 한다.

```bash
mypy src/   # tests/, scripts/, main.py는 mypy.ini에서 제외됨
```

## API 문서 자동 동기화 — `openapi.json` 드리프트 테스트

라우터/스키마를 고치고 나서 API 문서를 손으로 갱신해야 하는 걸 잊는 문제를 막기 위해, OpenAPI
스펙을 저장소에 파일(`openapi.json`, 루트)로 커밋해두고 `tests/unit/test_openapi_spec.py`가 그
파일과 `app.openapi()`(현재 코드가 만드는 스펙)를 비교한다 — 둘이 다르면 테스트가 실패한다.

```bash
# 라우터/스키마를 고친 뒤 커밋 전에 실행
python scripts/gen_openapi_spec.py   # openapi.json 재생성
python scripts/gen_api_docs.py       # docs/api-reference.md(사람이 읽는 문서) 재생성
pytest -q                            # test_openapi_spec.py가 다시 통과하는지 확인
```

서버 실행 중에만 보이는 Swagger UI(`/docs`)/Redoc(`/redoc`)은 FastAPI가 이미 기본 제공하므로 이
메커니즘과 무관하다 — `openapi.json`/`docs/api-reference.md`는 "서버를 띄우지 않고도, 그리고 git
diff로도" 볼 수 있는 커밋된 스냅샷이라는 점이 다르다. `docs/api-reference.md`는
`scripts/gen_api_docs.py`가 `openapi.json`만 읽어 생성하는 파일이라 손으로 고치지 않는다(파일 상단에
"자동 생성" 경고 포함, `src/common/generated/raw_source_enum.py`와 동일한 관례).

## CI — GitHub Actions

`.github/workflows/ci.yml`이 push/PR마다 `pytest -q`와 `mypy src/`를 실행한다. 로컬에서
`pytest -q`/`mypy src/`가 통과해도 CI가 별도로 다시 검증한다 — 사람이 로컬 실행을 깜빡해도
브랜치 병합 전에 걸러진다.

## 신규 기능 추가 시 최소 기준

- 새 라우터를 추가하면 최소 1개의 happy-path 테스트 + 1개의 실패 케이스(404 등) 테스트를 함께 추가한다.
- 새 순수 함수(정규화, 기간 판정 등)를 추가하면 `tests/unit/`에 분기당 최소 1개 테스트를 추가한다.
- 새 collector를 추가하면 `_parse_*` 함수에 대한 fixture 회귀 테스트를 함께 추가한다(위 절 참고).
