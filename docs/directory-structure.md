# 디렉토리 구조 표준

> **이 문서의 역할/범위**: `Project/crawling` 저장소의 최종 목표 디렉토리 트리와 폴더별 역할을
> 정의한다. 레이어 "안에서" 무엇을 어떻게 짜는지는 [`layer-responsibilities.md`](./layer-responsibilities.md)를
> 본다. 이 구조로 옮긴 실제 이력(무엇을 어디서 옮겼는지)은 [`migration.md`](./migration.md)에 있다.
>
> **작성일**: 2026-08-24 · **최종 갱신**: 2026-08-26 · **버전**: 1.5.0

## 전체 트리

```text
Project/crawling/
├── docs/                          # 이 표준 문서 세트 (docs/README.md가 목차)
├── src/
│   ├── collectors/                # 데이터 수집 계층 — 사이트별 크롤러/OpenAPI 클라이언트
│   │   ├── base.py                #   BaseCollector(ABC) — 모든 collector가 상속
│   │   ├── period.py              #   기간 판정 공통 유틸(judge_period 등)
│   │   ├── government_policy/
│   │   │   ├── bokjiro/
│   │   │   │   ├── bokjiro.py     #   BokjiroCollector(BaseCollector)
│   │   │   │   └── res/           #   날짜별 원본 결과 JSON (백업 겸 로컬 확인용)
│   │   │   └── youthcenter/
│   │   │       ├── youthcenter.py
│   │   │       └── res/
│   │   ├── contest/
│   │   │   ├── linkareer/{linkareer.py, res/}
│   │   │   ├── allcon/{allcon.py, res/}
│   │   │   ├── campuspick/{campuspick.py, res/}
│   │   │   └── data_go_kr/{data_go_kr.py, res/}
│   │   ├── activity/               #   대외활동(공모전 제외) — collector-integration.md §4
│   │   │   ├── linkareer/{linkareer_activity.py, res/}   # 대외활동+교육+동아리 3목록 통합
│   │   │   ├── campuspick/{campuspick_activity.py, res/}
│   │   │   └── allforyoung/{allforyoung.py, res/}
│   │   └── job/                   #   SaraminCollector/JobkoreaCollector(BaseCollector, common_activities에도 통합)
│   │       ├── saramin.py
│   │       └── jobkorea.py
│   ├── api/                       # FastAPI 서버 계층
│   │   ├── main.py                #   앱 엔트리포인트(uvicorn이 가리키는 대상)
│   │   ├── deps.py                #   의존성 주입 조립(Depends 체인)
│   │   ├── errors.py              #   전역 예외 핸들러
│   │   ├── core/
│   │   │   ├── config.py          #   Settings(pydantic-settings) — 환경변수 단일 진입점
│   │   │   └── db.py              #   MongoClient 싱글턴 + 인덱스 생성
│   │   ├── routers/                #   HTTP 계약(경로/상태코드)만
│   │   │   ├── activities.py
│   │   │   └── raw.py              #   /raw/{source} — raw_<source> 조회 전용(읽기 전용)
│   │   ├── services/                #   비즈니스 로직
│   │   │   ├── activity_service.py
│   │   │   └── raw_service.py
│   │   ├── repositories/           #   API 전용 리포지토리(현재 비어 있음 — 아래 참고)
│   │   └── schemas/                #   pydantic 요청/응답 모델
│   │       ├── activity.py
│   │       └── raw.py
│   └── common/                     # collector·api·scripts 셋 다 같이 쓰는 순수 유틸
│       ├── normalize.py            #   collector 결과 → common_activities 정규화 매핑
│       ├── dto/
│       │   ├── common_activity.py  #   CommonActivity — common_activities 컬렉션 필드 정의(유일 진실)
│       │   └── raw/                #   소스별 typed dataclass(raw 컬렉션 필드 정의) — 소스당 1파일
│       └── repositories/
│           ├── activity_repository.py  # ActivityRepository — common_activities 컬렉션 접근
│           └── raw_repository.py       # RawRepository — raw_<source> 컬렉션 접근
├── scripts/
│   └── run_collectors.py           # 전체 collector 실행 + Mongo 적재 (cron/스케줄러 진입점)
├── cron/                           # 임시 cron 설정 예시(스케줄러 최종 결정 전까지)
│   ├── README.md
│   └── crontab.example
├── tests/
│   ├── conftest.py                 # 공용 fixture(mongomock, TestClient)
│   ├── unit/                       # 외부 의존성 없는 순수 로직 테스트
│   └── api/                        # FastAPI 라우터 테스트(TestClient + mongomock)
├── main.py                         # job/(사람인·잡코리아) 전용 실행 파일(범위 축소됨, migration.md 참고)
├── requirements.txt
├── Dockerfile
├── docker-compose.yml              # 로컬 데모: API + MongoDB 동시 기동
├── .env / .env.example
└── .gitignore / .dockerignore
```

## 폴더별 역할 한 줄 요약

| 폴더 | 역할 | 이 폴더에 넣지 않는 것 |
|---|---|---|
| `src/collectors/` | 외부 사이트/API에서 원본 데이터를 가져온다 | MongoDB 쿼리, FastAPI 관련 코드 |
| `src/api/` | HTTP로 데이터를 조회/등록/수정/삭제한다 | 크롤링/HTTP 스크래핑 로직 |
| `src/common/` | collector와 api 양쪽이 같이 참조하는 순수 함수 | 어느 한쪽에만 쓰는 로직(그건 해당 계층 안에 둔다) |
| `scripts/` | 사람이나 스케줄러가 직접 실행하는 엔트리포인트 스크립트 | 재사용 가능한 로직 자체(로직은 src/에 두고 여기선 호출만) |
| `docs/` | 팀 표준 문서 | 실제 코드(문서 안 코드 블록은 예시일 뿐, 실행되는 소스 아님) |

## 네이밍 규칙 (기존 `docs/coding-standards.md` §1 승계 + 확장)

| 대상 | 규칙 | 예시 |
|---|---|---|
| 패키지/모듈 폴더 | snake_case | `government_policy/`, `data_go_kr/` |
| 사이트별 하위 폴더(collector) | 사이트 영문명(소문자) | `bokjiro/`, `linkareer/` |
| 파이썬 파일 | snake_case | `activity_repository.py` |
| FastAPI 라우터 파일 | 리소스명 복수형 snake_case | `routers/activities.py` |
| 클래스(collector) | PascalCase, `<Site>Collector` | `BokjiroCollector` |
| 클래스(서비스/레포지토리) | PascalCase, `<Domain>Service`/`<Domain>Repository` | `ActivityService`, `ActivityRepository` |
| pydantic 스키마 클래스 | PascalCase, `<Domain><Base/Create/Read>` | `ActivityRead` |
| MongoDB 컬렉션명 | snake_case, raw는 `raw_<source>`, 통합은 `common_<domain>` | `raw_bokjiro`, `common_activities` |

## `sys.path` 규칙

collector 모듈은 각자 단독 스크립트로도 실행 가능해야 한다(`python src/collectors/.../x.py`). 이를 위해
각 사이트 모듈 최상단에서 저장소 루트를 `sys.path`에 추가한 뒤 `from src.collectors.base import
BaseCollector`처럼 **항상 `src.` 접두사가 붙은 절대 임포트**를 쓴다(상대 임포트 금지 — 단독 실행이
깨진다). API 서버는 항상 저장소 루트에서 `uvicorn src.api.main:app`으로 띄우므로 별도 `sys.path` 조작이
필요 없다.
