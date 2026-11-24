"""
작업대의 표 — 골든셋을 행으로 내놓고, 사람이 고친 셀을 반영한다.

역할/범위: Port를 엮어 표가 쓸 값으로 만든다. 편집 규칙과 행의 모양은
`src/core/services/evaluation/golden_grid.py`가, 질문의 전이 규칙은 같은 폴더 `questions.py`가
소유한다. **여기서 지표를 계산하지 않는다** — 지표가 화면과 회차 두 곳에서 계산되면 숫자가
어긋나기 시작한다(`workbench_service.py`와 같은 판단).

## 왜 기존 작업대 서비스에 더하지 않는가

그쪽은 질문의 수명(쓰기·올리기·버리기)과 판정을 조정한다. 표는 **이미 있는 것을 고치는** 일이고
입력이 다르다(셀 하나). 한 서비스에 넣으면 전이 규칙을 쓰는 메서드와 쓰지 않는 메서드가 섞여,
읽는 사람이 어느 쪽이 규칙을 거치는지 매번 가려야 한다.

## 시각을 주입받는다

`now`를 인자로 받는 이유는 기존 작업대 서비스와 같다 — 여기서 시계를 읽으면 같은 입력에 같은
출력을 내지 않아, 확인 시각을 고정하는 시험이 시계에 걸린다.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from src.core.ports.evaluation_labels import ItemLabelRepositoryPort
from src.core.ports.golden_authoring import QuestionRepositoryPort
from src.core.ports.spreadsheet import SpreadsheetPort
from src.core.services.evaluation.golden_grid import (
    LABEL_SHEET,
    QUESTION_SHEET,
    GridEditError,
    LabelRowView,
    QuestionRowView,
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
from src.core.types.golden import Question


class RowMissing(GridEditError):
    """고치려는 행이 저장소에 없다.

    조용히 넘기지 않는 이유: 화면은 저장됐다고 보여 주는데 값은 그대로인 상태가 된다 —
    사람이 같은 일을 다시 하지 않을 만큼만 그럴듯하게 틀린다.
    """


class WorkbenchGridService:
    def __init__(
        self,
        questions: QuestionRepositoryPort,
        labels: ItemLabelRepositoryPort,
        *,
        spreadsheet: SpreadsheetPort | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._questions = questions
        self._labels = labels
        #: 엑셀로 바꾸는 구현. 없으면 내보내기·되읽기가 **거절한다** — 조용히 빈 파일을
        #: 돌려주면 사람이 받아 열고 "골든셋이 비었다"로 읽는다.
        self._spreadsheet = spreadsheet
        self._now = now

    def questions_grid(self) -> tuple[QuestionRowView, ...]:
        """질문 표. 폐기된 질문도 보인다.

        보이는 이유: 폐기는 지표에서 빠지는 것이고 **없어지는 것이 아니다.** 표에서 숨기면
        사람이 같은 질문을 다시 쓰고, 그러면 폐기한 이유가 되풀이된다.
        """
        return question_rows(
            tuple(self._questions.list_by_status()),
            tuple(self._labels.list_all()),
        )

    def labels_grid(self, *, question_id: str = "") -> tuple[LabelRowView, ...]:
        """라벨 표. 질문을 주면 그 질문의 것만."""
        records = (
            self._labels.list_for_question(question_id) if question_id else self._labels.list_all()
        )
        return label_rows(tuple(records))

    def edit_question(
        self,
        question_id: str,
        changes: dict[str, object],
        *,
        by: str,
    ) -> QuestionRowView:
        """질문 행 하나를 고친다. 고친 사람을 **확인한 사람으로** 적는다."""
        question = self._require(question_id)
        edited = apply_question_edit(question, changes, by=by, now=self._now())
        self._questions.replace(edited.question)
        return self._row(edited.question)

    def confirm_question(self, question_id: str, *, by: str) -> QuestionRowView:
        """고칠 것이 없다 — 보았다는 사실만 적는다."""
        question = self._require(question_id)
        seen = confirm(question, by=by, now=self._now())
        self._questions.replace(seen)
        return self._row(seen)

    def edit_label(
        self,
        question_id: str,
        item_id: str,
        changes: dict[str, object],
        *,
        by: str,
    ) -> LabelRowView:
        """라벨 행 하나를 고친다.

        고치면 출처가 `human`이 되어 **다음 생성 회차가 덮지 않는다** — 덮으면 사람이 한 일이
        사라지고 같은 행을 또 고치게 된다.
        """
        found = next(
            (
                record
                for record in self._labels.list_for_question(question_id)
                if record.item_id == item_id
            ),
            None,
        )
        if found is None:
            raise RowMissing(f"라벨이 없다: {question_id} / {item_id}")
        edited = apply_label_edit(found, changes, by=by, now=self._now())
        self._labels.upsert(edited)
        return label_rows((edited,))[0]

    def _require(self, question_id: str) -> Question:
        found = self._questions.get(question_id)
        if found is None:
            raise RowMissing(f"질문이 없다: {question_id}")
        return found

    def _row(self, question: Question) -> QuestionRowView:
        """고친 질문 하나를 행으로. 라벨 수를 다시 세어 담는다 — 화면이 그 수로 진도를 보인다."""
        return question_rows(
            (question,), tuple(self._labels.list_for_question(question.question_id))
        )[0]

    # --- 엑셀 ---------------------------------------------------------------

    def export(self) -> bytes:
        """질문과 라벨을 **두 장**으로 담은 엑셀 파일.

        한 장에 섞지 않는 이유는 Port의 머리말에 있다 — 열이 다르면 빈 칸이 절반이고 사람이
        어느 열이 어느 행의 것인지 매번 가려야 한다.
        """
        sheets = {
            QUESTION_SHEET: question_sheet(self.questions_grid()),
            LABEL_SHEET: label_sheet(self.labels_grid()),
        }
        return self._sheets().write(sheets)

    def import_questions(self, data: bytes, *, by: str) -> int:
        """사람이 고친 엑셀을 되읽어 질문에 반영한다. 고친 행 수를 돌려준다.

        **바뀌지 않은 행도 확인으로 적는다.** 그 행을 내보내고 다시 올린 사람은 그것을 **본
        사람**이고, 그 사실이 진도의 분자다. 바뀐 것만 세면 "전부 맞아서 고칠 것이 없었던" 날의
        확인이 0으로 남는다.
        """
        check_import_size(len(data))
        rows = self._sheets().read(data, sheet=QUESTION_SHEET)
        check_import_size(len(data), rows=len(rows))
        applied = 0
        for row in rows:
            question_id, changes = question_changes(row)
            self.edit_question(question_id, changes, by=by)
            applied += 1
        return applied

    def import_labels(self, data: bytes, *, by: str) -> int:
        """사람이 고친 엑셀을 되읽어 라벨에 반영한다."""
        check_import_size(len(data))
        rows = self._sheets().read(data, sheet=LABEL_SHEET)
        check_import_size(len(data), rows=len(rows))
        applied = 0
        for row in rows:
            question_id, item_id, changes = label_changes(row)
            self.edit_label(question_id, item_id, changes, by=by)
            applied += 1
        return applied

    def _sheets(self) -> SpreadsheetPort:
        if self._spreadsheet is None:
            raise GridEditError("엑셀 구현이 끼워지지 않았다 — 내보내기·되읽기를 할 수 없다")
        return self._spreadsheet
