"""
`scripts/verify_deployment.py`의 컬렉션 분류 계약 테스트.

역할/범위: 배포된 서버에 붙는 검증 스크립트 전체를 여기서 돌리지는 않는다(네트워크와 운영
MongoDB가 필요하다). 대신 **실제 DB 없이 검증할 수 있는 부분**인 컬렉션 분류만 고정한다.

이 분류가 왜 테스트 대상인가: 최신본(`raw_<source>`)과 버전 이력(`raw_<source>_versions`)은
불변식이 정반대다 — 최신본은 `source_native_id`가 유일해야 하고, 이력은 같은
`source_native_id`로 여러 건이 쌓이는 것이 정상이다(`RawRepository._ensure_indexes()`가
이력 컬렉션에만 유니크가 아닌 인덱스를 만든다). 이름 앞자리만 보고 한꺼번에 훑으면 정상 동작인
이력이 매일 실패로 보고되고, 그 알람이 한 달 가까이 울린 적이 있다.
"""

import importlib.util
import sys
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[2]


def _load():
    """`scripts/`는 패키지가 아니라 파일 경로로 직접 로드한다(scripts/checks/만 패키지다)."""
    path = CRAWLING_ROOT / "scripts" / "verify_deployment.py"
    spec = importlib.util.spec_from_file_location("verify_deployment_under_test", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_version_history_collections_are_not_checked_for_native_id_uniqueness():
    """이력 컬렉션이 최신본 쪽으로 분류되면 정상 데이터가 실패로 보고된다 — 그 회귀를 막는다."""
    raw, versions = _load().partition_raw_collections(
        ["raw_linkareer", "raw_linkareer_versions", "raw_bokjiro", "raw_bokjiro_versions"]
    )

    assert raw == ["raw_bokjiro", "raw_linkareer"]
    assert versions == ["raw_bokjiro_versions", "raw_linkareer_versions"]


def test_non_raw_collections_are_ignored():
    """`common_activities`·`crawl_jobs` 등은 이 검사의 대상이 아니다(각자 다른 키를 쓴다)."""
    raw, versions = _load().partition_raw_collections(
        ["common_activities", "crawl_jobs", "source_configs", "raw_saramin"]
    )

    assert raw == ["raw_saramin"]
    assert versions == []


def test_empty_database_yields_empty_partitions():
    raw, versions = _load().partition_raw_collections([])

    assert raw == []
    assert versions == []
