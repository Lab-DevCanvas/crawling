"""바깥으로 나가는 본문에서 무엇이 지워지고 무엇이 남는지."""

import pytest

from src.shared.pii_mask import MASK, mask, mask_text


@pytest.mark.parametrize(
    "name",
    [
        "password",
        "access_token",
        "refreshToken",
        "client-secret",
        "Authorization",
        "api_key",
        "set_cookie",
        "resident_number",
        "phoneNumber",
        "birth_date",
        "email",
    ],
)
def test_a_credential_or_identifying_name_hides_its_value(name):
    assert mask({name: "x", "kept": "x"}) == {name: MASK, "kept": "x"}
    assert mask([{"deep": {name: {"a": 1}}}]) == [{"deep": {name: MASK}}]


@pytest.mark.parametrize("name", ["title", "category", "age_band", "residence_regions", "limit"])
def test_what_analysis_needs_is_kept(name):
    assert mask({name: "값"}) == {name: "값"}


@pytest.mark.parametrize(
    "secret",
    [
        "990101-1234567",
        "9901011234567",
        "010-1234-5678",
        "01012345678",
        "1234-5678-9012-3456",
        "someone@example.com",
    ],
)
def test_an_identifying_shape_inside_a_sentence_is_hidden(secret):
    masked = mask_text(f"저는 {secret} 입니다")
    assert masked == f"저는 {MASK} 입니다"


@pytest.mark.parametrize(
    "text",
    ["2026-12-21 마감", "월 20만원", "공고 0123456789abcdef01234567", "제12회 공모전 1,000만원"],
)
def test_dates_amounts_and_identifiers_are_kept(text):
    assert mask_text(text) == text


def test_the_input_is_not_changed_and_empty_values_stay():
    given = {"token": None, "rows": ({"phone": "1"},), "count": 3, "ok": True}
    assert mask(given) == {"token": None, "rows": [{"phone": MASK}], "count": 3, "ok": True}
    assert given["rows"][0] == {"phone": "1"}


def test_an_endlessly_nested_value_ends():
    value: list = []
    for _ in range(500):
        value = [value]
    assert MASK in str(mask(value))
