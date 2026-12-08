# 테스트 표준

> 버전: 1.9 · 최종 갱신: 2026-12-08
> 역할/범위: `tests/` 디렉토리 구조, 무엇을 어떤 수준(unit/api)으로 테스트하는지, 실제 MongoDB
> 없이 API를 검증하는 방법(mongomock)을 정의한다. 예외 시나리오를 어떻게 테스트에 반영하는지는
> [`error-handling-and-logging.md`](./error-handling-and-logging.md)와 함께 본다.

## 무엇을 어디에 두는가

폴더 트리 자체는 [`directory-structure.md`](./directory-structure.md)가 소유한다. 여기서는 새 테스트를
어느 폴더에 둘지 정하는 기준만 정의한다 — 개별 테스트 파일 목록은 적지 않는다(파일이 늘 때마다 두
곳을 고쳐야 하고, 실제 목록은 `tests/` 자체가 언제나 정확하다).

| 폴더 | 무엇을 두나 | 외부 의존성 |
|---|---|---|
| `tests/conftest.py` | 공용 fixture — `fake_db`(mongomock), `client`(TestClient + `fake_db` 주입) | — |
| `tests/unit/` | 순수 로직: 기간 판정·정규화·정제 파이프라인 각 단계·파싱 헬퍼·presenter·레지스트리/생성물 정합성, 그리고 mongomock만 쓰는 repository/service 테스트 | 없음(네트워크·실제 DB 모두 없음) |
| `tests/api/` | 라우터부터 repository까지 전 계층을 `TestClient`로 통과시키는 테스트 — 라우터 1개당 1파일 | mongomock |
| `tests/fixtures/` | collector가 실제로 받은 응답 원문(HTML/JSON/XML)과, 정적 검사 스크립트가 "이건 위반으로 잡혀야 한다"를 확인할 때 쓰는 의도적 위반 샘플, 그리고 AI 공급자에게 보내는 요청의 골든(`ai_contract/`) | — |

`tests/api/`가 실제 MongoDB 대신 `mongomock`을 쓰는 이유는 팀원이 로컬에 Mongo를 설치하지 않아도
`pytest` 하나로 API 전체를 검증할 수 있게 하기 위해서다.

정적 규격 검사 스크립트(`scripts/check_*.py`)도 `tests/unit/`에 대응 테스트가 있다 — 검사기 자체가
고장나면 규칙이 조용히 꺼지기 때문에, `tests/fixtures/`의 의도적 위반 파일을 넣었을 때 실제로
위반으로 잡히는지까지 확인한다. 각 검사기가 언제 도는지는 [`ci-cd.md`](./ci-cd.md)를 본다.

## collector 파싱 회귀 테스트 (fixture 기반)

각 collector는 "네트워크 호출"(`_fetch_*_raw`)과 "파싱"(`_parse_*`, 순수 함수)을 분리한다
([`collector-integration.md`](./collector-integration.md) §5 체크리스트 1번). `_parse_*`는 raw HTML/JSON 문자열을 인자로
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

fixture(`tests/fixtures/<source>_list.html` 등)는 실제 사이트에서 한 번 받아 저장해둔 **응답
원문**이다. 사이트 구조 변경 자체를 감지하는 용도는 아니다(그건 여전히 사람이 주기적으로 직접
실행해 확인한다) — 이 테스트가 잡는 것은 "파싱 로직 리팩터링이 기존 동작을 깨뜨렸는지"다.

### fixture를 새로 받아 교체하는 절차

collector를 그냥 실행하면 원문은 남지 않는다 — `BaseCollector.save()`가 남기는 것은 파싱이 끝난
items이고, 파싱 테스트가 먹는 것은 원문 문자열이다. 그래서 원문 덤프는 전용 진입점
`scripts/dump_fixture.py`가 한다(받아서 그대로 쓰기만 하고 파싱도 적재도 하지 않는다).

1. 그 소스가 실제로 어떻게 호출하는지 확인한다 — 패키지로 쪼갠 collector는 `client.py`, 단일 파일
   collector는 `<source>.py`의 `_fetch_*_raw`가 단일 출처다. 거기서 **URL, 요청 방식(GET/POST),
   POST면 폼 데이터, 프리셋 위에 더 얹는 헤더, `verify`/`follow_redirects` 인자**를 그대로 읽는다.
   요청이 collector와 다르면 저장한 원문도 collector가 보는 것과 달라진다.
2. GET으로 받는 소스는 URL만 넘기면 된다.

   ```bash
   cd <저장소 루트>
   python scripts/dump_fixture.py "<1번에서 확인한 URL>" tests/fixtures/<source>_list.html \
       --source <소스명> --headers <default | calendar-html | calendar-json>
   ```

   `--headers`는 `src/collectors/http.py`의 헤더 상수에 대응한다 — 헤더가 다르면 사이트가 다른
   HTML을 돌려주므로, collector가 실제로 보내는 것과 같은 프리셋을 골라야 저장한 원문이
   collector가 보는 것과 같아진다. 소스가 그 위에 더 얹는 헤더는 `--header "이름: 값"`으로 하나씩
   더한다(여러 번 쓸 수 있다).
3. POST로 받는 소스는 폼 데이터를 **JSON 파일**로 만들어 넘긴다 — 필드가 스무 개를 넘는 소스가
   있어 명령줄에 나열하지 않는다. 1번에서 읽은 폼 데이터 dict를 그대로 `{"필드명": "값"}` JSON으로
   옮겨 적으면 된다(커밋하지 않는 임시 파일이다).

   ```bash
   python scripts/dump_fixture.py "<1번에서 확인한 URL>" tests/fixtures/<source>_list.json \
       --source <소스명> --method post --form-data <폼 데이터 JSON 경로> \
       --header "X-Requested-With: XMLHttpRequest"
   ```

   `_fetch_*_raw`가 `verify=False`(TLS 검증을 끄는 소스)나 `follow_redirects=True`를 쓰면
   `--insecure`·`--follow-redirects`를 같이 준다. 쓰지 않는 소스에는 켜지 않는다.
4. `pytest tests/unit/test_<source>_parsing.py`를 돌려 파싱 결과를 확인하고, 새 구조에 맞게
   `_parse_*`를 고친다. fixture 교체와 파서 수정은 같은 작업에서 함께 커밋한다.
5. 인증키가 URL 쿼리에 들어가는 OpenAPI 소스는 커밋 전에 받은 원문에 키 문자열이 남아 있지
   않은지 확인한다.

## 실행법

```bash
cd <저장소 루트>
pip install -r requirements.txt
pytest -q
```

## 사람이 손으로 부르는 예행연습

`tests/rehearsal/`에 있는 것은 자동 수집에 걸리지 않는다 — 파일 이름이 `test_`로 시작하지 않는다.

**왜 거기 두는가**: 자동 검사가 고정하는 것은 "서버가 이렇게 답한다"다. 예행연습이 묻는 것은
다른 질문이다 — **그 서버를 실제로 띄워서 클라이언트가 일을 끝낼 수 있는가.** 그 답은 서버 응답이
전부 맞는 것과 별개로 갈린다(클라이언트가 세션을 못 알아보는 식으로).

**왜 CI에 넣지 않는가**: 빌드된 클라이언트와 Node를 요구하고, 묻는 것이 "기동이 되는가"다. 같은
사실 중 **결정적으로 판정되는 것**은 자동 검사가 들고 있어야 한다. 예행연습에서 깨지면 그 자동
검사가 모자랐다는 뜻이고, 그때 할 일은 예행연습을 고치는 것이 아니라 그쪽에 사실을 하나 더
세우는 것이다.

그 안의 출력은 사람이 읽는 것이므로 `T20`(print 금지)을 적용하지 않고, 한국어를 출력하면 콘솔
인코딩 고정을 부르게 검사한다 — 범위는 `scripts/checks/console_encoding.py`가 소유한다.

## 바깥으로 나가는 호출은 **기계가 막는다**

위 표의 "없음(네트워크·실제 DB 모두 없음)"은 글로만 적혀 있었고, **강제하는 것이 없었다.** 그래서
이 저장소의 배포 리허설이 실제 클라우드 API를 두 번 호출했다(둘 다 읽기였고 권한 거부로 끝났다).
규칙이 글로만 있으면 지켜지는지는 사람이 매번 확인해야 한다.

지금은 두 겹으로 막는다.

| 무엇이 나가는가 | 어떻게 막나 |
|---|---|
| **이 프로세스**의 연결 | `tests/conftest.py`의 `no_outbound_network`가 바깥 주소로 거는 연결을 거절한다. 이 기계 안에서 끝나는 것은 통과시킨다 — `asyncio`가 loopback 소켓쌍으로 이벤트 루프를 깨우므로, 그것까지 막으면 비동기 테스트가 통째로 깨진다 |
| **자식 프로세스**의 호출 | 소켓 가로채기가 닿지 않는다. 그래서 `tests/deploy/`는 `PATH`를 좁혀 **진짜 명령 자체가 보이지 않게** 한다 — 대역을 못 찾으면 "그런 명령이 없다"로 끝나고, 조용히 진짜에 말을 걸 길이 없다 |

바깥에 말을 걸어야 하는 테스트는 `@pytest.mark.allow_network`를 붙인다. 유예가 아니라 **그 테스트가
바깥에 말을 건다는 선언**이고, 붙은 자리는 검색으로 전부 드러난다.

**막는 것만으로는 모자랐다.** 소켓을 거절해도 pymongo는 바로 포기하지 않고 서버 선택 제한(요청
경로 5초, 배치 경로 30초)을 다 기다린다. 담기 실패를 삼키는 자리(감사 기록, 지표 회차)가 그런
자리라, 시험은 **통과하면서** 그 시간을 전부 썼다 — 전체 묶음 12분 중 6분 반이 기다림이었다.
그래서 `tests/conftest.py`의 `database_fails_fast`가 테스트에서만 그 제한을 20밀리초로 줄인다.
결론은 같고(닿지 못하면 `PyMongoError`) 거기 이르는 시간만 줄어든다.

### 셸 스크립트를 돌리는 테스트

`bash`를 **이름으로 찾지 않는다.** Windows에서 이름으로만 찾으면 WSL의 bash가 잡혀 이 저장소의
경로를 열지 못하고, 그러면 "돌 수 없는 환경"으로 판정해 건너뛴다 — 같은 기계에 쓸 수 있는 bash가
있는데도 그랬고, 그래서 셸 스크립트를 확인하는 테스트 둘이 사람의 기계에서 **한 번도 돌지 않았다.**
건너뛴 테스트는 초록으로 보이므로 아무도 알아채지 못한다.

판정과 경로 변환은 `tests/shell.py`가 소유한다. 세 자리가 같은 판정을 쓰므로 한 곳에 둔다.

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

**세 번째 자리가 있다.** 앱이 `from src.infra.db import get_db`로 이름을 들고 있으면, 그 앱이
기동할 때 부르는 `get_db()`는 위 둘 중 어느 것에도 걸리지 않는다(import 시점에 붙잡은 함수
객체다). 평가 작업대가 그 자리에서 감사 원장을 세우고 있었고, 그래서 **그 손잡이로 나간 쓰기는
"원장에 쓰지 않는다"를 지키는 그물망에 보이지 않았다.** 앱 모듈이 이름을 들고 있으면
`monkeypatch.setattr(그_모듈, "get_db", ...)`까지 해야 그물이 닫힌다.

### 보관 기간이 있는 저장소에는 **지나간 날짜를 적지 않는다**

TTL로 문서를 지우는 컬렉션(감사·질문 기록·수집 실패·세션 등)에 날짜를 적어 두면, 그 날이 기간을
넘기는 날 저장소가 문서를 지우고 **코드가 바뀌지 않았는데** 시험이 깨진다. 실제로 그렇게 깨졌다.
시각은 지금에서 거슬러 잡는다. 규칙과 대상 저장소 목록은
`tests/unit/test_dated_fixtures.py`가 소유하고, 그 시험이 전체 시험 묶음을 훑어 막는다.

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

`pyproject.toml`의 `[tool.mypy]`가 설정을 정의한다. `disallow_untyped_defs = False`로 기존 코드에 전부
타입 어노테이션을 강제하지는 않지만, `check_untyped_defs = True`라 타입이 있는 코드끼리는 실제
불일치(예: `None`이 될 수 있는 값을 그대로 인덱싱)를 잡는다. 새 코드를 작성할 때는 함수 시그니처에
타입을 붙이는 것을 기본으로 한다.

```bash
mypy src/ scripts/ dags/   # tests/는 [tool.mypy]의 exclude에서 제외됨(그 근거는 같은 설정의 주석)
```

## API 문서 자동 동기화 — 드리프트 테스트 두 구간

라우터/스키마를 고치고 나서 API 문서를 손으로 갱신해야 하는 걸 잊는 문제를 막기 위해, OpenAPI
스펙을 저장소에 파일(`openapi.json`, 루트)로 커밋해두고 두 구간을 각각 테스트가 지킨다.

| 구간 | 테스트 | 어긋나면 |
|---|---|---|
| 코드 → `openapi.json` | `tests/unit/test_openapi_spec.py` | `python scripts/gen_openapi_spec.py` |
| `openapi.json` → `docs/api-reference.md` | `tests/unit/test_api_reference_docs.py` | `python scripts/gen_api_docs.py` |

```bash
# 라우터/스키마를 고친 뒤 커밋 전에 실행
python scripts/gen_openapi_spec.py   # openapi.json 재생성
python scripts/gen_api_docs.py       # docs/api-reference.md(사람이 읽는 문서) 재생성
pytest -q                            # 두 드리프트 테스트가 다시 통과하는지 확인
```

서버 실행 중에만 보이는 Swagger UI(`/docs`)/Redoc(`/redoc`)은 FastAPI가 이미 기본 제공하므로 이
메커니즘과 무관하다 — `openapi.json`/`docs/api-reference.md`는 "서버를 띄우지 않고도, 그리고 git
diff로도" 볼 수 있는 커밋된 스냅샷이라는 점이 다르다. `docs/api-reference.md`는
`scripts/gen_api_docs.py`가 `openapi.json`만 읽어 생성하는 파일이라 손으로 고치지 않는다(파일 상단에
"자동 생성" 경고 포함, `src/shared/generated/raw_source_enum.py`와 동일한 관례).

## CI

여기 적힌 테스트·타입 검사는 push/PR마다 CI에서도 다시 돌아간다 — 사람이 로컬 실행을 깜빡해도
브랜치 병합 전에 걸러진다. 어떤 워크플로가 무엇을 언제 검사하는지, lint·커버리지 게이트·생성물
드리프트 검사까지 포함한 전체 목록은 [`ci-cd.md`](./ci-cd.md)에 있다.

## 신규 기능 추가 시 최소 기준

- 새 라우터를 추가하면 최소 1개의 happy-path 테스트 + 1개의 실패 케이스(404 등) 테스트를 함께 추가한다.
- 새 순수 함수(정규화, 기간 판정 등)를 추가하면 `tests/unit/`에 분기당 최소 1개 테스트를 추가한다.
- 새 collector를 추가하면 `_parse_*` 함수에 대한 fixture 회귀 테스트를 함께 추가한다(위 절 참고).
