"""
src/collectors/job/jobkorea/classification.py — 직무 코드 테이블 캐시 테스트.

역할/범위: 원격 로딩을 가짜 호출자로 대체해, 캐시가 모듈 전역이 아니라 인스턴스에 있고
(같은 테스트 안에서 새 인스턴스는 다시 로딩한다) 실패가 수집을 막지 않는지 검증한다.
이 테스트는 캐시를 인스턴스로 캡슐화한 뒤에야 쓸 수 있게 된 것이다 — 전역 변수였을 때는
테스트끼리 캐시를 공유해 실행 순서에 결과가 좌우됐다.
"""

from src.collectors.job.jobkorea.classification import ClassificationTable

RAW = '{"4010000128": {"name": "경영지원"}, "4010000129": {"noname": 1}}'


def test_loads_once_and_caches():
    calls = []

    def fetch():
        calls.append(1)
        return RAW

    table = ClassificationTable(fetch_raw=fetch)

    assert table.as_dict() == {"4010000128": "경영지원"}
    assert table.as_dict() == {"4010000128": "경영지원"}
    assert len(calls) == 1


def test_each_instance_has_its_own_cache():
    first = ClassificationTable(fetch_raw=lambda: RAW)
    second = ClassificationTable(fetch_raw=lambda: '{"1": {"name": "다른표"}}')

    assert first.as_dict() == {"4010000128": "경영지원"}
    assert second.as_dict() == {"1": "다른표"}


def test_failure_returns_empty_table_and_retries_next_time():
    attempts = []

    def flaky():
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("HTTP 500")
        return RAW

    table = ClassificationTable(fetch_raw=flaky)

    assert table.as_dict() == {}  # 직무명은 보강 정보 — 실패해도 수집을 막지 않는다
    assert table.as_dict() == {"4010000128": "경영지원"}
    assert len(attempts) == 2
