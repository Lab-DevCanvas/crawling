"""기동 시점의 조립 검증.

## 왜 이것이 필요한가

조립은 **요청마다** 일어난다. 그래서 선언의 오타나 꺼진 스위치는 서버가 뜬 뒤 요청에서만
드러났고, 그동안 `/health`는 통과했다 — 배포의 health 기반 자동 복구가 발동하지 않으므로
**설정이 깨진 배포가 그대로 남는다.** 기동 시 거절하면 그 배포는 뜨지 못하고 옛 이미지로
되돌아간다.

반대 방향도 중요하다: 이 검증이 **데이터베이스나 공급자를 부르면** 그것이 늦게 뜨는 환경에서
멀쩡한 배포가 실패한다. 그래서 선언과 설정만 본다.
"""

import pytest

from src.api.deps import verify_search_assembly
from src.shared.config import get_settings
from src.shared.config.variants import load_catalog, variant_fingerprint
from src.shared.errors.ai_search import SearchVariantSetupError


@pytest.fixture(autouse=True)
def _clear_settings():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_the_committed_declaration_passes(monkeypatch):
    """저장소에 커밋된 선언으로는 서버가 떠야 한다 — 그러지 못하면 배포가 전부 막힌다."""
    monkeypatch.delenv("SEARCH_VARIANT", raising=False)
    get_settings.cache_clear()

    fingerprint = verify_search_assembly()

    assert fingerprint.startswith(load_catalog().default + ":")


def test_an_unknown_variant_name_refuses_to_start(monkeypatch):
    """이름 오타는 지금까지 **첫 검색 요청**에서만 드러났다."""
    monkeypatch.setenv("SEARCH_VARIANT", "없는-조합")
    get_settings.cache_clear()

    with pytest.raises(SearchVariantSetupError):
        verify_search_assembly()


def test_a_decision_variant_without_its_key_refuses_to_start(monkeypatch):
    """스위치·키가 없는 조합으로 뜬 서버는 health를 통과하면서 검색만 전부 거절했다."""
    monkeypatch.setenv("SEARCH_VARIANT", "decision-fragment")
    monkeypatch.setenv("AI_SEARCH_ENABLED", "true")
    monkeypatch.delenv("DECISION_ENABLED", raising=False)
    get_settings.cache_clear()

    with pytest.raises(SearchVariantSetupError, match="DECISION_ENABLED"):
        verify_search_assembly()


def test_a_disabled_search_does_not_require_provider_keys(monkeypatch):
    """검색이 꺼진 환경(로컬·CI)에서 키를 요구하면 그 환경이 뜨지 못한다."""
    monkeypatch.setenv("SEARCH_VARIANT", "decision-fragment")
    monkeypatch.setenv("AI_SEARCH_ENABLED", "false")
    monkeypatch.delenv("DECISION_ENABLED", raising=False)
    get_settings.cache_clear()

    assert verify_search_assembly().startswith("decision-fragment:")


def test_the_verification_touches_no_database_or_provider(monkeypatch):
    """기동이 외부 의존에 묶이면 데이터베이스가 늦게 뜨는 환경에서 멀쩡한 배포가 실패한다."""
    from src.api import deps

    def forbidden(*args, **kwargs):
        raise AssertionError("기동 검증이 데이터베이스를 불렀다")

    # **조립이 이미 바인딩한 이름**을 바꾼다. 원래 모듈(`src.infra.db`)을 바꾸면 조립이 그
    # 함수를 불러도 통과한다 — 통과할 수밖에 없는 시험이었다.
    monkeypatch.setattr(deps, "get_db", forbidden)
    monkeypatch.setattr("src.infra.ai_decision.post_json", forbidden)
    monkeypatch.delenv("SEARCH_VARIANT", raising=False)
    get_settings.cache_clear()

    verify_search_assembly()


def test_the_fingerprint_changes_when_a_stage_changes():
    """이름이 같고 단계만 다른 조합이 배포될 수 있다 — 그때 이름만으로는 차이를 말하지 못한다."""
    catalog = load_catalog()
    baseline = catalog.variants["baseline"]
    changed = type(baseline)(
        name=baseline.name,
        description=baseline.description,
        stages={**baseline.stages, "relevance": "decision_binary"},
        index=baseline.index,
    )

    assert variant_fingerprint(baseline) != variant_fingerprint(changed)
    # 지문은 **같은지 다른지**만 말한다 — 어떤 공급자를 쓰는지는 드러나지 않는다.
    assert "decision_binary" not in variant_fingerprint(changed)


def test_the_fingerprint_is_stable_across_calls():
    """배포 검증이 대조하는 값이라, 같은 선언에서 매번 같아야 한다."""
    baseline = load_catalog().variants["baseline"]

    assert variant_fingerprint(baseline) == variant_fingerprint(baseline)


def test_every_declared_variant_passes_the_startup_check(monkeypatch):
    """**쓰지 않는 조합의 오타도 지금 잡는다.**

    기동 검증은 지금 고른 조합 하나만 본다. 그래서 비교용으로만 적어 둔 조합이 기동을 막는
    상태로 남아 있으면, 그 조합으로 바꿔 배포하는 순간 서버가 뜨지 못한다 — 가장 나쁜 시점이다.
    커밋된 선언 전체를 여기서 한 번에 본다.

    분류 모델을 쓰는 조합은 스위치·키가 있어야 통과하므로 켜 둔다(없을 때 거절하는 것은
    `test_a_decision_variant_without_its_key_refuses_to_start`가 본다).
    """
    monkeypatch.setenv("AI_SEARCH_ENABLED", "true")
    monkeypatch.setenv("DECISION_ENABLED", "true")
    monkeypatch.setenv("DECISION_API_KEY", "test-key")
    monkeypatch.setenv("DECISION_BASE_URL", "https://example.invalid/v1")

    fingerprints = {}
    for name in load_catalog().variants:
        monkeypatch.setenv("SEARCH_VARIANT", name)
        get_settings.cache_clear()
        fingerprints[name] = verify_search_assembly()

    assert set(fingerprints) == set(load_catalog().variants)
    # 지문이 겹치면 두 선언이 **같은 것**이다 — 비교가 "차이 없음"을 말하게 된다.
    assert len(set(fingerprints.values())) == len(fingerprints)


def test_a_missing_decision_address_is_rejected(monkeypatch):
    """주소는 기본값이 없다 — 추측한 주소로 질문이 나가는 것을 막는다."""
    monkeypatch.setenv("AI_SEARCH_ENABLED", "true")
    monkeypatch.setenv("SEARCH_VARIANT", "decision-binary")
    monkeypatch.setenv("DECISION_ENABLED", "true")
    monkeypatch.setenv("DECISION_API_KEY", "test-key")
    monkeypatch.setenv("DECISION_BASE_URL", "")
    get_settings.cache_clear()

    with pytest.raises(SearchVariantSetupError) as raised:
        verify_search_assembly()

    get_settings.cache_clear()
    assert "DECISION_BASE_URL" in str(raised.value)
