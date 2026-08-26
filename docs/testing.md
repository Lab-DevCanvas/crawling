# 테스트 표준

> **이 문서의 역할/범위**: `tests/` 디렉토리 구조, 무엇을 어떤 수준(unit/api)으로 테스트하는지,
> 실제 MongoDB 없이 API를 검증하는 방법(mongomock)을 정의한다. 예외 시나리오를 어떻게 테스트에
> 반영하는지는 [`error-handling-and-logging.md`](./error-handling-and-logging.md)와 함께 본다.
>
> **작성일**: 2026-08-24 · **최종 갱신**: 2026-08-26 · **버전**: 1.4.0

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
│   └── test_common_activity_dto.py  # CommonActivity ↔ ActivityRead 필드명 집합 정합성
├── api/                   # FastAPI 라우터 + 전체 레이어(TestClient + mongomock)
│   ├── test_activities.py
│   └── test_raw.py                  # /raw/{source} 라우터: Enum 검증, 목록/단건 조회
└── fixtures/               # 테스트용 샘플 데이터(현재는 비어있음, 필요해지면 추가)
```

- **unit/**: 네트워크·DB 없이 밀리초 단위로 도는 테스트. collector의 fetch 로직처럼 실제 사이트를
  호출해야 하는 부분은 여기서 다루지 않는다(그건 각 collector를 `python <module>.py`로 직접 실행해
  결과 JSON을 눈으로 확인하는 기존 수동 검증 방식을 그대로 유지한다).
- **api/**: 라우터부터 레포지토리까지 전 계층을 `TestClient`로 검증하되, 실제 MongoDB 대신
  `mongomock`을 쓴다 — 팀원이 로컬에 Mongo를 설치하지 않아도 `pytest`만으로 API를 검증할 수 있게
  하기 위함(데모/온보딩 속도 우선).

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

## 신규 기능 추가 시 최소 기준

- 새 라우터를 추가하면 최소 1개의 happy-path 테스트 + 1개의 실패 케이스(404 등) 테스트를 함께 추가한다.
- 새 순수 함수(정규화, 기간 판정 등)를 추가하면 `tests/unit/`에 분기당 최소 1개 테스트를 추가한다.
- CI 파이프라인 구성은 이번 범위 밖이며, 로컬에서 `pytest -q`가 통과하는 것을 최소 기준으로 삼는다.
