"""
잡코리아 직무 코드→이름 룩업 테이블의 로딩·캐시.

역할/범위: 상세페이지는 직무를 코드 배열(예: "4010000128")로만 준다. 사람이 읽을 이름으로 바꾸려면
CDN의 정적 매핑 JSON이 필요한데, 공고마다 다시 받을 이유가 없으므로 한 번만 받아 재사용한다.

캐시를 모듈 전역 변수가 아니라 `ClassificationTable` 인스턴스 안에 둔다 — 전역 가변 상태는
(1) 테스트가 서로의 캐시를 물려받아 실행 순서에 따라 결과가 달라지고, (2) 캐시를 비우려면 전역
변수를 직접 건드려야 해서 소유자가 불분명해진다. 인스턴스를 만든 쪽(`collector.py`의
`JobkoreaCollector`)이 수명을 가진다.

로딩 실패는 치명적이지 않다 — 직무명은 보강 정보이므로, 실패하면 경고만 남기고 빈 테이블로
동작한다(직무명 없이 나머지 필드는 그대로 수집된다).
"""

from __future__ import annotations

from collections.abc import Callable

from src.collectors.job.jobkorea import client, parser


class ClassificationTable:
    """직무 코드→이름 룩업 테이블. 최초 조회 시 한 번만 원격에서 받아 인스턴스에 캐시한다."""

    def __init__(self, fetch_raw: Callable[[], str] | None = None) -> None:
        """`fetch_raw`는 원본 JSON 문자열을 돌려주는 호출자 — 기본값은 CDN 조회다.
        테스트나 오프라인 실행에서 다른 출처를 끼워 넣을 수 있게 주입 가능하게 둔다."""
        self._fetch_raw = fetch_raw or client.fetch_classification_table_raw
        self._table: dict | None = None

    def as_dict(self) -> dict:
        """{코드: 직무명} 딕셔너리를 반환한다. 로딩에 성공한 뒤로는 캐시를 재사용하고, 실패하면
        빈 딕셔너리를 반환하되 캐시하지 않는다(일시적 장애라면 다음 호출에서 다시 시도한다)."""
        if self._table is None:
            self._table = self._load()
        return self._table or {}

    def _load(self) -> dict | None:
        try:
            table = parser.parse_classification_table(self._fetch_raw())
        except Exception as e:  # noqa: BLE001 — 직무명은 보강 정보라 수집 전체를 막지 않는다
            print(f"[JobKorea] WARN: 직무 코드 테이블 로드 실패: {e}")
            return None
        print(f"[JobKorea] 직무 코드 테이블 로드: {len(table)}개")
        return table
