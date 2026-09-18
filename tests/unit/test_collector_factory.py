"""
src/collectors/factory.py — collector 조립과 레지스트리 정합성 테스트.

역할/범위: `build_collectors()`가 만드는 소스 목록과 `SOURCE_REGISTRY`가 갈라지지 않는지 검증한다.
예전에는 이 조립 코드가 `src/core/services/collection/crawl_runner.py`에 있어 두 목록이 서로 모르는 채로
어긋날 수 있었다 — 이 테스트가 그 드리프트를 막는 자물쇠다. 네트워크 호출은 없다(collector 생성만).
"""

import pytest

from src.collectors import factory
from src.collectors.registry import SOURCE_REGISTRY
from src.shared.config import get_settings


@pytest.fixture(autouse=True)
def _clear_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_builder_sources_match_source_registry():
    assert set(factory._builders()) == set(SOURCE_REGISTRY)


def test_registry_alignment_reports_both_directions():
    with pytest.raises(ValueError) as excinfo:
        factory._assert_registry_alignment({"linkareer", "존재하지_않는_소스"})

    message = str(excinfo.value)
    assert "존재하지_않는_소스" in message  # 빌더에만 있는 소스
    assert "bokjiro" in message  # 레지스트리에만 있는 소스


def test_build_collectors_returns_instance_per_source(monkeypatch):
    monkeypatch.setenv("DATA_GO_KR_SERVICE_KEY_DECODING", "key")
    monkeypatch.setenv("YOUTHCENTER_API_KEY", "key")
    get_settings.cache_clear()

    collectors = build = factory.build_collectors()

    assert set(collectors) == set(SOURCE_REGISTRY)
    for source, collector in build.items():
        assert collector.source == source


def test_build_collectors_skips_sources_without_api_key(monkeypatch):
    monkeypatch.setenv("DATA_GO_KR_SERVICE_KEY_DECODING", "")
    monkeypatch.setenv("YOUTHCENTER_API_KEY", "")
    get_settings.cache_clear()

    collectors = factory.build_collectors()

    assert "bokjiro" not in collectors
    assert "youthcenter" not in collectors
    assert "linkareer" in collectors  # 키가 필요 없는 소스는 그대로 남는다


def test_crawl_runner_reexports_the_same_factory():
    """`crawl_runner.build_collectors`는 별도 구현이 아니라 factory의 것을 그대로 쓴다."""
    from src.core.services.collection import crawl_runner

    assert crawl_runner.build_collectors is factory.build_collectors
