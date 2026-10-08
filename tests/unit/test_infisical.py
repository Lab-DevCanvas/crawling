"""Infisical 연동의 순수 로직을 고정한다.

네트워크가 필요한 부분(로그인·조회)은 여기서 다루지 않는다. 대신 **틀렸을 때 실제 사고가 되는
세 가지**를 고정한다 — 값 마스킹 누락(로그 유출), 환경 파일 형식(값 안의 줄바꿈이 뒤를 망가뜨림),
키 비교(빠진 비밀값을 눈감아 줌).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.checks.infisical_parity import DECLARED_ABSENT, expected_keys
from scripts.infisical import (
    _HINTS,
    Credentials,
    env_file_lines,
    explain_failure,
    mask_lines,
    missing_keys,
)


def test_credentials_need_all_three():
    """하나라도 비면 꺼진 것으로 본다 — 반쯤 설정된 상태로 호출하면 인증 실패만 늘어난다."""
    assert not Credentials("", "id", "secret").configured
    assert not Credentials("proj", "", "secret").configured
    assert not Credentials("proj", "id", "").configured
    assert Credentials("proj", "id", "secret").configured


def test_every_non_empty_value_is_masked():
    lines = mask_lines({"A": "alpha", "B": "beta"})
    assert lines == ["::add-mask::alpha", "::add-mask::beta"]


def test_empty_values_are_not_masked():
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
