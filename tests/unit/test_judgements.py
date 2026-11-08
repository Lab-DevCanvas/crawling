"""척도 선언과 판정 접기의 계약.

이 파일이 고정하는 것은 **판정이 조용히 사라지거나 조용히 덮이지 않는가**다. 척도 밖의 값이
통과하면 그 항목은 지표의 분모에서 사라지고, 충돌을 덮어쓰면 질문이 모호하다는 신호가 사라진다.
근거는 docs/evaluation-platform.md 3절.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from src.core.services.evaluation.judgements import (
    Judgement,
    JudgementError,
    fold,
    missing_rationale,
    person,
)
from src.shared.config.judgement_scales import (
    ACTIVE_SCALE,
    JudgementScaleError,
    Scale,
    active_scale,
    load_scales,
)

BINARY = Scale(
    name="binary",
    values=("O", "X"),
    positive=frozenset({"O"}),
    description="맞다/아니다",
    enabled=True,
)

BASE = datetime(2026, 11, 8, 12, 0, tzinfo=UTC)


def _judgement(
    item_id: str,
    value: str,
    *,
    by: str = "나",
    question_id: str = "q1",
    minutes: int = 0,
    scale: str = "binary",
    rationale: str = "그래서 그렇다",
) -> Judgement:
    return Judgement(
        question_id=question_id,
        item_id=item_id,
        scale=scale,
        value=value,
        rationale=rationale,
        judged_by=by,
        judged_at=BASE + timedelta(minutes=minutes),
    )


def _write(tmp_path: Path, body: str) -> Path:
    target = tmp_path / "judgement_scales.toml"
    target.write_text(body, encoding="utf-8")
    return target


# ---------------------------------------------------------------------------
# 척도 선언
# ---------------------------------------------------------------------------
def test_the_committed_declaration_has_the_scale_the_code_uses():
    """지금 쓰는 척도가 선언에 없으면 판정을 아예 받을 수 없다."""
    scales = load_scales()

    assert ACTIVE_SCALE in scales
    assert active_scale().values == ("O", "X")
    assert active_scale().is_positive("O") is True
    assert active_scale().is_positive("X") is False


def test_the_future_scale_is_declared_but_switched_off():
    """자리를 미리 두되, 각 단계의 뜻을 정의하기 전에 켜지는 것은 막는다."""
    assert load_scales()["likert5"].enabled is False


def test_a_value_outside_the_scale_is_rejected():
    """조용히 거짓이 되면 그 항목은 판정된 것으로도 안 된 것으로도 세어지지 않는다."""
    with pytest.raises(JudgementScaleError):
        BINARY.is_positive("아마도")


def test_a_scale_where_everything_is_positive_is_rejected(tmp_path: Path):
    """모든 값이 적합이면 아무것도 가르지 않고, 지표가 늘 만점이 된다."""
    with pytest.raises(JudgementScaleError):
        load_scales(
            _write(
                tmp_path,
                '[scales.binary]\nvalues = ["O", "X"]\npositive = ["O", "X"]\ndescription = "x"\n',
            )
        )


def test_a_positive_value_outside_the_value_list_is_rejected(tmp_path: Path):
    with pytest.raises(JudgementScaleError):
        load_scales(
            _write(
                tmp_path,
                '[scales.binary]\nvalues = ["O", "X"]\npositive = ["좋음"]\ndescription = "x"\n',
            )
        )


def test_a_scale_without_a_description_is_rejected(tmp_path: Path):
    """사람이 매기는 값의 뜻이 파일에 없으면 사람마다 다른 뜻으로 쓴다."""
    with pytest.raises(JudgementScaleError):
        load_scales(_write(tmp_path, '[scales.binary]\nvalues = ["O","X"]\npositive = ["O"]\n'))


def test_a_declaration_without_the_active_scale_is_rejected(tmp_path: Path):
    with pytest.raises(JudgementScaleError):
        load_scales(
            _write(
                tmp_path,
                '[scales.other]\nvalues = ["A","B"]\npositive = ["A"]\ndescription = "x"\n',
            )
        )


# ---------------------------------------------------------------------------
# 접기
# ---------------------------------------------------------------------------
def test_agreeing_judgements_settle_the_item():
    folded = fold([_judgement("a", "O", by="갑"), _judgement("a", "O", by="을")], scale=BINARY)

    assert folded[0].relevant == frozenset({"a"})
    assert folded[0].conflicted == frozenset()


def test_disagreeing_people_leave_the_item_conflicted():
    """나중 판정이 이기게 하면 의견이 갈렸다는 사실이 사라진다 — 그 사실이 정보다."""
    folded = fold(
        [_judgement("a", "O", by="갑"), _judgement("a", "X", by="을", minutes=5)], scale=BINARY
    )

    assert folded[0].conflicted == frozenset({"a"})
    assert folded[0].relevant == frozenset()
    assert folded[0].irrelevant == frozenset()
    assert folded[0].settled() == frozenset()


def test_the_same_person_changing_their_mind_is_not_a_conflict():
    """생각이 바뀌어 고치는 것은 정상이다 — 자기와 충돌하게 두면 고칠 수 없다."""
    folded = fold(
        [_judgement("a", "O", by="갑"), _judgement("a", "X", by="갑", minutes=10)], scale=BINARY
    )

    assert folded[0].conflicted == frozenset()
    assert folded[0].irrelevant == frozenset({"a"})


def test_a_name_differing_only_in_case_or_padding_is_the_same_person():
    """철자 차이로 한 사람을 둘로 세면, 자기 판정을 고친 것이 의견 충돌로 둔갑한다."""
    folded = fold(
        [_judgement("a", "O", by="Kim"), _judgement("a", "X", by="kim ", minutes=10)],
        scale=BINARY,
    )

    assert folded[0].conflicted == frozenset()
    assert folded[0].irrelevant == frozenset({"a"})


@pytest.mark.parametrize("name", ["", "   "])
def test_a_blank_judge_name_is_refused(name: str):
    """빈 이름을 한 사람으로 세면 서로 다른 사람의 판정이 하나로 합쳐져 의견 충돌이 사라진다."""
    with pytest.raises(JudgementError):
        person(name)
    with pytest.raises(JudgementError):
        fold([_judgement("a", "O", by=name)], scale=BINARY)


@pytest.mark.parametrize("flip", [False, True])
def test_the_same_person_at_the_same_moment_with_two_values_is_a_conflict(flip: bool):
    """같은 시각의 두 값 중 하나를 고르면 입력 순서가 정답집을 바꾼다 — 접을 수 없는 상태다."""
    entries = [_judgement("a", "O", by="갑"), _judgement("a", "X", by="갑")]
    if flip:
        entries.reverse()

    folded = fold(entries, scale=BINARY)

    assert folded[0].conflicted == frozenset({"a"})
    assert folded[0].relevant == frozenset()
    assert folded[0].irrelevant == frozenset()


def test_judgements_made_on_another_scale_are_not_counted():
    """옛 값이 새 척도에서 무슨 뜻인지 알 수 없다 — 짐작해 섞으면 그 짐작이 정답집에 들어간다."""
    folded = fold([_judgement("a", "5", scale="likert5")], scale=BINARY)

    assert folded == ()


def test_questions_are_kept_apart():
    folded = fold(
        [_judgement("a", "O", question_id="q2"), _judgement("b", "X", question_id="q1")],
        scale=BINARY,
    )

    assert [f.question_id for f in folded] == ["q1", "q2"]


def test_a_judgement_without_a_reason_is_reported():
    """사유 없는 판정은 틀렸는지 확인할 방법이 없는 정답이 된다."""
    bad = _judgement("a", "O", rationale="   ")

    assert missing_rationale([_judgement("b", "O"), bad]) == (bad,)
