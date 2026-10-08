# `docs/architecture.md` 변경 이력

> 대응 문서: [`../docs/architecture.md`](../docs/architecture.md). 이 파일은 로그다 — 현재
> `core/ports/` 설계 자체는 대응 문서를 본다.

## 2026-10-09 — v1.4 정책이 끼는 의존의 계약 모양을 규정했다

Port 한 겹으로 충분한 의존과 그렇지 않은 의존을 구분하지 않고 있었다. 저장소는 "넣고 꺼낸다"가
전부라 한 겹이면 되지만, AI 호출에는 프롬프트·인젝션 방어·품질 기준이 함께 붙는다. 한 겹만 두면
그 정책이 공급자 구현으로 들어가고, 공급자를 더할 때마다 다시 구현해야 하며 한 번 빠뜨리면 그
경로의 정책만 조용히 사라진다 — 알아챌 방법도 없다.

작업 Port(도메인이 요구하는 일)와 능력 Port(공급자가 할 수 있는 일)로 나누는 규칙을 적었다.
이 구분이 여러 공급자를 엮는 자리도 만든다.

벤더에 묶인 것(주소·인증)을 구현에만 두는 규칙도 함께 적었다. 호출 자리마다 박혀 있어서 공급자를
바꾸려면 고칠 자리를 찾아다녀야 했다.

## 2026-10-02 — v1.3 저장소가 둘일 때의 조립을 적었다

관계형 저장소가 더해져 정제 배치가 Port 둘을 받게 됐는데, 그 사실과 **둘째는 없어도 된다는 것**이
문서에 없었다. 특히 "켜고 끄는 판단을 왜 조립 지점에 두었는가"가 코드만 봐서는 드러나지 않는다 —
실행기가 설정을 묻기 시작하면 저장 기술을 모른다는 전제가 깨지고, 실행기 테스트에 접속 문자열이
필요해진다.

## 2026-09-20 — v1.2 Port 표의 배치 경로 인용을 실제 경로로

Port 표의 두 행이 정제 배치를 `core/services/refinement_runner.py`로 적고 있었으나 실제 파일은
`src/core/services/refinement/refinement_runner.py`다(같은 문서 다른 줄은 올바르게 적고 있었다).
수집 배치 행도 저장소 루트 기준 표기로 맞췄다. 최상위 폴더를 뗀 경로 표기는 그때까지
`scripts/check_repo_paths.py`의 검사 밖이라 낡아도 드러나지 않았다 — 그 틈도 같은 작업에서
메웠다(`logs/ci-cd.md`).

## 2026-09-19 — v1.1 도메인 서비스 경로 갱신 · 작업 회차 표현 제거

- 레이어 표의 `src/core/services/` 칸을 `collection/`·`refinement/` 하위 패키지 구조로 갱신했다
  (`normalize.py`는 `collection/schema_mapping.py`다).
- "이번에는 `Protocol`을 골랐다"를 "이 저장소는 `Protocol`을 쓴다"로 바꿨다.

## 2026-09-18 — v1.0 배치 실행기까지 Port 경유로 통일, 조립 지점 명시

`src/core/services/`의 계층 위반 7건(`pymongo.database`, `src.infra.repositories.*` import)을
없애면서 문서의 예외 서술을 전부 걷어냈다. 이제 `core/`에는 저장 기술 import가 하나도 없다.

- "도메인 서비스 행이 `src/infra/repositories/`를 직접 import한다"는 예외 서술 삭제 — 수집
  배치는 `CrawlStoragePort`, 정제 배치는 `ActivityRefinementRepositoryPort` +
  `RawDocumentReaderPort`를 주입받는다.
- "무엇이 실제로 바뀌었는가 — 타입 힌트 레벨" 절을 "Port를 주입받는 두 가지 형태"로 교체 —
  repository 인스턴스를 그대로 주입하는 API 서비스와, 소스가 실행 시점에 정해져 동작 단위 Port를
  받는 배치 실행기를 구분해 서술한다.
- "scripts는 Port를 거치지 않는다" 절을 "조립은 두 곳에서만 한다 — `deps.py`와 `scripts/`"로 교체.
  DB 연결이 `src/api/core/db.py`에서 `src/infra/db.py`로 옮겨져 두 경로가 같은 곳에서 핸들을 얻는다.
- Port 표에 `CrawlRunnerPort`·`CrawlStoragePort`·`ActivityRefinementRepositoryPort`·
  `RawDocumentReaderPort` 4행 추가, 열 제목을 "대응 서비스"에서 "호출자"로 변경.

## 2026-09-18 — 문서 신규 생성 (`core/ports/` 의존성 역전 패턴 도입)

`src/common/dto/`·`repositories/`·`refinement/`·`generated/`를 `src/core/{types/persistence,
services,ports}/`·`src/infra/repositories/`·`src/shared/generated/`로 재배치하는 대규모
아키텍처 리팩터(상세는 `logs/migration.md` 같은 날짜 절)의 일환으로, 서비스 계층이 repository
구체 구현 대신 `core/ports/`의 추상 인터페이스에 의존하는 레이어링을 도입했다.

- `src/core/ports/`(신규) — `ActivityRepositoryPort`/`RawRepositoryPort`/
  `CrawlJobRepositoryPort`/`SourceConfigRepositoryPort`/`DashboardRepositoryPort`/
  `MetricsRepositoryPort` 6개를 `typing.Protocol`로 정의. 각 Port는 대응 서비스
  (`src/api/services/*.py`)가 실제로 호출하는 메서드만 담는다 — 짐작으로 일반화하지 않음.
- `src/api/services/*.py` 6개 파일의 생성자 파라미터/저장 속성 타입을 구체 클래스에서 Port로
  변경(런타임 동작 변경 없음 — `src/api/deps.py`는 여전히 구체 클래스를 그대로 생성해 넘기고,
  `Protocol`의 구조적 타이핑으로 타입 체크를 통과한다).
- ABC 대신 `Protocol`을 고른 이유, `SourceConfigRepositoryPort`에 `is_enabled()`를 넣지 않은
  이유, scripts가 Port를 거치지 않는 이유, 컨테이너/DI 프레임워크를 새로 만들지 않은 이유를
  문서에 명시 — 전부 판단 근거를 남겨야 다음 세션이 "왜 이렇게 했는지" 재추론하지 않아도 된다.

`pytest -q` 397개 전부 통과(테스트 추가 없음 — 순수 타입 힌트 변경이라 기존 테스트가 이미 이
계약을 충분히 검증), `mypy src/` 107개 소스 파일 전부 통과(에러 0건).

## 2026-09-18 — `core/services/` 범위 확장 반영 (잔여 `src/common/` 해체)

`crawl_runner.py`(수집 오케스트레이션)와 `normalize.py`(공통 스키마 정규화)가 `src/core/services/`로
옮겨지면서(상세는 `logs/migration.md` 같은 날짜 절) 레이어 표의 `core/services/` 행에 두 모듈을
추가했다. 또 원칙상 core/services는 인프라를 import하지 않지만, 이 저장소의
`crawl_runner.py`/`refinement_runner.py`는 scripts 경유 단독 실행 경로라 `src/infra/repositories/`의
구체 클래스를 직접 import한다는 예외를 같은 행에 명시했다(기존 "scripts는 Port를 거치지 않는다" 절과
같은 판단 기준).

## 2026-09-18 — 레이어 표를 저장소 내부 기준으로 재작성, `shared/` 행에 설정 계층 추가

설정 계층이 `src/shared/config/`로 들어오면서 `shared/` 행 설명("현재는 코드젠 산출물만")이 사실과
달라졌다. 같이 손보면서 레이어 표를 저장소 밖 프로젝트와의 대조표 형태에서 이 저장소의 레이어
목록으로 바꿨다 — 이 저장소만 clone한 사람이 읽을 수 없는 외부 저장소를 근거로 삼지 않기 위함
(`docs/coding-standards.md` 헤더의 같은 원칙). 설정 계층 이동 배경은
[`secrets-and-config.md`](./secrets-and-config.md) 같은 날짜 항목 참고.
