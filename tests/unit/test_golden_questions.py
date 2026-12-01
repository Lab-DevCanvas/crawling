"""질문 선언에서 질문 50건을 만드는 규칙의 계약.

이 파일이 고정하는 것 셋이다.

- **식별자가 결정적이다.** 돌릴 때마다 새로 만들면 같은 질문이 회차마다 다른 항목이 되고,
  어제 매긴 판정이 오늘의 질문에 붙지 않는다.
- **교차를 코드가 만든다.** 선언에 손으로 적으면 프로필을 더할 때 한 줄을 빠뜨리게 되고,
  그 프로필은 공통 질문 하나를 영원히 받지 못하면서 선언은 정상으로 보인다.
- **덮이지 않은 프로필과 빠진 의도를 거절한다.** 둘 다 조용히 넘기면 선언이 정상으로 보이는
  채로 평가가 재지 못하는 자리가 생긴다.
"""

from __future__ import annotations

import pytest

from src.core.services.evaluation.golden_questions import (
    MACHINE_AUTHOR,
    QuestionDeclarationError,
    compose,
    question_id,
)
from src.core.services.evaluation.profiles import load_profiles

_PROFILES = """
[profiles.alpha]
label = "알파"
intent = "무엇을 드러내려는가"

[profiles.beta]
label = "베타"
intent = "무엇을 드러내려는가"
"""

_QUESTIONS = """
[[common]]
id = "fit-me"
text = "나에게 맞는 정보 찾아줘"
intent = "프로필이 닿는지 본다"

[per_profile.alpha]
text = "알파 맞춤 질문"
intent = "명시된 조건을 적용하는지 본다"

[per_profile.beta]
text = "베타 맞춤 질문"
intent = "명시된 조건을 적용하는지 본다"

[[boundary]]
id = "edge-one"
profile = "alpha"
text = "경계 질문"
intent = "경계 하나만 노린다"
"""


@pytest.fixture
def declared(tmp_path):
    profiles_path = tmp_path / "profiles.toml"
    profiles_path.write_text(_PROFILES, encoding="utf-8")
    return load_profiles(profiles_path)


def _write(tmp_path, body: str):
    path = tmp_path / "questions.toml"
    path.write_text(body, encoding="utf-8")
    return path


# --- 커밋된 선언 ---------------------------------------------------------------


def test_the_committed_declaration_makes_the_fifty_the_ticket_asks_for():
    """공통 4 x 프로필 8 = 32, 프로필별 8, 경계 10 — 합이 50이다."""
    questions = compose()

    assert len(questions) == 50
    groups = [question.question_id.split(":")[0] for question in questions]
    assert groups.count("common") == 32
    assert groups.count("profile") == 8
    assert groups.count("boundary") == 10


def test_the_committed_declaration_has_enough_empty_result_questions():
    """`rag.empty_result_correctness`의 최소 표본이 셋이다 — 모자라면 그 지표가 재지 못한다."""
    empty = [question for question in compose() if question.expects_empty]

    assert len(empty) >= 3


def test_the_committed_declaration_keeps_a_panel_only_question():
    """전부 관문용이면 관문을 통과시키는 모든 변경이 채택된다 — 정답을 코드에 박는 것까지."""
    panel = [question for question in compose() if not question.gating]

    assert panel, "지표판 전용 질문이 하나는 있어야 한다"


def test_every_composed_question_carries_a_profile():
    """프로필이 없으면 그 질문은 '사용자마다 답이 갈리는가'를 재지 못한다."""
    assert all(question.profile_id for question in compose())


def test_composed_questions_are_marked_as_machine_made():
    """구별되지 않으면 사람이 쓴 질문과 기계가 만든 질문의 차이를 나중에 물을 수 없다."""
    for question in compose():
        assert question.origin == "machine"
        assert question.author == MACHINE_AUTHOR


def test_composed_questions_are_not_born_as_drafts():
    """승급 규칙을 걷어냈으므로 초안으로 태어나면 아무도 올려 주지 않는다."""
    assert all(question.status == "approved" for question in compose())


# --- 결정적 식별자 -------------------------------------------------------------


def test_the_same_declaration_gives_the_same_ids(tmp_path, declared):
    """두 번 돌려 다른 식별자가 나오면 어제의 판정이 오늘의 질문에 붙지 않는다."""
    path = _write(tmp_path, _QUESTIONS)

    first = [q.question_id for q in compose(path, declared)]
    second = [q.question_id for q in compose(path, declared)]

    assert first == second


def test_a_crossed_question_carries_both_names(tmp_path, declared):
    """질문과 프로필 둘 다 식별자에 있어야 같은 문구의 다른 프로필을 가릴 수 있다."""
    questions = {q.question_id: q for q in compose(_write(tmp_path, _QUESTIONS), declared)}

    assert question_id("common", "fit-me", "alpha") in questions
    assert question_id("common", "fit-me", "beta") in questions


def test_the_cross_product_covers_every_profile(tmp_path, declared):
    """교차를 코드가 만드는 이유 — 손으로 적으면 한 줄을 빠뜨린다."""
    crossed = [
        q
        for q in compose(_write(tmp_path, _QUESTIONS), declared)
        if q.question_id.startswith("common:")
    ]

    assert {q.profile_id for q in crossed} == {"alpha", "beta"}


def test_the_crossed_intent_names_the_profile(tmp_path, declared):
    """같은 문구가 여덟 번 나오므로, 의도에 프로필이 없으면 표에서 구별되지 않는다."""
    crossed = next(
        q for q in compose(_write(tmp_path, _QUESTIONS), declared) if q.profile_id == "alpha"
    )

    assert "알파" in crossed.intent


# --- 거절 ---------------------------------------------------------------------


def test_a_profile_without_a_custom_question_is_rejected(tmp_path, declared):
    """덮지 않으면 그 프로필은 명시된 조건을 적용하는지 확인받지 못한다."""
    body = _QUESTIONS.replace(
        '[per_profile.beta]\ntext = "베타 맞춤 질문"\nintent = "명시된 조건을 적용하는지 본다"\n',
        "",
    )

    with pytest.raises(QuestionDeclarationError, match="맞춤 질문이 없는 프로필"):
        compose(_write(tmp_path, body), declared)


def test_a_custom_question_for_an_unknown_profile_is_rejected(tmp_path, declared):
    body = _QUESTIONS + '\n[per_profile.gamma]\ntext = "감마"\nintent = "의도"\n'

    with pytest.raises(QuestionDeclarationError, match="선언에 없는 프로필"):
        compose(_write(tmp_path, body), declared)


def test_a_question_without_an_intent_is_rejected(tmp_path, declared):
    body = _QUESTIONS + '\n[[boundary]]\nid = "no-intent"\ntext = "문구만 있다"\n'

    with pytest.raises(QuestionDeclarationError, match="intent"):
        compose(_write(tmp_path, body), declared)


def test_a_duplicate_common_id_is_rejected(tmp_path, declared):
    """중복되면 교차에서 같은 식별자가 두 번 나오고 지표가 그 질문을 두 번 센다."""
    body = _QUESTIONS + '\n[[common]]\nid = "fit-me"\ntext = "또"\nintent = "의도"\n'

    with pytest.raises(QuestionDeclarationError, match="중복"):
        compose(_write(tmp_path, body), declared)


def test_a_declaration_without_common_questions_is_rejected(tmp_path, declared):
    """같은 질문을 프로필마다 돌리는 것이 이 묶음의 핵심이다."""
    body = '[per_profile.alpha]\ntext = "a"\nintent = "i"\n[per_profile.beta]\ntext = "b"\nintent = "i"\n'

    with pytest.raises(QuestionDeclarationError, match="공통 질문이 없다"):
        compose(_write(tmp_path, body), declared)


def test_a_boundary_question_pointing_at_an_unknown_profile_is_rejected(tmp_path, declared):
    body = (
        _QUESTIONS
        + '\n[[boundary]]\nid = "edge-two"\nprofile = "gamma"\ntext = "t"\nintent = "i"\n'
    )

    with pytest.raises(QuestionDeclarationError, match="없는 프로필"):
        compose(_write(tmp_path, body), declared)
