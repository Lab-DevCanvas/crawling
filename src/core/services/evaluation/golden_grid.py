"""
골든셋을 **표로 보고 고치는** 규칙 — 순수 로직.

역할/범위: 질문과 라벨을 표의 행으로 만들고, 사람이 셀을 고친 것을 값으로 바꾼다. 저장소도
HTTP도 모른다. 질문의 전이 규칙은 같은 폴더 `questions.py`, 라벨의 모양은
`src/core/types/evaluation_label.py`가 소유한다.

## 왜 표인가

생성 파이프라인의 목적은 **전수 확인이 불가능한 규모**를 다루는 것이다. 그러면 사람이 할 일은
적합 여부를 처음부터 매기는 것이 아니라 **틀린 행을 보고 고치는 것**이고, 그 일에 맞는 모양은
카드가 아니라 표다 — 행이 수백 개일 때 카드로는 비교가 되지 않는다.

그래서 필요한 열은 "적합 여부"가 아니라 **"사람이 이 행을 보았는가"**다. 고칠 것이 없으면
확인으로 끝나고, 있으면 그 행을 고친다. 고치는 것 자체가 판정이다.

## 고치면 확인한 것으로 센다

셀을 고친 사람은 그 행을 **본 사람**이다. 그래서 수정과 확인을 따로 누르게 하지 않는다 — 따로
두면 고치고 확인을 누르지 않은 행이 "아직 아무도 안 봤다"로 남고, 그 수가 진도를 거짓으로
말한다.

## 문구를 고치는 일의 대가를 막지 않고 적는다

승급 규칙을 걷어냈으므로 문구도 고칠 수 있다. 다만 문구가 바뀌면 **그 질문에 매긴 판정의 뜻이
함께 바뀐다** — 막지 않고, 바뀐 사실을 행에 남겨 나중에 그 판정을 의심할 근거를 둔다. 막는
쪽을 고르지 않은 이유는 규칙을 걷어낸 결정과 모순되기 때문이다.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Literal

from src.core.types.evaluation_label import ItemLabelRecord
from src.core.types.golden import Answerability, Question
from src.shared.errors.base import ValidationError

#: 표에서 고칠 수 있는 질문의 열. 여기 없는 이름으로 온 수정은 거절한다 — 조용히 무시하면
#: 화면은 저장됐다고 보여 주는데 값은 그대로인 상태가 된다.
EDITABLE_QUESTION_FIELDS = ("text", "intent", "gating", "expects_empty", "answerability")

#: 라벨에서 고칠 수 있는 열.
EDITABLE_LABEL_FIELDS = ("purpose_match", "eligibility", "reason")

_ANSWERABILITY: tuple[Answerability, ...] = ("answerable", "partial", "unanswerable")
_PURPOSE = ("match", "mismatch", "unknown")
_ELIGIBILITY = ("met", "unmet", "unknown")


class GridEditError(ValidationError):
    """고칠 수 없는 값이다. 메시지는 사람이 화면에서 바로 고칠 수 있을 만큼 구체적이어야 한다."""

    code = "EVALUATION_GRID_EDIT"


@dataclass(frozen=True)
class QuestionRowView:
    """표의 질문 행 하나."""

    question_id: str
    text: str
    intent: str
    profile_id: str
    answerability: str
    gating: bool
    expects_empty: bool
    origin: str
    #: 사람이 이 행을 보았는가. 이름이 있으면 본 것이다.
    verified_by: str
    #: 이 질문이 요구하는 필수 근거·사실의 수. 지표의 **분모**라서 표에 보인다 — 0이면 그
    #: 질문은 포함률·정답률 지표의 표본에서 빠지고, 그 사실이 보이지 않으면 사람이 "왜 저
    #: 지표의 표본이 적은가"를 알 수 없다.
    required_evidence: int
    required_facts: int
    #: 이 질문에 붙은 라벨 수와 그중 사람이 본 수.
    labels: int
    labels_verified: int


@dataclass(frozen=True)
class LabelRowView:
    """표의 라벨 행 하나 — 질문 하나 × 공고 하나."""

    question_id: str
    item_id: str
    purpose_match: str
    eligibility: str
    reason: str
    #: 판정을 뒷받침하는 원문 구절. 사람이 그 구절만 보고도 판정이 맞는지 가릴 수 있다.
    quotes: tuple[str, ...]
    missing_in_source: tuple[str, ...]
    missing_in_profile: tuple[str, ...]
    origin: str
    verified_by: str


def question_rows(
    questions: tuple[Question, ...],
    labels: tuple[ItemLabelRecord, ...],
) -> tuple[QuestionRowView, ...]:
    """질문을 표의 행으로. 라벨 수를 함께 센다.

    라벨을 질문별로 세는 이유: 라벨이 0인 질문은 서비스 품질 지표에서 모든 카드가 `미상`으로
    남는다. 그 사실이 표에 보이지 않으면 사람이 "왜 저 질문의 카드가 전부 확인 필요인가"를
    라벨의 부재로 연결하지 못한다.
    """
    counted: dict[str, tuple[int, int]] = {}
    for label in labels:
        total, verified = counted.get(label.question_id, (0, 0))
        counted[label.question_id] = (total + 1, verified + (1 if label.verified_by else 0))
    return tuple(
        QuestionRowView(
            question_id=question.question_id,
            text=question.text,
            intent=question.intent,
            profile_id=question.profile_id or "",
            answerability=question.answerability,
            gating=question.gating,
            expects_empty=question.expects_empty,
            origin=question.origin,
            verified_by=question.verified_by or "",
            required_evidence=len(question.required_evidence),
            required_facts=len(question.required_facts),
            labels=counted.get(question.question_id, (0, 0))[0],
            labels_verified=counted.get(question.question_id, (0, 0))[1],
        )
        for question in questions
    )


def label_rows(labels: tuple[ItemLabelRecord, ...]) -> tuple[LabelRowView, ...]:
    return tuple(
        LabelRowView(
            question_id=label.question_id,
            item_id=label.item_id,
            purpose_match=label.purpose_match,
            eligibility=label.eligibility,
            reason=label.reason,
            quotes=label.quotes,
            missing_in_source=label.missing_in_source,
            missing_in_profile=label.missing_in_profile,
            origin=label.origin,
            verified_by=label.verified_by or "",
        )
        for label in labels
    )


def _text(value: object, *, field: str) -> str:
    text = str(value if value is not None else "").strip()
    if not text:
        raise GridEditError(f"{field}를 비울 수 없다")
    return text


def _choice(value: object, allowed: tuple[str, ...], *, field: str) -> str:
    text = str(value if value is not None else "").strip()
    if text not in allowed:
        raise GridEditError(f"{field}는 {', '.join(allowed)} 중 하나여야 한다 — 받은 값: '{text}'")
    return text


def _flag(value: object, *, field: str) -> bool:
    """체크 칸. 엑셀에서 돌아온 값은 글자일 수 있어 흔한 꼴을 받아들인다.

    모르는 글자를 **거짓으로 떨어뜨리지 않는다** — 떨어뜨리면 엑셀에서 `TRUE`로 적은 행이
    조용히 꺼지고, 그 질문이 관문에서 빠진 것을 아무도 모른다.
    """
    if isinstance(value, bool):
        return value
    text = str(value if value is not None else "").strip().lower()
    if text in ("true", "1", "y", "yes", "예", "o", "on"):
        return True
    if text in ("false", "0", "n", "no", "아니오", "x", "off", ""):
        return False
    raise GridEditError(f"{field}는 예/아니오여야 한다 — 받은 값: '{value}'")


@dataclass(frozen=True)
class QuestionEdit:
    """사람이 질문 행에 한 수정."""

    question: Question
    #: 문구가 바뀌었는가. 바뀌면 그 질문에 매긴 판정의 뜻이 함께 바뀐다.
    text_changed: bool


def apply_question_edit(
    question: Question,
    changes: dict[str, object],
    *,
    by: str,
    now: datetime,
) -> QuestionEdit:
    """표에서 고친 값을 질문에 반영한다.

    고친 사람을 **확인한 사람으로** 적는다(머리말). 이름을 요구하는 이유: 누가 보았는지 모르면
    확인 수가 진도를 말하지 못하고, 같은 행을 두 사람이 다시 보게 된다.

    모르는 열 이름은 거절한다 — 조용히 무시하면 화면은 저장됐다고 보여 주는데 값은 그대로다.
    """
    editor = _text(by, field="확인한 사람의 이름")
    unknown = sorted(set(changes) - set(EDITABLE_QUESTION_FIELDS))
    if unknown:
        raise GridEditError(
            f"고칠 수 없는 열: {', '.join(unknown)} —"
            f" 고칠 수 있는 열: {', '.join(EDITABLE_QUESTION_FIELDS)}"
        )
    values: dict[str, object] = {}
    if "text" in changes:
        values["text"] = _text(changes["text"], field="질문 문구")
    if "intent" in changes:
        values["intent"] = _text(changes["intent"], field="의도")
    if "answerability" in changes:
        values["answerability"] = _choice(
            changes["answerability"], _ANSWERABILITY, field="답변 가능성"
        )
    if "gating" in changes:
        values["gating"] = _flag(changes["gating"], field="관문용")
    if "expects_empty" in changes:
        values["expects_empty"] = _flag(changes["expects_empty"], field="빈 결과가 정답")
    updated = replace(
        question,
        **values,  # type: ignore[arg-type]
        verified_by=editor,
        verified_at=now,
        updated_by=editor,
        updated_at=now,
    )
    return QuestionEdit(
        question=updated,
        text_changed="text" in values and values["text"] != question.text,
    )


def apply_label_edit(
    label: ItemLabelRecord,
    changes: dict[str, object],
    *,
    by: str,
    now: datetime,
) -> ItemLabelRecord:
    """표에서 고친 값을 라벨에 반영한다.

    출처를 `human`으로 바꾼다 — 사람이 고친 라벨을 다음 생성 회차가 덮으면 그 일이 사라지고
    같은 행을 또 고치게 된다. 담는 쪽이 그 표식을 보고 건너뛴다.
    """
    editor = _text(by, field="확인한 사람의 이름")
    unknown = sorted(set(changes) - set(EDITABLE_LABEL_FIELDS))
    if unknown:
        raise GridEditError(
            f"고칠 수 없는 열: {', '.join(unknown)} —"
            f" 고칠 수 있는 열: {', '.join(EDITABLE_LABEL_FIELDS)}"
        )
    values: dict[str, object] = {}
    if "purpose_match" in changes:
        values["purpose_match"] = _choice(changes["purpose_match"], _PURPOSE, field="목적 적합성")
    if "eligibility" in changes:
        values["eligibility"] = _choice(changes["eligibility"], _ELIGIBILITY, field="자격 판정")
    if "reason" in changes:
        # 사유는 비울 수 있다. 사람이 판정만 고치고 사유를 나중에 적는 일이 흔하고, 비우지
        # 못하게 하면 그때 아무 글자나 적게 된다 — 그런 사유는 없는 것보다 나쁘다.
        values["reason"] = str(changes["reason"] or "").strip()
    return replace(
        label,
        **values,  # type: ignore[arg-type]
        origin="human",
        verified_by=editor,
        verified_at=now,
        updated_at=now,
    )


def confirm(
    question: Question,
    *,
    by: str,
    now: datetime,
) -> Question:
    """고칠 것이 없다 — 보았다는 사실만 적는다."""
    editor = _text(by, field="확인한 사람의 이름")
    return replace(question, verified_by=editor, verified_at=now)


Scope = Literal["questions", "labels"]


# --- 엑셀로 내보내고 되읽기 ------------------------------------------------------
#
# **열 이름이 이 모듈에 있는 이유**: 내보내는 쪽과 되읽는 쪽이 각자 적으면 조용히 어긋나고,
# 어긋남은 "업로드했는데 아무것도 안 바뀌었다"로 나타난다. 파일을 바이트로 바꾸는 일만 구현이
# 맡는다(`src/core/ports/spreadsheet.py`).

#: 되읽을 파일의 크기 상한(바이트)과 행 상한.
#:
#: **인증이 없는 입구이기 때문이다.** 작업대는 주소를 아는 누구나 쓸 수 있고, 운영 API와 같은
#: 기계에서 돈다(RAM 2GB). 상한이 없으면 큰 파일 하나가 그 기계의 메모리를 먹고 **운영 조회까지
#: 멈춘다** — 이 저장소에는 수집이 호스트를 멈춘 사고 기록이 이미 있다.
#:
#: 행 상한을 따로 두는 이유: 파일은 작아도 행이 수만 개면 되읽기가 행마다 저장소에 쓴다. 그
#: 쓰기가 무료 클러스터의 월 상한을 한 번에 깎는다.
MAX_IMPORT_BYTES = 8 * 1024 * 1024
MAX_IMPORT_ROWS = 2000


def check_import_size(size: int, *, rows: int | None = None) -> None:
    """되읽을 파일이 상한 안인지 본다. 넘으면 **받기 전에** 거절한다.

    받고 나서 거절하면 이미 메모리에 올라온 뒤이고, 그때 거절은 보호가 되지 않는다.
    """
    if size > MAX_IMPORT_BYTES:
        raise GridEditError(
            f"파일이 너무 크다({size:,}바이트) — 상한은 {MAX_IMPORT_BYTES:,}바이트다."
            " 인증이 없는 입구라 큰 파일 하나가 운영 조회까지 멈출 수 있다"
        )
    if rows is not None and rows > MAX_IMPORT_ROWS:
        raise GridEditError(
            f"행이 너무 많다({rows:,}개) — 상한은 {MAX_IMPORT_ROWS:,}개다."
            " 되읽기가 행마다 저장소에 쓰므로 무료 한도를 한 번에 깎는다"
        )


#: 질문 장의 이름. 되읽을 때 이 이름으로 찾는다.
QUESTION_SHEET = "질문"
LABEL_SHEET = "라벨"

#: 행을 가리키는 열. **고칠 수 없다** — 고치면 어느 행의 수정인지 알 수 없다.
QUESTION_KEY = "질문 식별자"
LABEL_KEYS = (QUESTION_KEY, "공고 식별자")

#: 엑셀의 열 이름 ↔ 고칠 수 있는 값의 이름. 사람이 읽는 이름을 쓰는 이유: 식별자를 그대로
#: 열 이름으로 쓰면 사람이 무엇을 고치는지 모른다.
QUESTION_COLUMNS: dict[str, str] = {
    "질문 문구": "text",
    "의도": "intent",
    "답변 가능성": "answerability",
    "관문용": "gating",
    "빈 결과가 정답": "expects_empty",
}
LABEL_COLUMNS: dict[str, str] = {
    "목적 적합성": "purpose_match",
    "자격 판정": "eligibility",
    "사유": "reason",
}


def question_sheet(rows: tuple[QuestionRowView, ...]) -> list[dict[str, object]]:
    """질문 표를 엑셀 장의 행으로.

    읽기 전용 열(프로필·출처·분모 수·라벨 수)도 함께 싣는다. 고칠 수 없는 값을 보여 주는
    이유: 그 수가 **왜 이 질문의 지표 표본이 적은지**를 말한다 — 필수 근거가 0이면 그 질문은
    포함률 지표에서 빠지고, 그 사실이 보이지 않으면 사람이 표본 수를 품질로 읽는다.
    """
    return [
        {
            QUESTION_KEY: row.question_id,
            "질문 문구": row.text,
            "의도": row.intent,
            "답변 가능성": row.answerability,
            "관문용": row.gating,
            "빈 결과가 정답": row.expects_empty,
            "프로필": row.profile_id,
            "출처": row.origin,
            "사람 확인": row.verified_by,
            "필수 근거 수": row.required_evidence,
            "필수 사실 수": row.required_facts,
            "라벨 수": row.labels,
            "확인된 라벨 수": row.labels_verified,
        }
        for row in rows
    ]


def label_sheet(rows: tuple[LabelRowView, ...]) -> list[dict[str, object]]:
    """라벨 표를 엑셀 장의 행으로."""
    return [
        {
            QUESTION_KEY: row.question_id,
            "공고 식별자": row.item_id,
            "목적 적합성": row.purpose_match,
            "자격 판정": row.eligibility,
            "사유": row.reason,
            "원문 인용": list(row.quotes),
            "원문 정보 부족": list(row.missing_in_source),
            "프로필 정보 부족": list(row.missing_in_profile),
            "출처": row.origin,
            "사람 확인": row.verified_by,
        }
        for row in rows
    ]


def question_changes(row: dict[str, str]) -> tuple[str, dict[str, object]]:
    """엑셀에서 돌아온 행 하나를 (질문 식별자, 고칠 값)으로.

    **읽기 전용 열은 조용히 버린다.** 거절하지 않는 이유: 내보낸 파일에는 그 열이 있으므로
    되읽을 때마다 거절하면 왕복 자체가 불가능하다. 반대로 **모르는 열 이름은 버리지 않고**
    아래 편집 규칙이 거절한다 — 사람이 열 이름을 잘못 적은 것은 알려야 한다.
    """
    key = str(row.get(QUESTION_KEY, "")).strip()
    if not key:
        raise GridEditError(f"'{QUESTION_KEY}' 칸이 비어 있는 행이 있다 — 어느 행인지 알 수 없다")
    changes: dict[str, object] = {}
    for column, field in QUESTION_COLUMNS.items():
        if column in row:
            changes[field] = row[column]
    return key, changes


def label_changes(row: dict[str, str]) -> tuple[str, str, dict[str, object]]:
    """엑셀에서 돌아온 라벨 행 하나를 (질문, 공고, 고칠 값)으로."""
    keys = [str(row.get(name, "")).strip() for name in LABEL_KEYS]
    if not all(keys):
        raise GridEditError(
            f"{' 또는 '.join(LABEL_KEYS)} 칸이 비어 있는 행이 있다 — 어느 행인지 알 수 없다"
        )
    changes: dict[str, object] = {}
    for column, field in LABEL_COLUMNS.items():
        if column in row:
            changes[field] = row[column]
    return keys[0], keys[1], changes
