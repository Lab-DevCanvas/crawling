"""골든셋 표 서비스의 계약 — 저장소를 거친 왕복.

이 파일이 고정하는 것 넷이다.

- **없는 행을 고치려 하면 말한다.** 조용히 넘기면 화면은 저장됐다고 보여 주는데 값은 그대로다 —
  사람이 같은 일을 다시 하지 않을 만큼만 그럴듯하게 틀린다.
- **엑셀을 내보내고 되읽으면 같은 값이 돌아온다.** 양쪽이 각자 열 이름을 적으면 "업로드했는데
  아무것도 안 바뀌었다"가 된다.
- **되읽기는 바뀌지 않은 행도 확인으로 적는다.** 그 행을 내보내고 다시 올린 사람은 본 사람이다.
- **엑셀 구현이 없으면 거절한다.** 조용히 빈 파일을 돌려주면 사람이 받아 열고 "골든셋이
  비었다"로 읽는다.
"""

from __future__ import annotations

from datetime import UTC, datetime

import mongomock
import pytest

from src.api.services.workbench_grid_service import RowMissing, WorkbenchGridService
from src.core.services.evaluation.golden_grid import GridEditError
from src.core.types.evaluation_label import ItemLabelRecord
from src.core.types.golden import Question, RequiredFact
from src.infra.repositories.golden_authoring_repository import QuestionRepository
from src.infra.repositories.item_label_repository import ItemLabelRepository
from src.infra.spreadsheet_openpyxl import OpenpyxlSpreadsheet

NOW = datetime(2026, 11, 25, 9, 0, tzinfo=UTC)
QUESTION_ID = "common:fit-me:alpha"


def _question(**overrides: object) -> Question:
    base: dict[str, object] = {
        "question_id": QUESTION_ID,
        "text": "나에게 맞는 정보 찾아줘",
        "intent": "프로필이 닿는지 본다",
        "author": "생성 파이프라인",
        "status": "approved",
        "origin": "machine",
        "profile_id": "alpha",
        "required_facts": (RequiredFact(fact_id="f1", description="금액", expected="20만원"),),
    }
    base.update(overrides)
    return Question(**base)  # type: ignore[arg-type]


@pytest.fixture
def service():
    database = mongomock.MongoClient()["grid_service_test"]
    questions = QuestionRepository(database)
    labels = ItemLabelRepository(database)
    questions.add(_question())
    labels.upsert(
        ItemLabelRecord(
            question_id=QUESTION_ID,
            item_id="bokjiro:B1",
            purpose_match="match",
            eligibility="unknown",
            reason="주거 지원이다",
            quotes=("만 19~34세",),
        )
    )
    return WorkbenchGridService(
        questions, labels, spreadsheet=OpenpyxlSpreadsheet(), now=lambda: NOW
    )


# --- 보기 ---------------------------------------------------------------------


def test_the_question_grid_counts_labels(service):
    row = service.questions_grid()[0]

    assert row.labels == 1
    assert row.labels_verified == 0
    assert row.required_facts == 1


def test_the_label_grid_can_be_narrowed_to_one_question(service):
    assert len(service.labels_grid(question_id=QUESTION_ID)) == 1
    assert service.labels_grid(question_id="없는질문") == ()


# --- 고치기 -------------------------------------------------------------------


def test_editing_a_cell_records_the_editor_as_the_person_who_looked(service):
    row = service.edit_question(QUESTION_ID, {"intent": "고친 의도"}, by="현일")

    assert row.intent == "고친 의도"
    assert row.verified_by == "현일"


def test_the_edit_survives_a_reread(service):
    """화면이 저장됐다고 보여 주는데 값이 그대로인 상태를 막는다."""
    service.edit_question(QUESTION_ID, {"intent": "고친 의도"}, by="현일")

    assert service.questions_grid()[0].intent == "고친 의도"


def test_confirming_leaves_the_values_alone(service):
    row = service.confirm_question(QUESTION_ID, by="현일")

    assert row.verified_by == "현일"
    assert row.intent == "프로필이 닿는지 본다"


def test_editing_a_missing_question_says_so(service):
    with pytest.raises(RowMissing, match="질문이 없다"):
        service.edit_question("없는질문", {"intent": "x"}, by="현일")


def test_editing_a_missing_label_says_so(service):
    with pytest.raises(RowMissing, match="라벨이 없다"):
        service.edit_label(QUESTION_ID, "없는공고", {"eligibility": "met"}, by="현일")


def test_editing_a_label_makes_it_human_owned_in_the_store(service):
    """다음 생성 회차가 덮으면 사람이 한 일이 사라진다."""
    service.edit_label(QUESTION_ID, "bokjiro:B1", {"eligibility": "met"}, by="현일")

    row = service.labels_grid(question_id=QUESTION_ID)[0]
    assert row.eligibility == "met"
    assert row.origin == "human"
    assert row.verified_by == "현일"


def test_a_human_label_is_counted_in_the_question_row(service):
    service.edit_label(QUESTION_ID, "bokjiro:B1", {"eligibility": "met"}, by="현일")

    assert service.questions_grid()[0].labels_verified == 1


# --- 엑셀 --------------------------------------------------------------------


def test_the_export_carries_both_sheets(service):
    data = service.export()

    excel = OpenpyxlSpreadsheet()
    assert len(excel.read(data, sheet="질문")) == 1
    assert len(excel.read(data, sheet="라벨")) == 1


def test_an_edit_made_in_the_workbook_reaches_the_store(service):
    """사람이 손에 익은 도구에서 고치고 되올리는 것이 이 체계의 확인 수단이다."""
    excel = OpenpyxlSpreadsheet()
    rows = excel.read(service.export(), sheet="질문")
    rows[0]["의도"] = "엑셀에서 고쳤다"
    rows[0]["관문용"] = "FALSE"

    applied = service.import_questions(excel.write({"질문": rows}), by="현일")

    row = service.questions_grid()[0]
    assert applied == 1
    assert row.intent == "엑셀에서 고쳤다"
    assert row.gating is False
    assert row.verified_by == "현일"


def test_an_unchanged_row_still_counts_as_seen(service):
    """바뀐 것만 세면 '전부 맞아서 고칠 것이 없었던' 날의 확인이 0으로 남는다."""
    applied = service.import_questions(service.export(), by="현일")

    assert applied == 1
    assert service.questions_grid()[0].verified_by == "현일"


def test_a_label_edit_made_in_the_workbook_reaches_the_store(service):
    excel = OpenpyxlSpreadsheet()
    rows = excel.read(service.export(), sheet="라벨")
    rows[0]["자격 판정"] = "met"

    applied = service.import_labels(excel.write({"라벨": rows}), by="현일")

    assert applied == 1
    assert service.labels_grid(question_id=QUESTION_ID)[0].eligibility == "met"


def test_an_oversized_upload_is_refused(service):
    """인증이 없는 입구라 큰 파일 하나가 같은 기계의 운영 조회까지 멈출 수 있다."""
    from src.core.services.evaluation.golden_grid import MAX_IMPORT_BYTES

    with pytest.raises(GridEditError, match="너무 크다"):
        service.import_questions(b"0" * (MAX_IMPORT_BYTES + 1), by="현일")


def test_a_service_without_a_spreadsheet_refuses_rather_than_returning_nothing():
    """조용히 빈 파일을 돌려주면 사람이 받아 열고 '골든셋이 비었다'로 읽는다."""
    database = mongomock.MongoClient()["grid_service_bare"]
    bare = WorkbenchGridService(
        QuestionRepository(database), ItemLabelRepository(database), now=lambda: NOW
    )

    with pytest.raises(GridEditError, match="끼워지지 않았다"):
        bare.export()
