"""
CrawlStoragePort — 수집 배치(`src/core/services/collection/crawl_runner.py`)가 실제로 필요로 하는 저장
기능의 추상 인터페이스. `src/core/ports/activity_repository.py`와 동일한 목적/설계 근거
(`docs/architecture.md` 참고).

**repository 하나를 주입받는 형태가 아닌 이유**: 수집 배치는 소스명이 실행 시점에 정해지므로
raw 저장소를 소스별로 그때그때 만들어야 한다(`raw_<source>` 컬렉션이 소스마다 다르다). 그래서
"이미 만들어진 repository 하나"로는 표현할 수 없고, 소스를 인자로 받는 동작을 Port가 직접
노출한다 — 소스별 repository를 만드는 일은 구현체(`src/infra/crawl_storage.py`)만 알면 된다.
세 동작(소스 활성 여부 확인 / raw 적재 / 공통 스키마 적재)은 수집 배치에서 항상 함께 쓰이므로
Port를 셋으로 쪼개지 않고 하나로 둔다.
"""

from datetime import datetime
from typing import Protocol

from src.core.types.persistence.repost_subject import RepostSubject


class CrawlStoragePort(Protocol):
    def is_source_enabled(self, source: str) -> bool:
        """운영자가 이 소스를 명시적으로 비활성화했는지 여부(설정 레코드 자체가 없으면 활성으로 본다)."""
        ...

    def previous_items(self, source: str, ids: list[str]) -> dict[str, dict]:
        """같은 공고의 포스터 본문을 대조할 직전 원본을 일괄 조회한다."""
        ...

    def store_raw_items(self, source: str, items: list[dict]) -> int:
        """collector가 반환한 원본 항목을 해당 소스의 raw 저장소에 upsert하고 처리 건수를 반환한다."""
        ...

    def store_activities(self, activities: list[dict]) -> int:
        """공통 스키마로 정규화된 문서를 공통 저장소에 upsert하고 처리 건수를 반환한다."""
        ...

    def repost_subjects(self, source: str) -> list[RepostSubject]:
        """이 소스의 공고 전부에서 재게시 판정에 필요한 값만 읽는다. 식별자가 없는 문서는 뺀다."""
        ...

    def merge_repost(self, primary: str, duplicate: str, *, confidence: float) -> bool:
        """`duplicate`를 `primary`에 흡수시킨다. 문서는 지우지 않고 되돌릴 수 있다."""
        ...

    def store_failures(self, source: str, failures: list[dict]) -> int:
        """저장되지 못한 항목의 기록(`native_id`, `kind`, `reason`)을 남기고 건수를 반환한다."""
        ...

    def last_collected_at(self, source: str) -> dict[str, datetime]:
        """이 소스의 원본 ID → 마지막으로 완전히 수집한 시각."""
        ...

    def is_quota_exhausted_today(self, source: str) -> bool:
        """이 소스가 오늘(KST) 호출 한도를 이미 다 썼는가."""
        ...

    def mark_quota_exhausted(self, source: str) -> None:
        """이 소스가 오늘 호출 한도를 다 썼다고 표시한다."""
        ...

    def storage_retries(self) -> int:
        """이 저장소가 연결 오류로 다시 시도한 횟수(결과 기록용)."""
        ...
