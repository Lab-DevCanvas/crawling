"""
진단과 수정의 판정 — 무엇을 읽고 무엇을 바꾸는 것이 허용되는가.

여기서 고리가 스스로를 속이는 길은 **짐작으로 고치는 것**이다. 그 변경은 근거도 그럴듯하게
적히고 시험도 통과할 수 있다 — 고장이 나았기 때문이 아니라 고장을 건드리지 않았기 때문에.
그래서 이 시험들은 "읽은 자리 밖을 고치려는 경우"가 실제로 거부되는지를 본다.
"""

from __future__ import annotations

import pytest

from src.core.services.repair import diagnose
from src.core.services.repair.fences import Change

_RATIONALE = "수집 파서가 본문을 찾지 못해 터진 자리를 그대로 고친다"


def _frame(path: str) -> diagnose.Frame:
    return diagnose.Frame(path, line=12, function="parse")


class TestWhatGetsRead:
    def test_the_frame_where_it_broke_comes_first(self):
        plan = diagnose.context_plan(
            [
                _frame("src/collectors/job/saramin/parser.py"),
                _frame("src/core/services/collection/<회차>.py"),
            ]
        )
        assert plan[0] == "src/collectors/job/saramin/parser.py"

    def test_a_file_outside_the_repo_is_not_read(self):
        plan = diagnose.context_plan(
            [
                _frame("C:/Python/Lib/site-packages/bs4/__init__.py"),
                _frame("src/collectors/job/saramin/parser.py"),
            ]
        )
        assert plan == ["src/collectors/job/saramin/parser.py"]

    def test_the_same_file_in_two_frames_is_read_once(self):
        path = "src/collectors/job/saramin/parser.py"
        assert diagnose.context_plan([_frame(path), _frame(path)]) == [path]

    def test_windows_separators_do_not_hide_a_repo_file(self):
        plan = diagnose.context_plan([_frame("src\\collectors\\job\\saramin\\parser.py")])
        assert plan == ["src/collectors/job/saramin/parser.py"]

    def test_a_deep_call_stack_is_cut_at_the_cap(self):
        frames = [_frame(f"src/<하나{index}>.py") for index in range(40)]
        assert len(diagnose.context_plan(frames)) == diagnose.MAX_CONTEXT_FILES

    def test_the_cap_is_the_agreed_number(self):
        """상한을 상수로 비교하면 상한을 올려도 시험이 따라와 통과한다. 글자로 못 박는다."""
        assert diagnose.MAX_CONTEXT_FILES == 12

    def test_extra_context_is_added_after_the_frames(self):
        plan = diagnose.context_plan(
            [_frame("src/<하나>.py")], extra=("docs/error-handling-and-logging.md",)
        )
        assert plan == ["src/<하나>.py", "docs/error-handling-and-logging.md"]

    def test_extra_context_outside_the_repo_is_refused_too(self):
        plan = diagnose.context_plan([_frame("src/<하나>.py")], extra=("/etc/passwd",))
        assert plan == ["src/<하나>.py"]


class TestWhenThereIsNothingToFix:
    def test_a_stack_entirely_inside_a_dependency_is_handed_over(self):
        problem = diagnose.fix_target_missing(
            [_frame("C:/Python/Lib/site-packages/bs4/__init__.py")]
        )
        assert problem is not None
        assert "의존성" in problem

    def test_an_empty_stack_is_handed_over(self):
        assert diagnose.fix_target_missing([]) is not None

    def test_one_repo_frame_is_enough_to_go_on(self):
        assert (
            diagnose.fix_target_missing(
                [
                    _frame("C:/Python/Lib/site-packages/bs4/__init__.py"),
                    _frame("src/collectors/job/saramin/parser.py"),
                ]
            )
            is None
        )


class TestWhichModelRunsWhere:
    def test_diagnosis_gets_the_big_model(self):
        step = next(step for step in diagnose.MODEL_PLAN if step.name == "diagnose")
        assert step.size == diagnose.BIG

    @pytest.mark.parametrize("name", ["edit", "write_tests", "summarize"])
    def test_everything_after_diagnosis_gets_the_small_model(self, name):
        step = next(step for step in diagnose.MODEL_PLAN if step.name == name)
        assert step.size == diagnose.SMALL

    def test_running_the_big_model_everywhere_is_reported(self):
        violations = diagnose.model_plan_violations(
            [("diagnose", diagnose.BIG), ("edit", diagnose.BIG)]
        )
        assert len(violations) == 1
        assert "edit" in violations[0]

    def test_cheapening_the_diagnosis_is_reported(self):
        violations = diagnose.model_plan_violations([("diagnose", diagnose.SMALL)])
        assert violations and "diagnose" in violations[0]

    def test_a_run_that_followed_the_plan_is_silent(self):
        assert (
            diagnose.model_plan_violations([(step.name, step.size) for step in diagnose.MODEL_PLAN])
            == []
        )

    def test_a_step_the_plan_never_named_is_not_judged(self):
        assert diagnose.model_plan_violations([("deploy", diagnose.SMALL)]) == []


class TestGuessingIsRefused:
    def test_changing_a_file_that_was_never_read_is_refused(self):
        proposal = diagnose.Proposal(
            context_read=("src/collectors/job/saramin/parser.py",),
            changes=(Change("src/core/services/collection/<회차>.py", rationale=_RATIONALE),),
        )
        ok, crossed, others = diagnose.may_proceed(proposal)
        reasons = crossed + others
        assert not ok
        assert any("읽지 않은" in reason for reason in reasons)

    def test_a_plausible_rationale_does_not_buy_an_unread_file(self):
        """근거는 글이므로 쓰면 된다. 두 목록의 비교는 쓸 수 없다."""
        proposal = diagnose.Proposal(
            context_read=("src/<하나>.py",),
            changes=(
                Change(
                    "src/<둘>.py",
                    rationale="수집 파서가 바뀐 사이트 구조에서 본문 선택자를 찾지 못해 "
                    "터졌고, 그 선택자를 들고 있는 자리가 여기다",
                ),
            ),
        )
        ok, _, _ = diagnose.may_proceed(proposal)
        assert not ok

    def test_changing_a_file_that_was_read_is_allowed(self):
        proposal = diagnose.Proposal(
            context_read=("src/collectors/job/saramin/parser.py",),
            changes=(Change("src/collectors/job/saramin/parser.py", rationale=_RATIONALE),),
        )
        ok, crossed, others = diagnose.may_proceed(proposal)
        reasons = crossed + others
        assert ok, reasons

    def test_a_new_test_file_does_not_have_to_be_read_first(self):
        """없던 파일을 읽으라고 요구하면 시험을 새로 쓰는 길이 막힌다."""
        proposal = diagnose.Proposal(
            context_read=("src/collectors/job/saramin/parser.py",),
            changes=(
                Change("src/collectors/job/saramin/parser.py", rationale=_RATIONALE),
                Change("tests/unit/test_saramin_body.py", is_new=True),
            ),
        )
        ok, crossed, others = diagnose.may_proceed(proposal)
        reasons = crossed + others
        assert ok, reasons

    def test_a_brand_new_code_file_is_refused(self):
        """새 파일 전부를 열어 두면 읽지 않고 고치는 길이 그대로 남는다 — 아무 자리에나 모듈을
        만들어 거기에 고친 것을 적으면 된다."""
        proposal = diagnose.Proposal(
            context_read=("src/collectors/job/saramin/parser.py",),
            changes=(
                Change("src/collectors/job/saramin/<새자리>.py", rationale=_RATIONALE, is_new=True),
            ),
        )
        ok, crossed, others = diagnose.may_proceed(proposal)
        reasons = crossed + others
        assert not ok
        assert any("읽지 않은" in reason for reason in reasons)

    def test_reading_nothing_at_all_is_refused(self):
        proposal = diagnose.Proposal(
            context_read=(),
            changes=(Change("tests/unit/test_<하나>.py", is_new=True),),
        )
        ok, crossed, others = diagnose.may_proceed(proposal)
        reasons = crossed + others
        assert not ok
        assert any("짐작" in reason for reason in reasons)

    def test_the_fences_still_apply_at_this_stage(self):
        """읽었다고 해서 검사기를 고칠 수 있게 되는 것은 아니다."""
        proposal = diagnose.Proposal(
            context_read=("scripts/check_error_codes.py",),
            changes=(Change("scripts/check_error_codes.py", rationale=_RATIONALE),),
        )
        ok, crossed, others = diagnose.may_proceed(proposal)
        reasons = crossed + others
        assert not ok
        assert any("바꿀 수 없는 자리" in reason for reason in reasons)

    def test_every_reason_comes_back_at_once(self):
        """하나만 알려주면 고리가 그것만 고쳐 다시 와서 회차를 한 번 더 쓴다."""
        proposal = diagnose.Proposal(
            context_read=("src/<하나>.py",),
            changes=(
                Change("src/<둘>.py", rationale=_RATIONALE),
                Change("deploy/<묶음>.yml", rationale=_RATIONALE),
            ),
        )
        ok, crossed, others = diagnose.may_proceed(proposal)
        reasons = crossed + others
        assert not ok
        assert len(reasons) >= 2
