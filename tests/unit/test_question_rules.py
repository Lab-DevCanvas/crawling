"""
질문 수명 규칙의 계약.

이 환경의 목적은 **한 사람의 편견이 모든 지표의 밑바닥이 되는 것을 막는 것**이다. 그래서 이
파일이 고정하는 것은 "쓴 사람이 자기 질문을 올릴 수 없다"와, 그 규칙이 **이름 철자로 우회되지
않는다**는 것이다. 근거는 docs/evaluation-workbench-plan.md 3·4.4절.
"""

from __future__ import annotations

import pytest

from src.core.services.evaluation.questions import (
    QuestionRuleError,
    promotable_by,
    promote,
    retire,
    rewrite,
)
from src.core.types.golden import Question


def _question(**changed) -> Question:
    fields: dict = {
        "question_id": "q-it-newcomer",
        "text": "IT 신입이 지원할 수 있는 공고를 찾아줘",
        "intent": "경력 조건이 없는 공고를 제대로 걸러 내는지 본다",
        "author": "Kim",
    }
    fields.update(changed)
    return Question(**fields)


def test_someone_else_can_promote_a_draft():
    promoted = promote(_question(), by="lee")

    assert promoted.status == "approved"
    assert promoted.promoted_by == "lee"
    assert promoted.updated_by == "lee"


def test_the_author_cannot_promote_their_own_question():
    """쓴 사람이 바로 올릴 수 있으면 혼자 정답집을 만드는 것과 같다."""
    with pytest.raises(QuestionRuleError, match="작성자"):
        promote(_question(author="kim"), by="kim")


@pytest.mark.parametrize("name", ["Kim", "kim ", " KIM", "kIm"])
def test_the_author_rule_is_not_dodged_by_spelling(name: str):
    """이름이 자기 신고라 철자가 갈린다 — 그대로 비교하면 규칙이 우회된다."""
    with pytest.raises(QuestionRuleError, match="작성자"):
        promote(_question(author="Kim"), by=name)


def test_an_approved_question_cannot_be_promoted_again():
    with pytest.raises(QuestionRuleError, match="초안이 아닌"):
        promote(_question(status="approved"), by="lee")


def test_retiring_requires_a_reason():
    """사유가 없으면 석 달 뒤에 왜 버렸는지 되짚을 수 없다."""
    with pytest.raises(QuestionRuleError, match="사유"):
        retire(_question(), by="kim", reason="   ")


def test_a_retired_question_keeps_why_it_was_retired():
    retired = retire(_question(), by="kim", reason="같은 뜻의 질문이 이미 있다")

    assert retired.status == "retired"
    assert retired.retired_reason == "같은 뜻의 질문이 이미 있다"


def test_an_approved_question_cannot_be_rewritten():
    """문구가 바뀌면 그 질문에 매긴 판정의 뜻이 함께 바뀐다 — 고치려면 폐기하고 새로 쓴다."""
    with pytest.raises(QuestionRuleError, match="초안만"):
        rewrite(_question(status="approved"), by="lee", text="다른 질문", intent="다른 의도")


def test_a_draft_can_be_rewritten():
    changed = rewrite(_question(), by="kim", text="고친 질문 ", intent=" 고친 의도")

    assert (changed.text, changed.intent) == ("고친 질문", "고친 의도")
    assert changed.status == "draft"


def test_the_promotion_queue_excludes_my_own_drafts():
    """화면의 '내가 올려 줄 차례' 탭이 이것으로 고른다."""
    mine = _question(author="kim")

    assert promotable_by(mine, viewer="lee") is True
    assert promotable_by(mine, viewer="KIM") is False
    assert promotable_by(_question(status="approved"), viewer="lee") is False


def test_nobody_in_particular_has_nothing_to_promote():
    """첫 화면은 이름을 적기 **전에** 열린다.

    실제로 그렇게 깨졌다: 이름을 적지 않은 채 진행도를 열면 서버가 500을 돌려줬다 — 빈 이름을
    사람으로 세려 했기 때문이다. 판정에서 빈 이름을 거절하는 것은 맞지만(서로 다른 사람의 판정이
    하나로 합쳐진다), "누가 보는가"에서는 거절이 아니라 **거짓**이 맞다.
    """
    draft = _question(status="draft", author="kim")

    assert promotable_by(draft, viewer="") is False
    assert promotable_by(draft, viewer="   ") is False
    assert promotable_by(draft, viewer="lee") is True
