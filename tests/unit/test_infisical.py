"""Infisical 연동을 고정한다.

**틀렸을 때 실제 사고가 되는 것**을 고른다 — 값 마스킹 누락(로그 유출), 환경 파일 형식(값 안의
줄바꿈이 뒤를 망가뜨림), 키 비교(빠진 비밀값을 눈감아 줌), 그리고 로그인 실패의 원인 설명.

로그인·조회는 네트워크를 타므로 `urlopen`을 바꿔 끼운다. 실제 접속 없이 **무엇을 보내고 실패를
어떻게 설명하는지**를 본다 — 자격증명이 없는 환경에서도 이 테스트만으로 정확성을 확인할 수
있어야 한다.
"""

from __future__ import annotations

import io
import json
import urllib.error
from pathlib import Path

import pytest

from scripts.checks.infisical_parity import DECLARED_ABSENT, expected_keys
from scripts.infisical import (
    _HINTS,
    Credentials,
    InfisicalError,
    empty_keys,
    env_file_lines,
    explain_failure,
    fetch_secrets,
    login,
    mask_lines,
    missing_keys,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_credentials_need_all_three():
    """하나라도 비면 꺼진 것으로 본다 — 반쯤 설정된 상태로 호출하면 인증 실패만 늘어난다."""
    assert not Credentials("", "id", "secret").configured
    assert not Credentials("proj", "", "secret").configured
    assert not Credentials("proj", "id", "").configured
    assert Credentials("proj", "id", "secret").configured


def test_every_non_empty_value_is_masked(monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    lines = mask_lines({"A": "alpha", "B": "beta"})
    assert lines == ["::add-mask::alpha", "::add-mask::beta"]


def test_nothing_is_printed_outside_github_actions(monkeypatch):
    """`::add-mask::<값>`은 Actions에게만 지시다 — 그 밖에서는 **값을 찍는 줄**이다.

    가리려고 만든 장치가 값을 내보내는 가장 확실한 길이 됐다: 사람이나 에이전트가 환경을
    확인하려고 손으로 돌리면 비밀값 전체가 터미널과 그 기록에 남는다. 실제로 그렇게 샜다.
    """
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    assert mask_lines({"A": "alpha", "B": "beta"}) == []
    monkeypatch.setenv("GITHUB_ACTIONS", "false")
    assert mask_lines({"A": "alpha"}) == []


def test_empty_values_are_not_masked(monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    """빈 문자열을 가리게 하면 로그의 모든 줄바꿈 자리가 치환돼 로그를 읽을 수 없게 된다."""
    assert mask_lines({"A": "", "B": "beta"}) == ["::add-mask::beta"]


def test_env_file_uses_a_delimiter_so_newlines_survive():
    """`KEY=value` 한 줄로 쓰면 값 안의 줄바꿈이 그 뒤를 전부 망가뜨린다."""
    lines = env_file_lines({"KEY": "line1\nline2"})
    assert lines[0] == "KEY<<__KEY_EOF__"
    assert lines[1] == "line1\nline2"
    assert lines[2] == "__KEY_EOF__"


def test_env_file_order_is_stable():
    """순서가 흔들리면 같은 입력에 다른 출력이 나와 변경을 비교할 수 없다."""
    assert env_file_lines({"B": "2", "A": "1"})[0].startswith("A<<")


def test_missing_keys_reports_what_is_absent():
    assert missing_keys({"A", "B"}, {"A"}, {}) == ["B"]


def test_declared_absent_keys_are_not_reported():
    assert missing_keys({"A", "B"}, {"A"}, {"B": "아직 구하지 못했다"}) == []


def test_an_empty_value_is_reported():
    """키 존재만 보면 이 상태가 보이지 않는다.

    빈 값은 "없음"과 결과가 같다 — 그 키를 쓰는 기능만 조용히 꺼진 채 배포가 성공한다. 오히려 더
    나쁘다: 키가 보이니 넣었다고 믿게 된다.
    """
    assert empty_keys({"A", "B"}, {"A": "value", "B": ""}, {}) == ["B"]


def test_a_whitespace_only_value_is_empty():
    """공백만 있는 값은 설정으로 쓸 수 없다 — 그것을 "들어 있다"로 보면 같은 침묵이 생긴다."""
    assert empty_keys({"A"}, {"A": "   "}, {}) == ["A"]


def test_a_declared_absent_key_may_be_empty():
    """비어 있는 것이 정상이라고 등록한 키까지 보고하면 늘 빨간불이 되고, 그러면 사람이 이 보고를
    읽지 않게 된다 — 그때 진짜로 빠진 키도 함께 묻힌다."""
    assert empty_keys({"A"}, {"A": ""}, {"A": "아직 구하지 못했다"}) == []


def test_keys_the_code_does_not_expect_are_not_checked_for_emptiness():
    """코드가 모르는 키의 빈 값은 다른 규칙(unknown_keys)이 다룬다 — 한 사실을 두 곳에서 보고하면
    같은 문제가 두 번 나온다."""
    assert empty_keys({"A"}, {"A": "v", "Z": ""}, {}) == []


def test_extra_keys_in_the_store_are_not_violations():
    """저장소가 요구하지 않는 키가 Infisical에 더 있는 것은 문제가 아니다."""
    assert missing_keys({"A"}, {"A", "Z"}, {}) == []


def test_expected_keys_ignores_commented_optional_entries(tmp_path: Path):
    """주석 처리된 줄은 기본값을 쓰는 선택 항목이라 Infisical에 없어도 된다."""
    (tmp_path / ".env.example").write_text(
        "# 설명\nREQUIRED_KEY=\n# OPTIONAL_KEY=1\n", encoding="utf-8"
    )
    assert expected_keys(tmp_path) == {"REQUIRED_KEY"}


def test_expected_keys_excludes_the_bootstrap_credentials(tmp_path: Path):
    """부트스트랩 자격증명은 Infisical에 있을 수 없다 — 그것을 받으려면 이 값이 먼저 필요하다."""
    (tmp_path / ".env.example").write_text("MONGODB_URI=\nINFISICAL_CLIENT_ID=\n", encoding="utf-8")
    assert expected_keys(tmp_path) == {"MONGODB_URI"}


@pytest.mark.parametrize("reason", DECLARED_ABSENT.values())
def test_declared_absent_entries_carry_a_real_reason(reason: str):
    """이유가 비거나 한 마디면 "임시 예외"가 영구히 남는다 — 지울 조건이 적혀 있어야 한다."""
    assert len(reason) > 30


def test_the_real_env_example_has_expected_keys():
    """실제 템플릿에서 키가 하나도 안 읽히면 검사가 늘 통과해 버린다."""
    assert expected_keys(Path(__file__).resolve().parents[2])


def test_usage_limit_failure_names_the_real_cause():
    """제한이 소진되면 "접근 거부"로만 돌아와 자격증명이 틀린 것으로 읽힌다 — 실제로 그렇게 헤맸다."""
    explained = explain_failure(
        "거부됐다", '{"message":"Access denied due to client secret usage limit reached"}'
    )
    assert "사용 횟수 제한" in explained


def test_unrelated_failure_is_left_alone():
    """짚을 것이 없으면 원문을 그대로 둔다 — 틀린 추정을 붙이면 엉뚱한 곳을 고치게 된다."""
    assert explain_failure("거부됐다", '{"message":"something else"}') == "거부됐다"


@pytest.mark.parametrize("hint", _HINTS.values())
def test_every_hint_tells_the_reader_what_to_do(hint: str):
    assert len(hint) > 30


# ---------------------------------------------------------------------------
# 네트워크 경로 — urlopen을 바꿔 끼워 실제 접속 없이 본다
# ---------------------------------------------------------------------------
class _FakeResponse(io.BytesIO):
    """`urlopen`이 돌려주는 것처럼 컨텍스트 매니저로 쓰이는 응답."""

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        return None


def _patch_urlopen(monkeypatch, handler):
    """요청을 받아 응답(또는 예외)을 돌려주는 가짜를 끼운다."""
    import scripts.infisical as module

    def _urlopen(request, timeout=None):
        return handler(request)

    monkeypatch.setattr(module.urllib.request, "urlopen", _urlopen)


_CREDENTIALS = Credentials(project_id="p", client_id="c", client_secret="s")


def test_login_returns_the_access_token(monkeypatch):
    seen: dict[str, object] = {}

    def handler(request):
        seen["url"] = request.full_url
        seen["body"] = json.loads(request.data)
        return _FakeResponse(json.dumps({"accessToken": "tok"}).encode())

    _patch_urlopen(monkeypatch, handler)

    assert login(_CREDENTIALS) == "tok"
    assert seen["url"].endswith("/v1/auth/universal-auth/login")
    assert seen["body"] == {"clientId": "c", "clientSecret": "s"}


def test_a_login_response_without_a_token_is_an_error(monkeypatch):
    """토큰이 없는 응답을 통과시키면 그 뒤 조회가 인증 없이 나가 원인이 흐려진다."""
    _patch_urlopen(monkeypatch, lambda request: _FakeResponse(json.dumps({}).encode()))

    with pytest.raises(InfisicalError, match="접근 토큰이 없다"):
        login(_CREDENTIALS)


def test_a_usage_limit_rejection_explains_what_to_do(monkeypatch):
    """실제로 겪은 실패다 — 사용 횟수를 제한한 자격증명이 소진돼 거부됐다.

    상태코드만 전하면 자격증명이 틀린 것으로 오해해 새로 발급하게 된다. 본문의 문구를 보고
    무엇을 해야 하는지 함께 알려야 한다.
    """
    body = b'{"message":"Access denied due to client secret usage limit reached"}'

    def handler(request):
        raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, io.BytesIO(body))

    _patch_urlopen(monkeypatch, handler)

    with pytest.raises(InfisicalError) as caught:
        login(_CREDENTIALS)

    assert "사용 횟수" in str(caught.value)


def test_a_network_failure_is_reported_as_unreachable(monkeypatch):
    def handler(request):
        raise OSError("이름을 찾을 수 없다")

    _patch_urlopen(monkeypatch, handler)

    with pytest.raises(InfisicalError, match="접속할 수 없다"):
        login(_CREDENTIALS)


def test_fetch_secrets_maps_names_to_values_and_sends_the_token(monkeypatch):
    seen: dict[str, object] = {}

    def handler(request):
        seen["url"] = request.full_url
        seen["auth"] = request.headers.get("Authorization")
        payload = {
            "secrets": [
                {"secretKey": "A", "secretValue": "1"},
                {"secretKey": "B", "secretValue": "2"},
            ]
        }
        return _FakeResponse(json.dumps(payload).encode())

    _patch_urlopen(monkeypatch, handler)

    assert fetch_secrets("tok", "proj", "prod") == {"A": "1", "B": "2"}
    assert seen["auth"] == "Bearer tok"
    assert "workspaceId=proj" in seen["url"]
    assert "environment=prod" in seen["url"]


def test_an_environment_with_no_secrets_is_an_empty_mapping(monkeypatch):
    """빈 환경과 실패를 같은 모양으로 돌려주면 "값이 없다"와 "못 받았다"를 구분할 수 없다."""
    _patch_urlopen(monkeypatch, lambda request: _FakeResponse(json.dumps({}).encode()))

    assert fetch_secrets("tok", "proj", "dev") == {}


# ---------------------------------------------------------------------------
# 정합 판정 — 양쪽 방향을 다 보는지
# ---------------------------------------------------------------------------
def _patch_parity(monkeypatch, secrets_by_environment: dict[str, dict[str, str]]):
    """로그인·조회를 가짜로 바꿔 네트워크 없이 판정만 본다."""
    import scripts.checks.infisical_parity as module

    monkeypatch.setattr(module, "login", lambda credentials: "tok")
    monkeypatch.setattr(
        module,
        "fetch_secrets",
        lambda token, project_id, environment: secrets_by_environment.get(environment, {}),
    )
    return module


def test_a_key_the_code_does_not_know_is_reported(monkeypatch):
    """이름을 바꾸거나 기능을 지운 뒤 저장소에 남은 값 — 쓰이지 않는 비밀값은 노출 면적이다."""
    module = _patch_parity(monkeypatch, {"dev": {"OLD_RENAMED_KEY": "v"}, "prod": {}})

    violations = module.find_violations(REPO_ROOT, Credentials("p", "c", "s"))

    assert any("OLD_RENAMED_KEY" in v and "코드가 모른다" in v for v in violations)


def test_a_known_settings_field_is_not_reported_as_unknown(monkeypatch):
    """설정에 있는 키를 "모른다"고 보고하면 보고가 소음이 되어 아무도 읽지 않는다."""
    module = _patch_parity(monkeypatch, {"dev": {"MONGODB_URI": "v"}, "prod": {}})

    violations = module.find_violations(REPO_ROOT, Credentials("p", "c", "s"))

    assert not any("MONGODB_URI" in v and "코드가 모른다" in v for v in violations)


def test_a_declared_absent_key_is_not_reported_as_missing(monkeypatch):
    """비어 있는 것이 정상이라고 이유와 함께 등록한 키는 실패로 보지 않는다."""
    module = _patch_parity(monkeypatch, {"dev": {}, "prod": {}})

    violations = module.find_violations(REPO_ROOT, Credentials("p", "c", "s"))
    declared = next(iter(DECLARED_ABSENT))

    assert not any(f"`{declared}`가 없다" in v for v in violations)


def test_every_checked_environment_appears_in_the_report(monkeypatch):
    """한 환경만 보고 넘어가면 다른 환경의 누락을 영원히 못 본다."""
    module = _patch_parity(
        monkeypatch, {name: {"UNKNOWN_X": "v"} for name in module_environments()}
    )

    violations = module.find_violations(REPO_ROOT, Credentials("p", "c", "s"))

    for environment in module_environments():
        assert any(f"'{environment}'" in v for v in violations), environment


def module_environments() -> tuple[str, ...]:
    from scripts.checks.infisical_parity import CHECKED_ENVIRONMENTS

    return tuple(CHECKED_ENVIRONMENTS)


def test_every_request_names_itself(monkeypatch):
    """표준 라이브러리의 기본 이름으로 나가면 앞단의 봇 차단이 403으로 거절한다."""
    from scripts import infisical

    seen = []

    def fake_open(request, timeout):
        seen.append(request.get_header("User-agent"))
        return io.BytesIO(json.dumps({"accessToken": "t", "secrets": []}).encode())

    monkeypatch.setattr(infisical.urllib.request, "urlopen", fake_open)
    token = infisical.login(infisical.Credentials("p", "i", "s"))
    infisical.fetch_secrets(token, "p", "prod")
    assert seen == [infisical.USER_AGENT] * 2
    assert "urllib" not in infisical.USER_AGENT.lower()
