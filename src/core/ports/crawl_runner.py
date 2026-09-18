"""
CrawlRunnerPort — `CrawlJobService`가 실제로 호출하는 collector 실행 기능의 추상 인터페이스.
`src/core/ports/activity_repository.py`와 동일한 목적/설계 근거(`docs/architecture.md` 참고).

이 port가 있어야 하는 이유: 실제 실행부(`src/core/services/collection/crawl_runner.py`)는 소스별
repository를 실행 시점에 만들어야 해서 MongoDB 핸들을 인자로 받는다. 서비스가 그 함수를 직접
호출하면 서비스가 MongoDB 핸들을 들고 있어야 하고, 그러면 API 서비스 계층이 DB 드라이버를 알게
된다 — 이 port를 두고 DB 핸들은 구현체(`src/infra/crawl_runner.py`)만 알게 한다.
"""

from typing import Protocol


class CrawlRunnerPort(Protocol):
    def known_sources(self) -> set[str]:
        """지금 실행 가능한 collector source명 전체(예: API 키가 없어 비활성인 소스는 빠진다)."""
        ...

    def run_source(self, source: str) -> dict:
        """단일 소스를 수집·적재하고 요약 dict를 반환한다."""
        ...

    def run_all(self) -> dict:
        """전체 소스를 순차 수집·적재하고 소스별 결과·실패·건너뜀을 모아 반환한다."""
        ...
