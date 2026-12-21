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


# ---------------------------------------------------------------------------
# 상위 기능에 막힌 경우 — 값만 보면 "켜짐"으로 잘못 보고했다
# ---------------------------------------------------------------------------
def test_a_feature_is_not_ready_when_the_feature_it_needs_is_off():
    """AI 검색이 꺼져 있으면 재정렬·벡터 검색은 **한 번도 돌지 않는다.**

    자기 설정만 보고 "켜짐"이라고 하면, 이 모듈이 막으려던 "조용히 꺼짐"이 보고 안에 생긴다 —
    보고를 믿고 켜졌다고 판단하는 쪽이 더 위험하다.
    """
    statuses = {
        s.feature.name: s
        for s in describe(
            _settings(
                ai_search_enabled=False,
                ai_rerank_enabled=True,
                google_cloud_project="p",
                ai_vector_enabled=True,
                ai_postgres_dsn="dsn",
            )
        )
    }

    assert statuses["검색 결과 재정렬"].state is FeatureState.BLOCKED_BY_FEATURE
    assert statuses["벡터 검색"].state is FeatureState.BLOCKED_BY_FEATURE
    assert not statuses["검색 결과 재정렬"].ready
    assert not statuses["벡터 검색"].ready


def test_a_dependent_feature_is_ready_once_its_requirement_is_on():
    """막힘 판정이 너무 세면, 제대로 켠 기능까지 꺼졌다고 보고해 보고를 못 믿게 된다."""
    statuses = {
        s.feature.name: s
        for s in describe(
            _settings(
                ai_search_enabled=True,
                google_ai_studio_api_key="k",
                ai_rerank_enabled=True,
                google_cloud_project="p",
            )
        )
    }

    assert statuses["AI 검색"].ready
    assert statuses["검색 결과 재정렬"].ready


def test_being_blocked_is_not_counted_as_a_missing_value():
    """막힌 것은 값을 빠뜨린 것이 아니다 — 섞으면 값을 채워 넣으라고 잘못 안내한다."""
    statuses = {
        s.feature.name: s
        for s in describe(_settings(ai_search_enabled=False, ai_rerank_enabled=True))
    }

    assert statuses["검색 결과 재정렬"].missing == ()


def test_every_required_feature_name_exists():
    """이름이 틀리면 판정이 조회 실패로 터지거나, 조용히 막힘을 건너뛴다."""
    names = {feature.name for feature in FEATURES}

    for feature in FEATURES:
        if feature.requires_feature:
            assert feature.requires_feature in names, feature.name


def test_a_required_feature_is_declared_before_the_feature_that_needs_it():
    """판정이 선언 순서대로 돌므로, 뒤에 선언된 기능에 의존하면 아직 판정되지 않은 것을 본다."""
    seen: set[str] = set()

    for feature in FEATURES:
        if feature.requires_feature:
            assert feature.requires_feature in seen, feature.name
        seen.add(feature.name)


def test_a_feature_that_needs_values_must_declare_them():
    """선언이 비면 보고가 "켜짐"이라고 말하면서 실제로는 전부 거부되는 상태가 생긴다.

    모든 기능에 요구값을 강요하지는 않는다 — 스위치만으로 켜고 끄는 기능이 실제로 있다. 대신
    **값 없이는 동작할 수 없다고 이 저장소가 아는 기능**만 지목해 그 선언이 비지 않았는지 본다.
    그 목록이 늘면 여기에 한 줄을 더한다.
    """
    needs_values = {
        "문서 저장소",
        "관계형 저장소 쓰기",
        "데이터 정제 배치",
        "AI 검색",
        "계정 로그인",
        "Google 로그인",
        "Apple 로그인",
    }
    by_name = {feature.name: feature for feature in FEATURES}
    missing = sorted(needs_values - set(by_name))
    assert missing == [], f"목록에 있으나 선언에 없는 기능: {missing}"

    for name in sorted(needs_values):
        assert by_name[name].required, f"{name}의 required가 비어 있다"


def test_the_account_feature_requires_both_values_it_actually_needs():
    """서명 비밀값만 선언하고 있었다 — 관계형 저장소 설정이 없으면 그 경로 전체가 503인데
    보고는 READY라고 말했다."""
    account = next(feature for feature in FEATURES if feature.name == "계정 로그인")

    assert set(account.required) == {"jwt_secret", "database_url"}


def test_brake_fields_are_boolean():
    """브레이크가 문자열이면 `"false"`가 참으로 읽혀, 풀어 둔 브레이크를 걸린 것으로 보고한다."""
    for feature in FEATURES:
        if feature.brake:
            annotation = Settings.model_fields[feature.brake].annotation
            assert annotation is bool, f"{feature.brake}는 bool이어야 한다(현재 {annotation})"


def test_a_pulled_brake_reports_as_off():
    """브레이크가 걸려 있으면 값이 다 있어도 **꺼짐**으로 보고한다.

    안전을 위해 기본이 참인 브레이크가 있다(`marketing_dry_run` — 글만 만들고 올리지 않는다).
    그것을 켜짐으로 보고하면, 사람은 글이 바깥에 올라가고 있다고 믿는다. 이 모듈이 막으려던
    조용한 꺼짐이 보고 안에 생기는 것이다.
    """
    braked = _settings(
        marketing_dry_run=True,
        marketing_google_ai_api_key="있다",
        marketing_x_api_key="있다",
        marketing_x_api_secret="있다",
    )

    reported = {status.feature.name: status for status in describe(braked)}

    assert reported["마케팅 글 작성"].state is FeatureState.READY
    assert reported["마케팅 발행 — X"].state is FeatureState.OFF_BY_SWITCH


def test_releasing_the_brake_turns_publishing_on():
    """브레이크를 풀고 값이 다 있으면 켜짐이다 — 그러지 않으면 켤 방법이 없다는 뜻이 된다."""
    live = _settings(
        marketing_dry_run=False,
        marketing_google_ai_api_key="있다",
        marketing_x_api_key="있다",
        marketing_x_api_secret="있다",
        marketing_x_access_token="1234567890-AbCdEfGhIjKlMnOpQrStUvWxYz0123456789Ab",
        marketing_x_access_secret="있다",
    )

    reported = {status.feature.name: status for status in describe(live)}

    assert reported["마케팅 발행 — X"].state is FeatureState.READY


def test_publishing_waits_for_the_writing():
    """글을 못 만드는데 발행이 켜짐으로 보이면, 올라가지 않는 이유를 플랫폼 쪽에서 찾게 된다."""
    no_writer = _settings(
        marketing_dry_run=False,
        marketing_google_ai_api_key="",
        marketing_x_api_key="있다",
        marketing_x_api_secret="있다",
    )

    reported = {status.feature.name: status for status in describe(no_writer)}

    assert reported["마케팅 글 작성"].state is FeatureState.MISSING_VALUES
    assert reported["마케팅 발행 — X"].state is FeatureState.BLOCKED_BY_FEATURE


def test_the_report_covers_marketing_publishing():
    """**기계에서 찾은 것.** 지금 실제로 키를 기다리는 기능이 보고에 없었다.

    준비 상태 보고는 "키만 넣으면 돌아가는가"에 답하는 자리다. 마케팅 발행은 코드가 다 섰고
    사람이 플랫폼 콘솔에서 키를 받아 오는 중인데, 그 기능이 보고에 한 줄도 없었다 — 보고를
    끝까지 읽고 "다 됐다"고 결론 내릴 수 있는 상태였다.
    """
    names = {feature.name for feature in FEATURES}

    assert "마케팅 글 작성" in names
    assert sum(1 for name in names if name.startswith("마케팅 발행")) == 4, (
        "플랫폼 넷을 각각 보고해야 한다 — 하나로 묶으면 어느 플랫폼이 비었는지 알 수 없다"
    )


def test_the_report_says_where_it_looked():
    """보고가 **어디를 보고 말하는지** 밝혀야 한다.

    이 판정은 프로세스 환경변수와 저장소 `.env`만 읽고 비밀값 저장소는 보지 않는다. 그 사실을
    적지 않으면 자기 기계에서 돌린 사람이 "값 없음"을 **서버의 사실로** 읽는다 — 서버에는 배포가
    값을 넣어 주므로 같은 명령이 거기서는 다른 답을 낸다.
    """
    entry = (CRAWLING_ROOT / "scripts" / "check_env_readiness.py").read_text(encoding="utf-8")

    assert "본 곳:" in entry, "보고가 값의 출처를 밝히지 않는다"
    assert "비밀값 저장소는 보지 않는다" in entry
    assert "_ENV_FILE" in entry, "출처를 글자로 박지 말고 실제 경로를 적을 것"
