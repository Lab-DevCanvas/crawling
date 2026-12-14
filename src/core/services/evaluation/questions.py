"""
질문의 수명 규칙 — 누가 무엇을 바꿀 수 있는가.

역할/범위: 값과 값의 전이만 판정한다. 담는 일은 저장소가, 부르는 일은 작업대 서비스가 한다.
저장소에 접근하지 않으므로 데이터베이스 없이 검증된다. 설계는
docs/evaluation-workbench-plan.md 3·4.4절.

## 왜 작성자가 자기 질문을 올리지 못하게 하는가

이 환경의 목적은 **한 사람의 편견이 모든 지표의 밑바닥이 되는 것을 막는 것**이다. 쓴 사람이
바로 올릴 수 있으면 그 목적이 사라진다 — 질문이 곧 기준이고, 기준을 혼자 세우는 것은 혼자
정답집을 만드는 것과 같다. 팀이 작으므로 **두 명을 요구하지 않는다**: 요구하면 진도가 거기서
멈춘다.

## 이름은 자기 신고다

인증이 없으므로 이름은 쓴 사람이 적는 값이다. 그래서 `Kim`과 `kim `이 같은 사람으로 세어져야
한다 — 철자가 갈리면 "작성자가 아닌 한 사람" 규칙이 **우회된다.** 판정 접기에서 쓰는 것과 같은
정규화를 쓴다.

## 폐기한 질문의 판정을 지우지 않는다

지우면 왜 폐기했는지 되짚을 수 없다. 지표에서만 빠진다 — 그래서 폐기는 **사유를 요구**한다.
"""

from __future__ import annotations

import dataclasses

from src.core.services.evaluation.judgements import person
from src.core.types.golden import Question, QuestionStatus
from src.shared.errors.base import ValidationError


class QuestionRuleError(ValidationError):
    """질문에 할 수 없는 일을 요청했다.

    `AppError`를 쓰지 않는 이유: 이것은 도메인 규칙의 거절이고, HTTP 상태로 번역하는 일은 그것을
    부르는 쪽(작업대 서비스)의 몫이다.
    """

    code = "EVALUATION_QUESTION_RULE"


def promote(question: Question, *, by: str) -> Question:
    """초안을 품질로 올린다. **작성자는 자기 질문을 올릴 수 없다**(머리말 참고)."""
    if question.status != "draft":
        raise QuestionRuleError(f"초안이 아닌 질문은 올릴 수 없다(지금 상태: {question.status})")
    if person(by) == person(question.author):
        raise QuestionRuleError("작성자는 자기 질문을 올릴 수 없다 — 다른 사람 한 명이 보고 올린다")
    return _with(question, status="approved", by=by, promoted_by=by)


def retire(question: Question, *, by: str, reason: str) -> Question:
    """질문을 버린다. 사유가 없으면 거절한다 — 없으면 왜 버렸는지 되짚을 수 없다."""
    if question.status == "retired":
        raise QuestionRuleError("이미 폐기된 질문이다")
    if not reason.strip():
        raise QuestionRuleError("폐기 사유를 적어야 한다")
    return _with(question, status="retired", by=by, retired_reason=reason.strip())


def rewrite(question: Question, *, by: str, text: str, intent: str) -> Question:
    """초안의 문구와 의도를 고친다.

    품질로 올라간 뒤에는 고치지 못한다 — 올라간 질문은 이미 정답집의 기준이고, 문구가 바뀌면
    그 질문에 매긴 판정의 뜻이 함께 바뀐다. 고쳐야 하면 폐기하고 새로 쓴다.
    """
    if question.status != "draft":
        raise QuestionRuleError(
            f"초안만 고칠 수 있다(지금 상태: {question.status}) — 올라간 질문은 폐기하고 새로 쓴다"
        )
    if not text.strip() or not intent.strip():
        raise QuestionRuleError("질문 문구와 의도는 비울 수 없다")
    return _with(question, status="draft", by=by, text=text.strip(), intent=intent.strip())


def amend_intent(question: Question, *, by: str, intent: str) -> Question:
    """의도만 고친다. 문구는 건드리지 않으므로 **올라간 질문에도 쓸 수 있다.**

    문구를 막는 이유(판정의 뜻이 함께 바뀐다)는 의도에 해당하지 않는다 — 의도는 "이 질문으로
    무엇을 드러내려 하는가"를 적는 자리이고, 그것이 비거나 자리표시자로 남으면 판정이 갈릴 때
    **질문이 모호한 것인지 판단이 다른 것인지 가릴 수 없다.** 고칠 길을 막으면 그 구별이
    영원히 불가능해지므로, 폐기하고 새로 쓰는 것(= 매긴 판정을 전부 잃는 것) 말고 길을 둔다.
    """
    if question.status == "retired":
        raise QuestionRuleError("폐기된 질문의 의도는 고치지 않는다")
    if not intent.strip():
        raise QuestionRuleError("의도는 비울 수 없다")
    return dataclasses.replace(question, intent=intent.strip(), updated_by=by)


def promotable_by(question: Question, *, viewer: str) -> bool:
    """그 사람이 이 질문을 올릴 수 있는가. 화면이 승급 대기 목록을 고르는 데 쓴다.

    **이름을 적지 않은 사람에게는 올릴 차례가 없다.** 판정에서는 빈 이름이 거절 대상이지만
    (서로 다른 사람의 판정이 하나로 합쳐지므로), 여기서는 거절이 아니라 거짓이다 — 첫 화면은
    이름을 적기 **전에** 열리고, 그때 예외를 던지면 팀원이 가장 먼저 보는 화면이 깨진다.
    """
    if not viewer.strip():
        return False
    return question.status == "draft" and person(viewer) != person(question.author)


def _with(question: Question, *, status: QuestionStatus, by: str, **changed: object) -> Question:
    """바뀐 질문. 시각은 **부르는 쪽이** 넣는다 — 여기서 시계를 읽으면 같은 입력에 같은 출력을
    내지 않아, 전이를 고정하는 시험이 시계에 걸린다."""
    return dataclasses.replace(question, status=status, updated_by=by, **changed)  # type: ignore[arg-type]
