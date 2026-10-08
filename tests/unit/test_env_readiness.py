"""기능별 준비 상태 판정을 고정한다.

이 판정이 틀리면 **꺼진 기능을 켜진 것으로 보고한다** — 그러면 이 모듈이 메우려던 구멍(조용히
꺼지는 것)이 그대로 남고, 오히려 "확인했다"는 잘못된 안심을 준다.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from src.shared.config import CRAWLING_ROOT, Settings
from src.shared.config.readiness import (
    FEATURES,
    FeatureState,
    declared_env_keys,
    describe,
)


def _settings(**overrides) -> Settings:
    """기본값으로 만든 뒤 필요한 것만 덮어쓴다 — 실제 환경변수를 읽지 않는다."""
    return Settings(_env_file=None, **overrides)


# ---------------------------------------------------------------------------
# 선언이 실제 코드와 맞는가 — 이게 틀리면 판정 전체가 무의미하다
# ---------------------------------------------------------------------------
def test_every_declared_field_exists_in_settings():
    """선언한 이름이 `Settings`에 없으면 판정이 조용히 틀린다(없는 값을 비었다고 본다)."""
    fields = set(Settings.model_fields)
    for feature in FEATURES:
        for field in (*feature.required, *((feature.switch,) if feature.switch else ())):
            assert field in fields, f"{feature.name}이 없는 설정 `{field}`를 요구한다"


def test_every_declared_key_is_in_the_env_template():
    """템플릿에 없는 키를 요구하면, 저장소를 clone한 사람이 무엇을 채울지 알 수 없다."""
    template = (Path(CRAWLING_ROOT) / ".env.example").read_text(encoding="utf-8")
    keys = set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]*)=", template, re.MULTILINE))
    assert declared_env_keys() <= keys, declared_env_keys() - keys


def test_switch_fields_are_boolean():
    """스위치가 문자열이면 "false"가 참으로 읽혀 꺼둔 기능이 켜진 것으로 보고된다."""
    for feature in FEATURES:
        if feature.switch:
            annotation = Settings.model_fields[feature.switch].annotation
            assert annotation is bool, f"{feature.switch}는 bool이어야 한다(현재 {annotation})"


@pytest.mark.parametrize("feature", FEATURES, ids=lambda f: f.name)
def test_every_feature_explains_what_absence_causes(feature):
    """무엇이 꺼지는지 적혀 있지 않으면 보고를 읽어도 판단할 수 없다."""
    assert len(feature.when_absent) > 15, feature.name


# ---------------------------------------------------------------------------
# 판정 자체
# ---------------------------------------------------------------------------
def test_missing_required_value_is_reported_as_missing():
    statuses = {s.feature.name: s for s in describe(_settings(anthropic_api_key=""))}
    refinement = statuses["데이터 정제 배치"]

    assert refinement.state is FeatureState.MISSING_VALUES
    assert refinement.missing == ("anthropic_api_key",)
    assert not refinement.ready


def test_present_required_value_is_ready():
    statuses = {s.feature.name: s for s in describe(_settings(anthropic_api_key="sk-x"))}
    assert statuses["데이터 정제 배치"].ready


def test_switch_off_is_not_the_same_as_missing_values():
    """의도해 끈 것과 빠뜨린 것을 섞으면, 일부러 끈 기능 때문에 늘 빨간불이 된다."""
    statuses = {
        s.feature.name: s
        for s in describe(_settings(ai_search_enabled=False, google_ai_studio_api_key=""))
    }
    assert statuses["AI 검색"].state is FeatureState.OFF_BY_SWITCH
    assert statuses["AI 검색"].missing == ()


def test_switch_on_but_value_missing_is_reported():
    """켜려 했는데 값이 없는 상태 — 실제로 서버가 503을 돌려주던 모양이다."""
    statuses = {
        s.feature.name: s
        for s in describe(_settings(ai_search_enabled=True, google_ai_studio_api_key=""))
    }
    assert statuses["AI 검색"].state is FeatureState.MISSING_VALUES
    assert statuses["AI 검색"].missing == ("google_ai_studio_api_key",)


def test_whitespace_only_value_counts_as_missing():
    """공백만 들어간 값은 넣은 것이 아니다 — 복사 실수로 흔히 생긴다."""
    statuses = {s.feature.name: s for s in describe(_settings(anthropic_api_key="   "))}
    assert statuses["데이터 정제 배치"].state is FeatureState.MISSING_VALUES


def test_numeric_zero_and_false_are_meaningful_values():
    """0이나 거짓을 "비었다"고 보면 "0으로 설정함"과 "설정하지 않음"을 구분할 수 없다."""
    from src.shared.config.readiness import _is_blank

    assert not _is_blank(0)
    assert not _is_blank(False)
    assert _is_blank("")


def test_feature_names_are_unique():
    """이름이 겹치면 보고에서 한쪽이 가려진다."""
    names = [f.name for f in FEATURES]
    assert len(names) == len(set(names))
