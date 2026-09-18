# 아키텍처 — `core/ports/` 의존성 역전 패턴

> **이 문서의 역할/범위**: `src/api/services/*.py`(서비스 계층)가 `src/infra/repositories/*.py`
> (MongoDB 구체 구현)를 직접 참조하지 않고 `src/core/ports/*.py`(추상 인터페이스)에만 의존하는
> 이유와 규칙을 정의한다. 각 레이어에 "무엇을 두는가"는 [`layer-responsibilities.md`](./layer-responsibilities.md),
> 폴더 트리 전체는 [`directory-structure.md`](./directory-structure.md)를 본다 — 이 문서는 그
> 트리 중 `core/ports/`가 "왜 존재하는가" 하나만 다룬다.
>
> **최종 갱신**: 2026-09-18

## 왜 이제 와서 인터페이스로 분리하는가

팀의 sibling 프로젝트 GraphNode(Node/TS, 다른 스택)는 이미 이 패턴을 쓰고 있다:

```text
core/services/   도메인 로직/유스케이스, 인프라 import 없음, port 인터페이스만 앎
core/ports/      외부 의존성(Repository 등)의 추상 인터페이스
core/types/persistence/   DB 문서를 그대로 반영하는 도메인 엔터티 타입
infra/repositories/       port를 구현하는 구체 클래스(Prisma/Mongoose)
shared/          횡단 관심사: 에러, 로거, 코드젠 산출물
```

이 저장소(FastAPI/Python)도 이번 리팩터로 같은 레이어링을 채택했다 — 스택은 다르지만 "서비스가
구체 구현이 아니라 계약(interface)에 의존한다"는 원칙 자체는 언어에 무관하고, 팀이 여러 저장소를
넘나들 때 같은 멘탈 모델을 재사용할 수 있게 하는 것이 목적이다(팀 컨벤션 통일). 이 저장소 쪽 번역:

| GraphNode | 이 저장소 |
|---|---|
| `core/services/` | `src/core/services/`(수집 오케스트레이션 `crawl_runner.py`, 공통 스키마 정규화 `normalize.py`, 2단계 정제 파이프라인의 도메인 로직) — 단, `crawl_runner.py`/`refinement_runner.py`는 scripts 경유 단독 실행 경로라 `src/infra/repositories/`의 구체 클래스를 직접 import한다(아래 "scripts는 Port를 거치지 않는다" 참고) |
| `core/ports/` | `src/core/ports/`(repository 추상 인터페이스) |
| `core/types/persistence/` | `src/core/types/persistence/`(MongoDB 문서 구조 dataclass) |
| `infra/repositories/` | `src/infra/repositories/`(MongoDB 구체 구현) |
| `shared/` | `src/shared/`(현재는 `generated/`만 — 코드젠 산출물) |
| `container.ts`(DI 컨테이너) | `src/api/deps.py`(이미 존재 — 아래 "컨테이너를 새로 만들지 않는다" 참고) |

## 무엇이 실제로 바뀌었는가 — 타입 힌트 레벨, 런타임 동작 아님

**이번 작업은 mypy가 검사하는 타입 계약만 바꾼다 — 런타임에 일어나는 일은 이전과 완전히 같다.**
`src/api/services/*.py`의 생성자 파라미터/저장 속성 타입을 구체 클래스(`ActivityRepository` 등)
에서 그 클래스가 실제로 만족하는 `Protocol`(`ActivityRepositoryPort` 등)로 바꿨을 뿐이다:

```python
# src/api/services/activity_service.py — 이렇게 있던 것을
def __init__(self, repository: ActivityRepository): ...

# 이렇게 바꿨다
def __init__(self, repository: ActivityRepositoryPort): ...
```

`src/api/deps.py`는 그대로 `ActivityRepository(db)`를 만들어 넘긴다 — `ActivityRepository`가
`ActivityRepositoryPort`가 요구하는 메서드 시그니처를 이미 다 갖추고 있으므로(아래 "Protocol을
고른 이유" 참고) 타입 체크를 그대로 통과한다. 서비스 코드 본문(`self._repository.find_many(...)`
호출 등)도 한 글자도 바뀌지 않았다.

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
  `ActivityRepository`에는 정제 배치(`src/core/services/refinement_runner.py`) 전용 메서드
  (`apply_refinement()` 등)도 섞여 있다 — `ActivityRepositoryPort`만 보면 `ActivityService`가
  실제로 호출하는 부분집합이 정확히 무엇인지 한눈에 파악된다(아래 "Port에 무엇을 넣었는가" 참고).

## Protocol을 고른 이유(ABC 대신)

Python은 추상화를 `abc.ABC`(명시적 상속)와 `typing.Protocol`(구조적 서브타이핑/덕 타이핑) 둘 다로
표현할 수 있다. 이번에는 `Protocol`을 골랐다:

1. **`docs/coding-standards.md`에 이 저장소가 명시적 상속 기반 추상클래스를 쓴다는 기존 규정이
   없다** — 반대로 `src/collectors/base.py`의 `BaseCollector(ABC)`는 "collector가 반드시 구현해야
   할 메서드"를 강제하는 다른 목적(신규 사이트 추가 시 실수 방지)으로 이미 ABC를 쓰고 있어, 이
   패턴과 혼동하지 않는다 — `BaseCollector`는 여러 하위 클래스가 공통 인터페이스를 **구현**하는
   경우이고, `ActivityRepositoryPort`는 이미 존재하는 **단일** 구현(`ActivityRepository`)에
   사후적으로 계약을 명시하는 경우라 성격이 다르다.
2. **기존 클래스를 건드리지 않는다** — `Protocol`은 구조적 타이핑이라 `ActivityRepository`가
   `ActivityRepositoryPort`를 상속한다고 선언할 필요가 없다. `src/infra/repositories/*.py`는 이번
   작업에서 단 한 줄도 바뀌지 않았다(메서드 시그니처가 이미 Port의 계약과 일치하므로 자동으로
   호환된다) — "타입 힌트만 바꾸고 런타임 동작은 그대로"라는 이번 작업 범위와 정확히 맞는다.
3. 이 저장소는 이미 `abc.ABC`를 다른 목적으로 쓰고 있어(위 1번) `Protocol`이 그것과 구별되는
   새로운 도구로 자연스럽게 들어온다 — 같은 도구(ABC)를 두 가지 다른 의도로 쓰면 나중에
   "이 ABC는 강제 인터페이스인가, 사후 계약 문서화인가"를 매번 다시 판단해야 한다.

## Port에 무엇을 넣었는가 — "짐작으로 일반화하지 않는다"

각 `src/core/ports/*.py`는 대응하는 `src/api/services/*.py` 파일이 **실제로 호출하는** 메서드만
선언한다 — 구체 클래스에는 있지만 서비스가 안 쓰는 메서드(예: 정제 배치 전용
`ActivityRepository.apply_refinement()`/`apply_category()`/`apply_eligibility_rule()`/
`apply_refinement_version()`/`apply_publish_status()`/`merge_documents()`/`find_by_opportunity_id()`
등)는 Port에 없다 — 그 메서드들은 `src/core/services/refinement_runner.py`가 구체 클래스를 직접
쓰는 경로라 서비스 계층의 Port 계약과 무관하다.

| Port | 파일 | 대응 서비스 |
|---|---|---|
| `ActivityRepositoryPort` | `src/core/ports/activity_repository.py` | `ActivityService` |
| `RawRepositoryPort` | `src/core/ports/raw_repository.py` | `RawService` |
| `CrawlJobRepositoryPort` | `src/core/ports/crawl_job_repository.py` | `CrawlJobService` |
| `SourceConfigRepositoryPort` | `src/core/ports/source_config_repository.py` | `SourceConfigService` |
| `DashboardRepositoryPort` | `src/core/ports/dashboard_repository.py` | `DashboardService` |
| `MetricsRepositoryPort` | `src/core/ports/metrics_repository.py` | `MetricsService` |

**`SourceConfigRepositoryPort`에 `is_enabled()`를 넣지 않은 이유**: `SourceConfigService`가 아니라
`src/core/services/crawl_runner.py`(scripts 경유로 API 서버 없이도 단독 실행되는 오케스트레이션 로직)가
`SourceConfigRepository`를 직접 생성해 이 메서드를 호출한다 — 서비스 계층을 거치지 않는 경로라
서비스용 Port 계약에 넣지 않았다.

## scripts는 Port를 거치지 않는다 — 구체 클래스를 그대로 쓴다

`scripts/run_collectors.py`, `scripts/run_refinement.py`, `scripts/reindex_search.py`,
`scripts/gen_openapi_spec.py`는 모두 FastAPI `Depends()` 체인 밖에서 API 서버 없이 단독 실행되는
CLI 엔트리포인트다 — `src/infra/repositories/*`(또는 `src/core/services/crawl_runner.py`/
`src/core/services/refinement_runner.py`)의 구체 클래스/함수를 직접 import해서 쓰고, 이 흐름은
이번 작업으로 전혀 바뀌지 않았다.

**Port를 scripts에도 강제하지 않은 이유**: Port(`core/ports/`)가 존재하는 목적은 "서비스 계층이
구체 구현으로부터 격리되는 것"이다 — scripts는 애초에 서비스 계층(`src/api/services/`)을 거치지
않고 repository/정제 로직을 직접 호출하는 별도 경로이므로, 격리할 서비스 코드 자체가 없다. scripts에
Port를 강제로 끼워 넣는 건 "스크립트도 DI를 거쳐야 한다"는, 이번에 승인되지 않은 범위(컨테이너/DI
프레임워크 도입)로 이어지므로 하지 않았다.

## 컨테이너/DI 프레임워크를 새로 만들지 않는다

GraphNode의 `container.ts`처럼 별도의 의존성 주입 컨테이너/레지스트리를 새로 만들지 않았다 —
`src/api/deps.py`가 이미 그 역할(구체 클래스를 조립해 서비스에 주입)을 하고 있고, 이번 작업의
승인 범위는 "서비스가 타입 체크 레벨에서 구체 클래스 대신 추상 인터페이스를 참조하게 한다"는
타입 힌트 수준의 변경이지 런타임 DI 메커니즘 자체를 바꾸는 것이 아니다. `deps.py`는 여전히 구체
`src/infra/repositories/*` 클래스를 import/생성하는 유일한 지점으로 남는다.
