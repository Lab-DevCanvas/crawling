"""준비 상태 보고의 출력·실패 기준 테스트.

이 보고를 사람이 읽고 "값을 넣어야 하는가"를 판단한다. 그래서 키 이름만 찍고 끝내면 안 되고,
의도해 끈 것을 실패로 세어도 안 된다 — 늘 빨간불이 되면 사람이 보고를 읽지 않게 된다.
"""

from scripts.checks.env_readiness import evaluate, incomplete, report_lines
from src.shared.config import Settings
from src.shared.config.readiness import FEATURES, FeatureState, describe

#: 모양 이름마다 그 모양을 만족하는 예시 값.
USABLE_BY_SHAPE: dict[str, str] = {
    "absolute_https": "https://example.com/callback",
    "google_client_id": "123-abc.apps.googleusercontent.com",
    "origin_list": '["https://example.com"]',
    "sentry_dsn": "https://public@example.com/1",
    "posthog_project_key": "phc_example",
    "x_access_token": "123-example",
}


def _settings(**overrides) -> Settings:
    """필요한 값을 **모두 채운** 설정에서 시작해 필요한 것만 덮어쓴다.

    기본값에서 시작하면 여러 기능이 동시에 "값 없음"이 되어, 한 기능을 보려는 테스트가 다른
    기능의 상태에 따라 깨진다. 기능을 더해도 이 헬퍼가 자동으로 채운다.
    """
    filled = {
        field: "채움"
        for feature in FEATURES
        for field in feature.required
        if isinstance(Settings.model_fields[field].annotation, type)
        and issubclass(Settings.model_fields[field].annotation, str)
    }
    # 모양까지 보는 필드는 그 모양을 만족하는 값으로 채운다. `"채움"`은 비어 있지 않을 뿐
    # 그 자리에서 쓸 수 없는 값이라, 그대로 두면 **채워 넣었는데도 꺼졌다고 보고된다.**
    #
    # 필드 이름이 아니라 **모양 이름**으로 고르는 이유: 모양이 붙은 필드를 하나 더해도 이
    # 헬퍼가 자동으로 채우고, 모양을 새로 만들면서 예시를 빠뜨리면 여기서 바로 터진다.
    filled.update(
        {
            field: USABLE_BY_SHAPE[shape]
            for feature in FEATURES
            for field, shape in feature.shapes
            if isinstance(Settings.model_fields[field].annotation, type)
            and issubclass(Settings.model_fields[field].annotation, str)
        }
    )
    return Settings(_env_file=None, **{**filled, **overrides})


def test_a_missing_value_is_counted_as_a_failure():
    _, failures = evaluate(_settings(anthropic_api_key=""))

    assert [status.feature.name for status in failures] == ["데이터 정제 배치"]


def test_a_switched_off_feature_is_not_a_failure():
    """의도해 끈 것을 실패로 세면 일부러 끈 기능 때문에 늘 빨간불이 된다."""
    _, failures = evaluate(
        _settings(ai_search_enabled=False, google_ai_studio_api_key="", anthropic_api_key="sk-x")
    )

    assert failures == []


def test_nothing_fails_when_every_value_is_present():
    _, failures = evaluate(_settings(anthropic_api_key="sk-x"))

    assert failures == []


def test_a_missing_value_report_names_the_key_and_the_consequence():
    """키 이름만 있으면 그것이 중요한지 판단할 수 없다 — 무엇이 안 되는지 함께 있어야 한다."""
    lines, _ = evaluate(_settings(anthropic_api_key=""))
    text = "\n".join(lines)

    assert "ANTHROPIC_API_KEY" in text
    assert "그래서:" in text
    assert "정제가 아예 돌지 않는다" in text


def test_every_feature_appears_in_the_report():
    """보고에서 빠진 기능은 꺼져 있어도 아무도 모른다."""
    statuses = describe(_settings())
    lines = report_lines(statuses)

    for status in statuses:
        assert any(status.feature.name in line for line in lines), status.feature.name


def test_each_state_is_shown_with_a_distinct_mark():
    """세 상태가 같은 글자로 찍히면 보고를 읽어도 구분할 수 없다."""
    statuses = describe(_settings(anthropic_api_key="", ai_search_enabled=False))
    text = "\n".join(report_lines(statuses))

    assert "켜짐" in text
    assert "꺼짐(스위치)" in text
    assert "꺼짐(값 없음)" in text


def test_a_switched_off_feature_shows_no_missing_keys():
    """끌 작정인 기능의 빈 값까지 함께 찍으면 "꺼짐(스위치)"인데 채울 값이 있다는 뜻으로 읽힌다."""
    statuses = describe(_settings(ai_search_enabled=False, google_ai_studio_api_key=""))
    search = next(s for s in statuses if s.feature.name == "AI 검색")
    lines = report_lines([search])

    assert search.state is FeatureState.OFF_BY_SWITCH
    assert not any("비어 있는 값" in line for line in lines)


def test_an_empty_status_list_does_not_crash():
    """기능을 전부 걷어낸 상태에서 줄 너비 계산이 터지면, 그 상황을 알아볼 수도 없다."""
    assert report_lines([]) == []
    assert incomplete([]) == []
