"""골든셋 표의 계약 — 보고 고치는 규칙, 엑셀 왕복, 상한.

이 파일이 고정하는 것 다섯이다.

- **고치면 확인한 것으로 센다.** 수정과 확인을 따로 누르게 하면 고치고 확인을 누르지 않은 행이
  "아직 아무도 안 봤다"로 남고, 그 수가 진도를 거짓으로 말한다.
- **사람이 고친 라벨은 출처가 사람이 된다.** 다음 생성 회차가 덮으면 사람이 한 일이 사라진다.
- **모르는 열과 허용 밖의 값을 거절한다.** 조용히 무시하면 화면은 저장됐다고 보여 주는데 값은
  그대로다.
- **엑셀을 왕복한다.** 내보낸 열 이름으로 되읽는다 — 양쪽이 각자 적으면 "업로드했는데 아무것도
  안 바뀌었다"가 된다.
- **상한이 있다.** 인증이 없는 입구라 큰 파일 하나가 같은 기계의 운영 조회까지 멈출 수 있다.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from src.core.services.evaluation.golden_grid import (
    LABEL_SHEET,
    MAX_IMPORT_BYTES,
    MAX_IMPORT_ROWS,
    QUESTION_SHEET,
    GridEditError,
    apply_label_edit,
    apply_question_edit,
    check_import_size,
    confirm,
    label_changes,
    label_rows,
    label_sheet,
    question_changes,
    question_rows,
    question_sheet,
)
from src.core.types.evaluation_label import ItemLabelRecord
from src.core.types.golden import Question, RequiredEvidence, RequiredFact
from src.infra.spreadsheet_openpyxl import OpenpyxlSpreadsheet, SheetMissing

NOW = datetime(2026, 11, 25, 9, 0, tzinfo=UTC)


def _question(**overrides: object) -> Question:
    base: dict[str, object] = {
        "question_id": "common:fit-me:alpha",
        "text": "나에게 맞는 정보 찾아줘",
        "intent": "프로필이 닿는지 본다",
        "author": "생성 파이프라인",
        "status": "approved",
        "origin": "machine",
        "profile_id": "alpha",
        "required_evidence": (
            RequiredEvidence(evidence_id="e1", item_id="bokjiro:B1", quote="만 19~34세"),
        ),
        "required_facts": (RequiredFact(fact_id="f1", description="금액", expected="20만원"),),
    }
    base.update(overrides)
    return Question(**base)  # type: ignore[arg-type]


def _label(**overrides: object) -> ItemLabelRecord:
    base: dict[str, object] = {
        "question_id": "common:fit-me:alpha",
        "item_id": "bokjiro:B1",
        "purpose_match": "match",
        "eligibility": "unknown",
        "reason": "주거 지원이다",
        "quotes": ("만 19~34세",),
    }
    base.update(overrides)
    return ItemLabelRecord(**base)  # type: ignore[arg-type]


# --- 행 구성 ------------------------------------------------------------------


def test_a_question_row_shows_the_denominators():
    """0이면 그 질문은 포함률·정답률 지표의 표본에서 빠진다 — 보이지 않으면 사람이 표본 수를
    품질로 읽는다."""
    row = question_rows((_question(),), ())[0]

    assert row.required_evidence == 1
    assert row.required_facts == 1


def test_a_question_row_counts_its_labels():
    """라벨이 0인 질문은 서비스 품질 지표에서 모든 카드가 미상으로 남는다."""
    labels = (_label(), _label(item_id="bokjiro:B2", verified_by="현일"))

    row = question_rows((_question(),), labels)[0]

    assert row.labels == 2
    assert row.labels_verified == 1


def test_a_question_with_no_labels_reads_zero():
    row = question_rows((_question(),), ())[0]

    assert (row.labels, row.labels_verified) == (0, 0)


def test_a_label_row_carries_the_quotes_people_read():
    """사람이 그 구절만 보고도 판정이 맞는지 가릴 수 있어야 한다."""
    row = label_rows((_label(),))[0]

    assert row.quotes == ("만 19~34세",)


# --- 고치기 -------------------------------------------------------------------


def test_editing_records_the_editor_as_the_person_who_looked():
    """따로 두면 고치고 확인을 누르지 않은 행이 '아직 아무도 안 봤다'로 남는다."""
    edit = apply_question_edit(_question(), {"intent": "고친 의도"}, by="현일", now=NOW)

    assert edit.question.intent == "고친 의도"
    assert edit.question.verified_by == "현일"
    assert edit.question.verified_at == NOW


def test_editing_without_a_name_is_refused():
    """누가 보았는지 모르면 확인 수가 진도를 말하지 못한다."""
    with pytest.raises(GridEditError, match="이름"):
        apply_question_edit(_question(), {"intent": "x"}, by="   ", now=NOW)


def test_a_text_change_is_reported_so_its_cost_is_visible():
    """문구가 바뀌면 그 질문에 매긴 판정의 뜻이 함께 바뀐다 — 막지 않고 적는다."""
    edit = apply_question_edit(_question(), {"text": "다른 질문"}, by="현일", now=NOW)

    assert edit.text_changed is True


def test_an_unchanged_text_is_not_reported_as_a_change():
    edit = apply_question_edit(_question(), {"text": "나에게 맞는 정보 찾아줘"}, by="현일", now=NOW)

    assert edit.text_changed is False


def test_an_unknown_column_is_refused():
    """조용히 무시하면 화면은 저장됐다고 보여 주는데 값은 그대로다."""
    with pytest.raises(GridEditError, match="고칠 수 없는 열"):
        apply_question_edit(_question(), {"question_id": "다른값"}, by="현일", now=NOW)


def test_an_empty_text_is_refused():
    with pytest.raises(GridEditError, match="비울 수 없다"):
        apply_question_edit(_question(), {"text": "   "}, by="현일", now=NOW)


def test_a_value_outside_the_allowed_set_is_refused():
    with pytest.raises(GridEditError, match="답변 가능성"):
        apply_question_edit(_question(), {"answerability": "아마도"}, by="현일", now=NOW)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("TRUE", True),
        ("true", True),
        ("1", True),
        ("예", True),
        ("FALSE", False),
        ("0", False),
        ("", False),
    ],
)
def test_check_cells_accept_the_shapes_excel_returns(raw, expected):
    """엑셀에서 돌아온 값은 글자다 — 모르는 글자를 거짓으로 떨어뜨리면 TRUE로 적은 행이
    조용히 꺼지고, 그 질문이 관문에서 빠진 것을 아무도 모른다."""
    edit = apply_question_edit(_question(), {"gating": raw}, by="현일", now=NOW)

    assert edit.question.gating is expected


def test_an_unrecognised_check_value_is_refused_rather_than_silently_false():
    with pytest.raises(GridEditError, match="예/아니오"):
        apply_question_edit(_question(), {"gating": "아마"}, by="현일", now=NOW)


def test_confirming_records_only_that_it_was_seen():
    """고칠 것이 없으면 확인으로 끝난다."""
    seen = confirm(_question(), by="현일", now=NOW)

    assert seen.verified_by == "현일"
    assert seen.intent == _question().intent


def test_editing_a_label_makes_it_human_owned():
    """다음 생성 회차가 덮으면 사람이 한 일이 사라지고 같은 행을 또 고치게 된다."""
    edited = apply_label_edit(_label(), {"eligibility": "met"}, by="현일", now=NOW)

    assert edited.eligibility == "met"
    assert edited.origin == "human"
    assert edited.verified_by == "현일"
    assert edited.is_human_owned() is True


def test_a_label_reason_may_be_emptied():
    """비우지 못하게 하면 사람이 아무 글자나 적게 되고, 그런 사유는 없는 것보다 나쁘다."""
    edited = apply_label_edit(_label(), {"reason": "  "}, by="현일", now=NOW)

    assert edited.reason == ""


def test_an_unknown_label_column_is_refused():
    with pytest.raises(GridEditError, match="고칠 수 없는 열"):
        apply_label_edit(_label(), {"quotes": ["지어낸 구절"]}, by="현일", now=NOW)


# --- 엑셀 왕복 ----------------------------------------------------------------


def test_the_workbook_round_trips_through_the_column_names():
    """양쪽이 각자 적으면 '업로드했는데 아무것도 안 바뀌었다'가 된다."""
    sheets = {
        QUESTION_SHEET: question_sheet(question_rows((_question(),), (_label(),))),
        LABEL_SHEET: label_sheet(label_rows((_label(),))),
    }
    excel = OpenpyxlSpreadsheet()

    data = excel.write(sheets)
    back = excel.read(data, sheet=QUESTION_SHEET)

    question_id, changes = question_changes(back[0])
    assert question_id == "common:fit-me:alpha"
    assert changes["text"] == "나에게 맞는 정보 찾아줘"
    assert changes["gating"] == "TRUE"


def test_the_label_sheet_round_trips():
    excel = OpenpyxlSpreadsheet()
    data = excel.write({LABEL_SHEET: label_sheet(label_rows((_label(),)))})

    back = excel.read(data, sheet=LABEL_SHEET)
    question_id, item_id, changes = label_changes(back[0])

    assert (question_id, item_id) == ("common:fit-me:alpha", "bokjiro:B1")
    assert changes["purpose_match"] == "match"


def test_an_edit_made_in_the_workbook_reaches_the_question():
    """엑셀에서 고친 값이 그대로 반영되는 것이 이 체계의 확인 수단이다."""
    excel = OpenpyxlSpreadsheet()
    data = excel.write({QUESTION_SHEET: question_sheet(question_rows((_question(),), ()))})
    rows = excel.read(data, sheet=QUESTION_SHEET)
    rows[0]["관문용"] = "FALSE"

    question_id, changes = question_changes(rows[0])
    edit = apply_question_edit(_question(), changes, by="현일", now=NOW)

    assert question_id == "common:fit-me:alpha"
    assert edit.question.gating is False


def test_read_only_columns_do_not_break_the_round_trip():
    """내보낸 파일에는 그 열이 있으므로, 거절하면 왕복 자체가 불가능하다."""
    excel = OpenpyxlSpreadsheet()
    data = excel.write({QUESTION_SHEET: question_sheet(question_rows((_question(),), ()))})

    _question_id, changes = question_changes(excel.read(data, sheet=QUESTION_SHEET)[0])

    assert "profile_id" not in changes
    assert "required_evidence" not in changes


def test_a_row_without_a_key_is_refused():
    """어느 행의 수정인지 알 수 없다."""
    with pytest.raises(GridEditError, match="비어 있는 행"):
        question_changes({"질문 문구": "문구만 있다"})


def test_a_missing_sheet_is_refused_rather_than_read_as_empty():
    """조용히 빈 목록을 돌려주면 '아무것도 안 바뀌었다'로 보이는데 사람은 올렸다고 믿는다."""
    excel = OpenpyxlSpreadsheet()
    data = excel.write({QUESTION_SHEET: question_sheet(question_rows((_question(),), ()))})

    with pytest.raises(SheetMissing, match=LABEL_SHEET):
        excel.read(data, sheet=LABEL_SHEET)


def test_blank_rows_left_by_excel_are_skipped():
    """사람이 지운 행을 '모든 열을 비우라는 수정'으로 읽으면 행 하나가 지워진 것처럼 보인다."""
    excel = OpenpyxlSpreadsheet()
    data = excel.write(
        {
            QUESTION_SHEET: [
                {"질문 식별자": "q1", "질문 문구": "가"},
                {"질문 식별자": "", "질문 문구": ""},
            ]
        }
    )

    assert len(excel.read(data, sheet=QUESTION_SHEET)) == 1


def test_quotes_are_joined_by_newlines_not_commas():
    """인용 구절에 쉼표가 들어 있고, 쉼표로 이으면 되읽을 때 한 구절이 둘로 갈린다."""
    excel = OpenpyxlSpreadsheet()
    rows = label_sheet(label_rows((_label(quotes=("가, 나", "다")),)))

    back = excel.read(excel.write({LABEL_SHEET: rows}), sheet=LABEL_SHEET)

    assert back[0]["원문 인용"] == "가, 나\n다"


# --- 상한 ---------------------------------------------------------------------


def test_an_oversized_file_is_refused():
    """인증이 없는 입구라 큰 파일 하나가 같은 기계의 운영 조회까지 멈출 수 있다."""
    with pytest.raises(GridEditError, match="너무 크다"):
        check_import_size(MAX_IMPORT_BYTES + 1)


def test_too_many_rows_are_refused():
    """되읽기가 행마다 저장소에 쓰므로 무료 한도를 한 번에 깎는다."""
    with pytest.raises(GridEditError, match="너무 많다"):
        check_import_size(1, rows=MAX_IMPORT_ROWS + 1)


def test_a_file_inside_the_caps_passes():
    check_import_size(MAX_IMPORT_BYTES, rows=MAX_IMPORT_ROWS)
