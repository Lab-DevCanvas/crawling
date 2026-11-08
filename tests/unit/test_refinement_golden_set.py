"""
정제 정답집 파서의 계약 — 파일에 남은 쪽.

검색 답변의 질문과 판정은 데이터베이스로 갔고(팀이 원격에서 함께 만들어야 하므로), 정제의
기대값은 파일에 남았다 — 사람이 나눠 적을 대상이 아니라 필드별 정답이고, 코드 변경과 같은
리뷰에서 함께 읽히는 것이 맞기 때문이다.
"""

from __future__ import annotations

import pytest

from src.shared.config.refinement_golden_set import (
    GoldenSetError,
    load_refinement_golden_set,
)


def _write(tmp_path, body: str):
    path = tmp_path / "refinement.toml"
    path.write_text(body, encoding="utf-8")
    return path


def test_a_missing_file_is_not_an_error(tmp_path):
    """아직 표시하지 않은 상태는 정당한 상태다. 얇은 집합은 관문의 표본 크기가 이미 막는다."""
    assert load_refinement_golden_set(tmp_path / "없다.toml") == ()


def test_fields_are_read_as_expected_values(tmp_path):
    path = _write(
        tmp_path,
        """
[[records]]
record_id = "r1"
source = "linkareer"
  [records.fields]
  title = "청년 전세 지원"
  period_end = ""
""",
    )

    [record] = load_refinement_golden_set(path)

    assert record.record_id == "r1"
    assert record.fields["title"] == "청년 전세 지원"
    # 빈 문자열은 "비어 있어야 한다"는 기대값이다 — 판정하지 않는 것과 다르다.
    assert record.fields["period_end"] == ""


def test_a_duplicate_record_id_is_refused(tmp_path):
    """한쪽이 다른 쪽을 가린다 — 정상으로 보이면서 틀린 지표를 내놓는 상태다."""
    path = _write(
        tmp_path,
        """
[[records]]
record_id = "r1"
source = "a"
[[records]]
record_id = "r1"
source = "b"
""",
    )

    with pytest.raises(GoldenSetError):
        load_refinement_golden_set(path)


def test_a_record_without_a_source_is_refused(tmp_path):
    path = _write(tmp_path, '[[records]]\nrecord_id = "r1"\n')

    with pytest.raises(GoldenSetError):
        load_refinement_golden_set(path)
