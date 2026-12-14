"""
고리가 쓴 시험을 인정하는 조건 — 네 번 돌린 결과만 본다.

조사한 사례에서 생성된 시험을 모형 판정자에게만 맡기면 결함 있는 시험을 승인했다. 그래서 여기
시험들은 **그럴듯한 시험이 거부되는지**를 본다 — 고치기 전에도 초록인 시험이 그것이다.
"""

from __future__ import annotations

import pytest

from src.core.services.repair.testgen import (
    Observations,
    Result,
    evidence_problems,
    missing_tests,
    revert_went_red,
)

GOOD = Observations(
    new_tests_before_fix=Result.RED,
    new_tests_after_fix=Result.GREEN,
    suite_before_fix=Result.GREEN,
    suite_after_fix=Result.GREEN,
)


class TestTheFourRuns:
    def test_a_test_that_binds_to_the_bug_is_accepted(self):
        assert evidence_problems(GOOD) == []

    def test_a_test_that_was_already_green_is_refused(self):
        """고치기 전에도 통과하는 시험은 아무것도 지키지 않는다 — 이 고리의 핵심 판정이다."""
        problems = evidence_problems(
            Observations(
                new_tests_before_fix=Result.GREEN,
                new_tests_after_fix=Result.GREEN,
                suite_before_fix=Result.GREEN,
                suite_after_fix=Result.GREEN,
            )
        )
        assert problems and "아무것도 지키지 않" in problems[0]

    def test_a_fix_that_does_not_make_the_new_test_pass_is_refused(self):
        problems = evidence_problems(
            Observations(
                new_tests_before_fix=Result.RED,
                new_tests_after_fix=Result.RED,
                suite_before_fix=Result.GREEN,
                suite_after_fix=Result.GREEN,
            )
        )
        assert problems and "서로 다른 것을 보고" in problems[0]

    def test_a_suite_that_was_already_red_is_refused(self):
        """원래 빨갰으면 고친 뒤의 빨강이 누구 때문인지 가릴 수 없다."""
        problems = evidence_problems(
            Observations(
                new_tests_before_fix=Result.RED,
                new_tests_after_fix=Result.GREEN,
                suite_before_fix=Result.RED,
                suite_after_fix=Result.GREEN,
            )
        )
        assert problems and "가릴 수 없" in problems[0]

    def test_breaking_something_else_is_refused(self):
        problems = evidence_problems(
            Observations(
                new_tests_before_fix=Result.RED,
                new_tests_after_fix=Result.GREEN,
                suite_before_fix=Result.GREEN,
                suite_after_fix=Result.RED,
            )
        )
        assert problems and "다른 것을 깼다" in problems[0]

    def test_nothing_run_at_all_is_four_problems(self):
        assert len(evidence_problems(Observations())) == 4

    @pytest.mark.parametrize(
        "field",
        [
            "new_tests_before_fix",
            "new_tests_after_fix",
            "suite_before_fix",
            "suite_after_fix",
        ],
    )
    def test_each_of_the_four_runs_is_required(self, field):
        """하나를 건너뛰면 그 자리가 조용히 비는 것을 막는다."""
        skipped = Observations(**{**GOOD.__dict__, field: Result.NOT_RUN})
        problems = evidence_problems(skipped)
        assert problems and "돌리지 않았다" in problems[0]


class TestWhatGoesInTheLedger:
    def test_a_bound_test_is_recorded_as_having_gone_red(self):
        assert revert_went_red(GOOD) is True

    def test_an_already_green_test_is_recorded_as_false(self):
        assert (
            revert_went_red(
                Observations(
                    new_tests_before_fix=Result.GREEN, new_tests_after_fix=Result.GREEN
                )
            )
            is False
        )

    def test_not_running_it_is_recorded_as_unknown_not_as_pass(self):
        """`None`이어야 한다 — 원장이 `None`을 통과로 세지 않는다."""
        assert revert_went_red(Observations()) is None
        assert (
            revert_went_red(Observations(new_tests_before_fix=Result.RED)) is None
        )


class TestCodeDragsTestsAlong:
    def test_fixing_code_without_a_test_is_refused(self):
        problems = missing_tests(["src/collectors/job/saramin/parser.py"])
        assert problems and "시험이 하나도" in problems[0]

    def test_fixing_code_with_a_test_is_allowed(self):
        assert (
            missing_tests(
                [
                    "src/collectors/job/saramin/parser.py",
                    "tests/unit/test_saramin_body.py",
                ]
            )
            == []
        )

    def test_a_docs_only_change_needs_no_test(self):
        """규약이 끌고 오는 파일에 시험을 요구하면 뜻 없는 시험이 쌓인다."""
        assert missing_tests(["docs/directory-structure.md", "logs/README.md"]) == []

    def test_a_script_change_needs_a_test_too(self):
        assert missing_tests(["scripts/backfill_detail_text_summaries.py"]) != []

    def test_a_dag_change_needs_a_test_too(self):
        assert missing_tests(["dags/<회차>.py"]) != []

    def test_windows_separators_do_not_hide_a_code_change(self):
        assert missing_tests(["src\\collectors\\job\\saramin\\parser.py"]) != []
