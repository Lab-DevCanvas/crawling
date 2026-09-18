# `docs/collector-integration.md` 변경 이력

> 대응 문서: [`../docs/collector-integration.md`](../docs/collector-integration.md). 이 파일은
> 로그다 — 현재 규칙/구조는 대응 문서를 본다.

## 2026-09-18 — v2.1 수집 적재 흐름을 Port 경유 서술로 갱신

§3 적재 흐름도에서 `store_collector_result(db, ...)`를 `store_collector_result(storage, ...)`로
바꾸고, 소스별 `RawRepository` 생성이 `src/infra/crawl_storage.py`에서 일어남을 명시했다. cron과
`/crawl-jobs` 두 진입점 모두 `MongoCrawlStorage`를 거친다. §7의 "`CrawlJobService`가 `Database`를
직접 들고 있다"는 서술도 `CrawlRunnerPort` 주입으로 교체했다(테스트 monkeypatch 대상 모듈 경로도
`src.infra.crawl_runner`로 정정).

## 2026-08-24 — flat 구조에서 `src/` 구조로 이동

`BaseCollector(ABC)`가 `common/base_collector.py` → `src/collectors/base.py`로 이름만 옮겨졌다
(동작 변경 없음). 기존 6개 collector(`bokjiro`, `youthcenter`, `linkareer`, `allcon`,
`campuspick`, `data_go_kr`)는 `import` 경로만 `from src.collectors.base import BaseCollector`로
바뀌었다. 상세 마이그레이션 전체 이력은 [`migration.md`](./migration.md) 참고.

같은 날, 공모전 제외 대외활동 수집 모듈 3종(`linkareer_activity`, `campuspick_activity`,
`allforyoung`)을 신규 추가하면서, 사전 조사에 있었던 씽유(공모전 사이트라 "공모전 제외" 원칙과
충돌해 제외)와 드림스폰·더드림(장학금 — 별도 도메인이라 이번 범위에서 제외)을 사용자가 명시적으로
범위에서 뺐다 — 필요해지면 별도 라운드로 착수하기로 함(대응 문서 "확장 후보" 절 참고).

## 2026-09-04 — "이중 서버 저장" 점검 후 로컬 JSON 저장을 옵트인으로 변경

`BaseCollector.run()`이 fetch한 결과를 로컬 `res/results_YYYY-MM-DD.json`(디버깅용, MongoDB
연동 이전부터 있던 관례)에 무조건 저장한 뒤, `src/common/crawl_runner.py`의
`store_collector_result()`가 같은 items를 MongoDB(`raw_<source>` + `common_activities`)에도
저장하고 있어 같은 데이터가 (a) 배포 서버(GCP e2-micro VM) 컨테이너의 쓰기 가능 레이어와
(b) MongoDB Atlas 두 곳에 매일 2회(11개 소스 × 2회) 중복 적재되는 구조였다는 것을 사용자 요청으로
점검해 확인했다. 로컬 JSON은 어디서도 다시 읽지 않는(write-only) 순수 디버깅 산출물이었고,
e2-micro는 디스크 여유가 크지 않은 무료 티어라 무기한 누적은 실제 위험이었다.

**수정**: `run()`의 로컬 JSON 저장을 환경변수 `COLLECTOR_SAVE_LOCAL_JSON`(기본 꺼짐)으로 감쌌다
(현재 동작은 대응 문서 참고). `.env.example`/`docs/coding-standards.md`도 함께 갱신했고, 이 동작에
의존하던 테스트 3개(`test_base_collector.py`, `test_activity_collectors.py`,
`test_job_collectors.py`)를 새 기본값에 맞게 수정했다(저장 안 됨을 검증하는 케이스 +
`COLLECTOR_SAVE_LOCAL_JSON=1` 옵트인 케이스로 분리). `pytest -q` 129개 전부 통과, `mypy src/`
클린으로 재검증 완료.


## 2026-09-18 — 경로 표기 갱신 (src/common/{dto,repositories,refinement,generated} 재배치)

`src/common/dto/`·`repositories/`·`refinement/`·`generated/`를 팀 공통 레이어
컨벤션에 맞춰 `src/core/{types/persistence,services,ports}/`·`src/infra/repositories/`·
`src/shared/generated/`로 재배치하는 대규모 아키텍처 리팩터(상세 이력은 `logs/migration.md` 같은
날짜 절, 설계 근거는 신규 `docs/architecture.md` 참고)의 일환으로 이 문서의 경로 참조를 전부
갱신했다 — 여기서 서술하는 동작 자체는 바뀌지 않았다(순수 경로 이동).

## 2026-09-18 — 경로 표기 갱신 (잔여 `src/common/` 해체)

`src/common/crawl_runner.py` → `src/core/services/crawl_runner.py`, `src/common/normalize.py` →
`src/core/services/normalize.py`, `src/common/source_registry.py` → `src/collectors/registry.py`
이동(상세 이력은 `logs/migration.md` 같은 날짜 절)에 맞춰 이 문서의 경로 참조를 갱신했다 — 서술하는
동작 자체는 바뀌지 않았다.

## 2026-09-18 — collector 단독 실행 예시에서 `load_dotenv()` 제거

`Settings`가 `.env`를 직접 읽게 되면서 collector의 `__main__` 블록에서 `load_dotenv()` 호출이
없어졌다. §1 예시 코드와 §3 체크리스트 8번(환경변수 추가 절차)을 실제 코드에 맞게 고쳤다.
배경은 [`secrets-and-config.md`](./secrets-and-config.md) 같은 날짜 항목 참고.

## 2026-09-18 — v2.0 collector 공통 인프라·패키지 분해·소스별 수집 흐름 반영

collector 계층의 중복 상수를 통합하고 대형 collector를 분해한 작업에 맞춰 문서를 재편했다(버전
1.x → 2.0 — 절 구성과 목적이 바뀌었다).

**무엇이 바뀌었나(코드)**
- `src/collectors/http.py`(브라우저 헤더 + 요청 정책)와 `src/collectors/constants.py`(KST, OpenAPI
  페이지 크기·상한)를 신설했다. 9개 파일에 복사돼 있던 `HEADERS`, 각 `httpx` 호출에 박혀 있던
  타임아웃 리터럴(15/20/30), 세 곳에 흩어져 있던 재시도 상수, 소스별 요청 간격(0.2/0.5),
  `base.py`와 `period.py` 양쪽에 있던 `KST` 정의가 모두 한 곳으로 모였다.
- 운영 중 조정할 값(재시도·타임아웃·간격)은 `Settings` 필드 7종으로 옮겼고, 소스마다 값이 다른
  부분은 `collector_source_overrides`에 그대로 보존했다(동작 변경 없음).
- `src/collectors/job/{jobkorea,saramin}.py`를 각각 패키지로 나눴다(client/parser/classification/
  collector). 잡코리아 직무 코드 테이블 캐시는 모듈 전역 변수에서 `ClassificationTable` 인스턴스로
  옮겼다.
- `build_collectors()`를 `src/core/services/crawl_runner.py`에서 `src/collectors/factory.py`로 옮기고,
  호출 시마다 `SOURCE_REGISTRY`와 키 집합이 일치하는지 검사하게 했다 — 소스 목록이 두 벌로
  갈라지던 문제를 구조적으로 막는다.
- 단독 실행 진입점을 `python -m src.collectors.<category>.<site>`로 통일했다(패키지마다 `__main__.py`,
  실행 본문은 `src/collectors/cli.py` 공통). 모듈 상단의 `sys.path` 조작은 전부 제거했다.

**무엇이 바뀌었나(문서)**
- §2 "collector 계층 공통 인프라"를 신설했다 — 어떤 값이 어디에 사는지(고정값 vs 조정값), 실행 정책
  설정값 표, 수집기가 지켜야 할 규칙.
- §4 "소스별 수집 흐름"을 신설했다 — 소스 11종의 수집 방식(HTML 크롤/OpenAPI/공개 JSON API),
  페이징 여부, 상세 조회 여부, 고유 ID 필드, 정규화 category를 한 표로 모으고, 기간 판정 시점이
  소스마다 다른 이유(복지로·채용 2종)를 함께 적었다. 이전에는 각 collector 파일 docstring에만 있어
  문서만으로는 파악할 수 없던 내용이다.
- §5 체크리스트에 `__main__.py` 추가와 `factory.py` 등록 단계를 넣고, 등록을 빠뜨렸을 때 무엇이
  실패로 알려주는지 명시했다.
- §6 "큰 collector를 패키지로 나누는 기준"을 신설했다(분해 기준, 전역 캐시 금지, 순수 파싱 모듈이
  네트워크 상수를 복사하지 않는 이유).
