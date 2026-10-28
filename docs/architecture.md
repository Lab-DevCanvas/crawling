# 아키텍처 — `core/ports/` 의존성 역전 패턴

> 버전: 1.6 · 최종 갱신: 2026-10-28
> 역할/범위: 상위 계층(`src/api/services/*.py`와 `src/core/services/`의 배치 실행기)이
> `src/infra/`의 구체 구현을 직접 참조하지 않고 `src/core/ports/*.py`(추상 인터페이스)에만
> 의존하는 이유와 규칙을 정의한다. 각 레이어에 "무엇을 두는가"는
> [`layer-responsibilities.md`](./layer-responsibilities.md), 폴더 트리 전체는
> [`directory-structure.md`](./directory-structure.md)를 본다 — 이 문서는 그 트리 중
> `core/ports/`가 "왜 존재하는가" 하나만 다룬다.

## 왜 인터페이스로 분리하는가

핵심 원칙은 "서비스 계층이 구체 구현이 아니라 계약(interface)에 의존한다"는 것이다. 이 저장소는
그 원칙을 다음 레이어 구성으로 구현한다:

| 레이어 | 위치 | 역할 |
|---|---|---|
| 도메인 서비스 | `src/core/services/` | 수집 오케스트레이션(`collection/crawl_runner.py`), 공통 스키마 정규화(`collection/schema_mapping.py`), 2단계 정제 파이프라인(`refinement/refinement_runner.py`)의 도메인 로직 — 저장은 전부 Port를 통해서만 한다 |
| Port | `src/core/ports/` | 교체 가능한 의존의 추상 인터페이스(`typing.Protocol`) — 문서·관계형 저장소(`opportunity_repository.py`)와 AI 공급자(`refinement_ai.py`, `ai_search.py`) |
| 도메인 타입 | `src/core/types/persistence/` | MongoDB 문서 구조를 그대로 반영하는 dataclass |
| 인프라 | `src/infra/repositories/` | Port를 만족하는 문서 저장소 구체 구현 |
| 인프라(관계형) | `src/infra/postgres/` | 구조화된 Opportunity의 테이블·변환·Port 구현 |
| 공용 최하위 계층 | `src/shared/` | 모든 계층이 import해도 되는 코드 — 설정(`config/`, [`secrets-and-config.md`](./secrets-and-config.md))과 코드젠 산출물(`generated/`) |
| 인프라(저장소 밖 구현) | `src/infra/` | DB 연결(`db.py`)과 배치용 Port 구현체(`crawl_storage.py`, `raw_document_reader.py`, `crawl_runner.py`) |
| DI 조립 | `src/api/deps.py`(API 경로) · `scripts/`(배치 경로) | 구체 클래스를 조립해 주입하는 지점(아래 "조립은 두 곳에서만 한다" 참고) |

## 저장소가 둘일 때의 조립

정제 배치는 Port 둘을 받는다 — 문서 저장소 쪽과 관계형 저장소 쪽. **후자는 없어도 된다.** 접속
문자열이 없으면 조립 지점이 그 Port를 넘기지 않고, 배치는 그 경로만 건너뛴 채 나머지를 그대로 돈다.

켜고 끄는 판단을 **조립 지점에 둔 이유**: 배치 실행기가 "저장소가 설정돼 있는가"를 묻기 시작하면
저장 기술을 모른다는 전제가 깨진다. 실행기는 "Port를 받았는가"만 알고, 설정을 읽는 일은 조립이
한다. 그래서 실행기 테스트에 접속 문자열이 필요 없다.

## Port를 주입받는 두 가지 형태

**1. API 서비스 — 타입 힌트만 Port다.** `src/api/services/*.py`의 생성자 파라미터/저장 속성
타입이 구체 클래스(`ActivityRepository` 등)가 아니라 그 클래스가 실제로 만족하는 `Protocol`
(`ActivityRepositoryPort` 등)이다:

```python
# src/api/services/activity_service.py
def __init__(self, repository: ActivityRepositoryPort): ...
```

`src/api/deps.py`는 `ActivityRepository(db)`를 그대로 만들어 넘긴다 — `ActivityRepository`가
Port가 요구하는 메서드 시그니처를 이미 다 갖추고 있으므로(아래 "Protocol을 고른 이유" 참고)
별도 어댑터 없이 타입 체크를 통과한다.

**2. 배치 실행기 — 동작 자체를 Port로 받는다.** `src/core/services/collection/crawl_runner.py`와
`refinement_runner.py`는 소스명이 실행 시점에 정해져 raw 저장소를 소스별로 그때그때 만들어야
한다(`raw_<source>` 컬렉션이 소스마다 다르다). "이미 만들어진 repository 하나"로는 표현되지
않으므로, 소스를 인자로 받는 동작을 Port가 노출하고 그 뒤에서 소스별 repository를 만드는 일은
`src/infra/`의 어댑터가 맡는다:

```python
# src/core/services/collection/crawl_runner.py — DB 핸들 대신 저장 Port를 받는다
def run_all(storage: CrawlStoragePort) -> dict: ...


# src/infra/crawl_storage.py — 소스별 repository를 만드는 유일한 곳
class MongoCrawlStorage:
    def store_raw_items(self, source: str, items: list[dict]) -> int:
        return RawRepository(self._db, source).upsert_many(items)
```

덕분에 `src/core/` 어디에도 `pymongo`나 `src.infra` import가 없다 —
`scripts/check_layer_imports.py`가 이를 매 CI에서 강제한다.

## 왜 하는가 — 실용적 이유

- **테스트 대역(fake/stub) 작성이 명시적 계약을 갖는다**: 지금도 이 저장소는 `mongomock`으로 실제
  MongoDB 없이 테스트하지만(`docs/testing.md`), 서비스 유닛 테스트가 진짜 필요한 건 "이
  repository가 어떤 메서드를 어떤 시그니처로 제공하는가"이지 "MongoDB로 구현됐다는 사실"이 아니다.
  Port가 그 경계를 코드로 명시한다.
- **DB 교체 내성의 다음 단계**: `docs/mongodb-schema.md` "드라이버 선택" 절이 이미 "pymongo →
  motor 전환 시 repository만 고치면 된다"고 명시했는데, 서비스가 구체 클래스를 직접 import하면
  그 전환에서도 서비스 파일의 import 문을 건드려야 한다(타입 힌트 갱신). Port를 참조하게 하면
  구체 구현이 몇 개든, 무엇으로 구현되든 서비스 코드는 전혀 바뀌지 않는다.
- **"이 서비스가 실제로 무엇을 쓰는가"가 한 파일에 드러난다**: `src/infra/repositories/activity_repository.py`의
  `ActivityRepository`에는 정제 배치(`src/core/services/refinement/refinement_runner.py`) 전용 메서드
  (`apply_refinement()` 등)도 섞여 있다 — `ActivityRepositoryPort`만 보면 `ActivityService`가
  실제로 호출하는 부분집합이 정확히 무엇인지 한눈에 파악된다(아래 "Port에 무엇을 넣었는가" 참고).

## Protocol을 고른 이유(ABC 대신)

Python은 추상화를 `abc.ABC`(명시적 상속)와 `typing.Protocol`(구조적 서브타이핑/덕 타이핑) 둘 다로
표현할 수 있다. 이 저장소는 `Protocol`을 쓴다:

1. **`docs/coding-standards.md`에 이 저장소가 명시적 상속 기반 추상클래스를 쓴다는 기존 규정이
   없다** — 반대로 `src/collectors/base.py`의 `BaseCollector(ABC)`는 "collector가 반드시 구현해야
   할 메서드"를 강제하는 다른 목적(신규 사이트 추가 시 실수 방지)으로 이미 ABC를 쓰고 있어, 이
   패턴과 혼동하지 않는다 — `BaseCollector`는 여러 하위 클래스가 공통 인터페이스를 **구현**하는
   경우이고, `ActivityRepositoryPort`는 이미 존재하는 **단일** 구현(`ActivityRepository`)에
   사후적으로 계약을 명시하는 경우라 성격이 다르다.
2. **구현체가 Port를 알 필요가 없다** — `Protocol`은 구조적 타이핑이라 `ActivityRepository`가
   `ActivityRepositoryPort`를 상속한다고 선언하지 않는다. 메서드 시그니처가 Port의 계약과
   일치하기만 하면 자동으로 호환되므로, `src/infra/repositories/*.py`는 Port 쪽 사정을 전혀
   모르는 채로 남는다(의존 방향이 한 방향으로만 흐른다).
3. 이 저장소는 이미 `abc.ABC`를 다른 목적으로 쓰고 있어(위 1번) `Protocol`이 그것과 구별되는
   새로운 도구로 자연스럽게 들어온다 — 같은 도구(ABC)를 두 가지 다른 의도로 쓰면 나중에
   "이 ABC는 강제 인터페이스인가, 사후 계약 문서화인가"를 매번 다시 판단해야 한다.

## Port에 무엇을 넣었는가 — "짐작으로 일반화하지 않는다"

각 `src/core/ports/*.py`는 **그 Port를 쓰는 호출자가 실제로 호출하는** 메서드만 선언한다. 같은
구체 클래스라도 호출자가 다르면 Port를 나눈다 — 예를 들어 `ActivityRepository`의 정제 결과 쓰기
메서드(`apply_refinement()`/`apply_category()`/`apply_eligibility_rule()`/
`apply_refinement_version()`/`apply_publish_status()`/`merge_documents()`)는 API 서비스가 쓰지
않으므로 `ActivityRepositoryPort`가 아니라 `ActivityRefinementRepositoryPort`에 있다.

| Port | 파일 | 호출자 |
|---|---|---|
| `ActivityRepositoryPort` | `src/core/ports/activity_repository.py` | `ActivityService` |
| `RawRepositoryPort` | `src/core/ports/raw_repository.py` | `RawService` |
| `CrawlJobRepositoryPort` | `src/core/ports/crawl_job_repository.py` | `CrawlJobService` |
| `SourceConfigRepositoryPort` | `src/core/ports/source_config_repository.py` | `SourceConfigService` |
| `DashboardRepositoryPort` | `src/core/ports/dashboard_repository.py` | `DashboardService` |
| `MetricsRepositoryPort` | `src/core/ports/metrics_repository.py` | `MetricsService` |
| `CrawlRunnerPort` | `src/core/ports/crawl_runner.py` | `CrawlJobService` |
| `CrawlStoragePort` | `src/core/ports/crawl_storage.py` | 수집 배치(`src/core/services/collection/crawl_runner.py`) |
| `ActivityRefinementRepositoryPort` | `src/core/ports/activity_refinement_repository.py` | 정제 배치(`src/core/services/refinement/refinement_runner.py`) |
| `RawDocumentReaderPort` | `src/core/ports/raw_document_reader.py` | 정제 배치(`src/core/services/refinement/refinement_runner.py`) |

어댑터가 필요한 Port와 아닌 Port가 갈리는 기준도 같다: 구체 repository가 Port의 시그니처를 이미
만족하면(`ActivityRepository` → `ActivityRepositoryPort`/`ActivityRefinementRepositoryPort`)
그대로 주입하고, 소스별 repository 생성처럼 구체 클래스가 혼자 해줄 수 없는 일이 있으면
`src/infra/`에 얇은 어댑터를 둔다(`MongoCrawlStorage`, `MongoRawDocumentReader`,
`MongoCrawlRunner`).

**`SourceConfigRepositoryPort`에 `is_enabled()`를 넣지 않은 이유**: `SourceConfigService`가 그
메서드를 호출하지 않기 때문이다. 이 기능이 필요한 곳은 수집 배치이고, 그쪽은
`CrawlStoragePort.is_source_enabled()`로 같은 기능을 받는다.

## 조립은 두 곳에서만 한다 — `deps.py`와 `scripts/`

구체 클래스를 실제로 생성하는 지점은 둘뿐이다:

| 실행 경로 | 조립 지점 | 무엇을 만드는가 |
|---|---|---|
| API 서버 | `src/api/deps.py` | repository 구현체, `MongoCrawlRunner`, 검색 조합, 로그인 구현 |
| 수집·정제 배치 | `scripts/run_collectors.py`, `scripts/run_refinement.py` | `MongoCrawlStorage`, `ActivityRepository`, `MongoRawDocumentReader` |
| 색인 배치 | `scripts/index_ai_search.py`, `scripts/run_search_sync.py` | 임베딩 구현, 색인 저장소 |
| 비교 배치 | `scripts/evaluate_variants.py` | 비교할 조합마다의 검색 구현 |

**넷이다.** 전에 이 표에 둘만 적혀 있었는데, 그 상태에서 공급자를 하나 더 붙이는 사람은 두
자리만 고치고 **나머지 둘을 빠뜨린다** — 그러면 그 경로의 정책만 조용히 사라진다. 쓸 변형을
읽는 코드는 `scripts/variant_cli.py` 한 곳이 소유하므로, 배치 셋은 그것을 거친다.

두 경로 모두 `src/infra/db.py`의 `get_db()`에서 같은 방식으로 DB 핸들을 얻는다 — 배치 스크립트가
`src/api`를 import하면 계층 방향이 뒤집히므로 DB 연결 자체가 `src/infra/`에 있다.

`scripts/reindex_search.py`는 인덱스만 (재)생성하므로 Port를 거치지 않고 `src/infra/db.py`의
`ensure_indexes()`를 직접 호출한다. `scripts/gen_openapi_spec.py`는 FastAPI 앱 자체를 직렬화하는
코드젠 도구라 `src/api/main.py`를 import한다 — 실행 계층이 아니라 API 계층을 대상으로 삼는
도구다.

## 정책이 끼는 의존은 계약을 두 겹으로 나눈다

Port 하나로 충분한 의존이 대부분이다. 저장소는 "넣고 꺼낸다"가 전부라 계약 한 겹이면 된다.

그러나 **정책이 끼는 의존**은 다르다. AI 호출에는 프롬프트, 프롬프트 인젝션 방어, "어떤 결과면
충분한가"라는 품질 기준이 함께 붙는다. Port 한 겹만 두면 그 정책이 공급자 구현 안으로 들어가고,
공급자를 더할 때마다 다시 구현해야 한다 — 그리고 **한 번 빠뜨리면 그 경로의 정책만 조용히
사라진다.** 빠뜨린 것을 알아채는 방법도 없다.

그래서 두 겹으로 나눈다:

| 겹 | 무엇을 나타내는가 | 누가 의존하는가 |
|---|---|---|
| 작업 Port | 도메인이 요구하는 **일** — "이 원문에서 이 스키마에 맞는 값을 뽑아라" | 도메인 모듈 |
| 능력 Port | 공급자가 할 수 있는 **일** — "이 지시와 입력으로 이 스키마를 지키는 결과를 내라" | 공급자 구현 |

정책은 작업 Port를 구현하는 **도메인 서비스**가 소유하고, 공급자는 받은 것을 실어 보내기만 한다.
정제 AI가 이 형태다(`src/core/services/refinement/structured_extractor.py`).

이 구분이 **여러 공급자를 엮는 자리**도 만든다. 싸고 빠른 공급자에게 먼저 묻고 결과가 모자랄
때만 비싼 쪽으로 올리는 구성을, 작업 Port를 똑같이 만족시키는 다른 구현으로 끼울 수 있다
(`src/core/services/refinement/staged_extractor.py`). 도메인 모듈은 그것이 몇 단계인지,
어느 공급자가 답했는지 모른다.

### 쓰지 않는 Port는 두지 않는다

Port는 **지금 누군가 의존하는 계약**일 때만 뜻이 있다. 나중에 쓸 것 같아서 미리 만든 Port는
구현도 호출부도 테스트도 없어서 틀렸는지 알 수 없고, 다음 사람은 그것이 실제 구조인 줄 알고
맞춰 짜다가 어긋난다. 실제로 그렇게 만든 모델 호출 Port를 지웠다 — 단계 구성은 결국 정제 쪽
능력 Port 위에 지어졌고, 미리 만든 쪽은 아무것도 가리키지 않았다.

새 공급자 종류(예: 확률만 돌려주는 분류기)가 실제로 필요해지면 그때 그 공급자의 실제 모양을 보고
계약을 정한다 — 짐작으로 일반화하지 않는다.

### 벤더에 묶인 것은 구현에만 둔다

엔드포인트 주소와 인증 방식은 구현의 세부다. 호출하는 자리마다 문자열로 박아 두면 공급자를
바꾸거나 프록시를 끼울 때 **고칠 자리를 찾아다녀야 하고**, 하나를 빠뜨리면 그 경로만 옛 주소로
나간다. 주소·인증·실패 변환은 한곳에 모으고(`src/infra/ai_endpoints.py`), 주소의 기본값은
`Settings`가 갖는다 — 구현에 기본값을 두면 설정을 갈아도 기본값을 쓰는 경로가 남는다.


## 나중에 붙을 것들이 **어디에 붙는가**

지금 만들지 않는다. 다만 "그때 어디를 건드리게 되는가"를 적어 둔다 — 적어 두지 않으면 그때
구조를 다시 읽어 알아내야 하고, 급할수록 **아무 데나 붙인다.**

| 붙일 것 | 어디에 | 왜 거기인가 |
|---|---|---|
| **다른 AI 공급자**(대화·추천·에이전트) | `src/core/ports/`에 그 단계의 계약, `src/infra/`에 구현, `pipelines/variants.toml`에 이름 | 검색이 이미 그 모양이다 — 단계마다 계약을 두고 선언이 조합을 고른다. 새 기능도 "어느 구현을 쓰는가"를 선언이 정하면 **코드를 고치지 않고 갈아끼운다** |
| **사용자 행위 분석** | `src/core/ports/`에 "일어난 일을 알린다"는 계약 하나, 호출은 그 일이 일어나는 서비스에서 | 분석 도구를 고르는 일이 코드 변경이 되지 않게 한다. 구현이 없으면 아무 일도 하지 않는 구현을 끼운다 — 그러면 호출하는 쪽에 분기가 생기지 않는다 |
| **새 배치 파이프라인** | `dags/`에 배선, 실제 일은 컨테이너 안에서 | `dags/`는 이 저장소의 코드를 불러올 수 없다(그 환경에 의존성이 없다). 판단을 거기 두면 **어느 검사도 닿지 않는 코드**가 된다 — 검사기가 그것을 막는다 |
| **새 저장 기술** | `src/core/ports/`의 계약은 그대로, `src/infra/`에 구현을 더하고 조립 지점 **넷**에서 고른다 | 위 표가 넷인 이유다 |

### 지금 구조가 그것을 막지 않는가

확인한 것만 적는다.

- **조합을 갈아끼우는 길이 이미 있다.** `pipelines/variants.toml`이 단계별 구현 이름을 갖고,
  요청 경로와 배치가 같은 선언을 읽는다. 새 종류의 AI 기능도 같은 자리에 단계를 더하면 된다.
- **오케스트레이터가 일을 시키는 길이 이미 있다.** 새 파이프라인은 DAG 하나와 그 일을 하는
  컨테이너 명령이면 된다 — 기계를 고르는 것은 설정이다.
- **아직 없는 것**: "일어난 일을 알린다"는 계약이 없다. 그래서 분석 도구를 붙이려면 그 계약을
  먼저 만들어야 한다. 만들지 않은 이유는 **무엇을 보낼지 정해지지 않았기 때문**이고, 짐작으로
  계약을 만들면 쓰지 않는 메서드가 남는다(이 문서의 "짐작으로 일반화하지 않는다").
## 컨테이너/DI 프레임워크를 새로 만들지 않는다

별도의 의존성 주입 컨테이너/레지스트리를 두지 않는다 — 위 두 조립 지점이 이미 그 역할(구체
클래스를 조립해 주입)을 하고 있기 때문이다. Port 패턴은 무엇을 어떤 타입으로 주고받는지만
정의할 뿐 런타임 DI 메커니즘을 따로 두지 않는다.
