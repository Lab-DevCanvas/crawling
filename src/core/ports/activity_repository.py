"""
ActivityRepositoryPort — `ActivityService`가 실제로 호출하는 `ActivityRepository` 메서드의
추상 인터페이스(의존성 역전, Dependency Inversion).

역할/범위: `src/api/services/activity_service.py`가 구체 클래스
`src/infra/repositories/activity_repository.py`의 `ActivityRepository`를 직접 import하는 대신 이
Protocol을 타입 힌트로 참조하게 해서, 서비스가 "MongoDB로 구현됐다"는 사실을 몰라도 되게 한다
(의존성 역전 패턴 — `docs/architecture.md` 참고).

**여기 선언된 메서드는 `ActivityService`가 실제로 호출하는 것만 담는다** — 짐작으로 일반화한
메서드를 추가하지 않는다(`ActivityRepository`에는 이 목록에 없는 메서드도 더 있지만, 그건 정제
배치에서만 쓰이므로 이 Port가 아니라 `ActivityRefinementRepositoryPort`
(`src/core/ports/activity_refinement_repository.py`)의 계약이다).

`typing.Protocol`을 쓴 이유(ABC 대신): 이 저장소는 기존에 어디서도 명시적 상속 기반 추상클래스를
쓰지 않았고(`docs/coding-standards.md`에 관련 규정 없음), 구조적 서브타이핑(duck typing)이 이미
이 코드베이스의 스타일과 더 맞는다 — `ActivityRepository`가 이 Protocol을 상속한다고 선언하지
않아도 메서드 시그니처만 맞으면 자동으로 호환되므로, `src/infra/repositories/` 쪽에 아무 것도
바꾸지 않고 타입 힌트만 추가하는 이번 작업 범위(런타임 동작 변경 없음)에 정확히 들어맞는다.
"""

from datetime import date
from typing import Protocol


class ActivityRepositoryPort(Protocol):
    def card_page(
        self,
        *,
        day: date,
        main: str | None,
        subs: list[str],
        include_expired: bool,
        today_only: bool,
        keyword: str | None = None,
        skip: int,
        limit: int,
    ) -> dict: ...

    def category_counts(self) -> dict[str, int]: ...

    def find_many(
        self,
        *,
        source: str | None = None,
        category: str | None = None,
        main_category: str | None = None,
        sub_categories: list[str] | None = None,
        period_status: str | None = None,
        region: str | None = None,
        keyword: str | None = None,
        #: 낱말을 **어떻게 맞추는가**. 기본은 색인을 타는 전문 검색이고, `"substring"`은 부분
        #: 일치다. 한국어는 조사가 붙어 전문 검색의 토큰과 어긋나는 일이 있어(원문의 "장학금을"과
        #: 질의 "장학금") 부분 일치가 더 잡는다 — 다만 관련도 순위가 없고 색인을 타지 못한다.
        #: 어느 쪽을 쓸지는 검색 조합의 선언이 정하고, 공개 조회 경로는 기본값을 쓴다.
        keyword_match: str = "text",
        publish_status: str | None = None,
        include_merged: bool = False,
        include_unpublished: bool = False,
        skip: int = 0,
        limit: int = 50,
    ) -> tuple[list[dict], int]: ...

    def find_many_cursor(
        self,
        *,
        source: str | None = None,
        category: str | None = None,
        main_category: str | None = None,
        sub_categories: list[str] | None = None,
        period_status: str | None = None,
        region: str | None = None,
        keyword: str | None = None,
        eligibility_field: str | None = None,
        deadline_before: str | None = None,
        deadline_after: str | None = None,
        publish_status: str | None = None,
        include_merged: bool = False,
        include_unpublished: bool = False,
        cursor: str | None = None,
        limit: int = 20,
    ) -> tuple[list[dict], str | None]: ...

    def find_by_ids(self, ids: list[str]) -> list[dict]:
        """존재하는 공고를 입력 순서대로 중복 없이 읽는다."""
        ...

    def find_by_id(self, activity_id: str) -> dict | None: ...

    def upsert_one(self, activity: dict, *, manual: bool = False) -> str: ...

    def delete_by_id(self, activity_id: str) -> bool: ...

    def unmerge_document(self, duplicate_opportunity_id: str) -> bool: ...

    def set_publish_status(self, activity_id: str, *, publish_status: str) -> bool: ...
