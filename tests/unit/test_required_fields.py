"""소스별 필수 필드 선언의 계약.

이 선언이 틀리면 채움률 지표가 **항상 0이거나 항상 1**이 되고, 그 상태는 정상처럼 보고된다.
그래서 모양이 틀린 선언은 읽는 시점에 거절해야 한다. 그리고 선언이 실제 소스 목록과 어긋나는
것은 기계가 봐야 한다 — 소스를 더하고 선언을 빠뜨리면 그 소스의 필수 필드가 **없는 것으로**
취급되어 결함이 보이지 않는다.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.collectors.registry import SOURCE_REGISTRY
from src.shared.config.required_fields import (
    RequiredFieldsDeclarationError,
    load_required_fields,
)


def _write(tmp_path: Path, body: str) -> Path:
    target = tmp_path / "required_fields.toml"
    target.write_text(body, encoding="utf-8")
    return target


def test_a_declaration_loads_with_its_fields_and_posting_time(tmp_path: Path):
    path = _write(
        tmp_path,
        '[sources.alpha]\nrequired = ["title", "detail_url"]\nposted_field = "notice_date"\n'
        '[sources.beta]\nrequired = ["title"]\n',
    )

    declared = load_required_fields(path)

    assert declared["alpha"].required == ("title", "detail_url")
    assert declared["alpha"].posted_field == "notice_date"
    # 게시 시각을 주지 않는 소스는 비워 둔다 — 신선도 지표가 빈 수열을 받아 표본 0으로 끝난다.
    assert declared["beta"].posted_field is None


def test_a_missing_file_is_rejected_rather_than_treated_as_empty(tmp_path: Path):
    """빈 선언으로 넘기면 모든 소스의 필수 필드가 없는 것이 되고, 채움률이 항상 1이 된다."""
    with pytest.raises(RequiredFieldsDeclarationError):
        load_required_fields(tmp_path / "없는파일.toml")


def test_a_declaration_without_any_source_is_rejected(tmp_path: Path):
    with pytest.raises(RequiredFieldsDeclarationError):
        load_required_fields(_write(tmp_path, "[sources]\n"))


def test_an_empty_required_list_is_rejected(tmp_path: Path):
    """빈 목록을 허용하면 그 소스의 채움률이 항상 1이 되고, 지표가 아무것도 말하지 않는다."""
    with pytest.raises(RequiredFieldsDeclarationError):
        load_required_fields(_write(tmp_path, "[sources.alpha]\nrequired = []\n"))


def test_a_non_string_field_name_is_rejected(tmp_path: Path):
    with pytest.raises(RequiredFieldsDeclarationError):
        load_required_fields(_write(tmp_path, "[sources.alpha]\nrequired = [1, 2]\n"))


def test_a_blank_posting_field_is_rejected(tmp_path: Path):
    """주지 않으려면 열을 적지 않는다 — 빈 문자열은 '없다'와 '안 적었다'를 섞는다."""
    with pytest.raises(RequiredFieldsDeclarationError):
        load_required_fields(
            _write(tmp_path, '[sources.alpha]\nrequired = ["title"]\nposted_field = "  "\n')
        )


def test_broken_toml_is_rejected(tmp_path: Path):
    with pytest.raises(RequiredFieldsDeclarationError):
        load_required_fields(_write(tmp_path, "[sources.alpha\n"))


def test_every_registered_source_is_declared():
    """소스를 더하고 선언을 빠뜨리면 그 소스의 필수 필드가 없는 것으로 취급된다.

    선언 파서가 소스 등록처를 import하지 않는 것은 레이어 규칙이므로, 둘이 맞는지는 여기서 본다.
    """
    declared = set(load_required_fields())

    assert declared == set(SOURCE_REGISTRY), (
        f"선언에만 있는 소스: {sorted(declared - set(SOURCE_REGISTRY))}, "
        f"등록에만 있는 소스: {sorted(set(SOURCE_REGISTRY) - declared)}"
    )
