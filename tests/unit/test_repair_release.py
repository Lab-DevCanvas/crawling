"""
병합·배포·배포 후 검증과 되돌리기의 판정.

되돌리고 멈추는 것으로 끝내면 되돌린 상태가 정상인지 아무도 확인하지 않는다. 그래서 되돌린
커밋도 검증 결과로 판정하는지 본다.
"""

from __future__ import annotations

import pytest

from src.core.services.repair import budget, release, testgen
from src.core.services.repair.ledger import ChangeRecord, ModelStep, RepairRun

GOOD_OBSERVATIONS = testgen.Observations(
    new_tests_before_fix=testgen.Result.RED,
    new_tests_after_fix=testgen.Result.GREEN,
    suite_before_fix=testgen.Result.GREEN,
    suite_after_fix=testgen.Result.GREEN,
)


def _run(**overrides) -> RepairRun:
    defaults = dict(
        trace_id="trace-1",
        trigger="COLLECTION_ITEM_DETAIL",
        rule_verdict="code",
        model_verdict="code",
        context_read=("src/collectors/job/saramin/parser.py",),
        steps=(ModelStep("diagnose", "claude-opus-5-5", 1000, 200, size="big"),),
        changes=(
            ChangeRecord(
                "src/collectors/job/saramin/parser.py",
                diff="+    body = soup.select_one(_BODY_SELECTOR)",
                rationale="사이트 구조가 바뀌어 본문 선택자가 맞지 않게 된 자리를 고친다",
            ),
            ChangeRecord(
                "tests/unit/test_saramin_body.py",
                diff="+    assert parsed['detail_text']",
                rationale="바뀐 선택자가 본문을 찾는지 고정한다",
            ),
        ),
        tests_passed=True,
        revert_went_red=True,
    )
    return RepairRun(**{**defaults, **overrides})


class TestTheOneDoorToMerge:
    def test_a_complete_run_with_bound_tests_may_merge(self):
        ok, reasons = release.may_merge(_run(), GOOD_OBSERVATIONS)
        assert ok, reasons

    def test_a_run_that_never_went_red_may_not_merge(self):
        ok, _ = release.may_merge(_run(revert_went_red=None), GOOD_OBSERVATIONS)
        assert not ok

    def test_a_test_that_was_already_green_blocks_the_merge(self):
        """원장은 '시험이 통과했다'는 한 글자만 들고 있다. 무엇을 지키는 통과였는지는 여기가 본다."""
        ok, reasons = release.may_merge(
            _run(),
            testgen.Observations(
                new_tests_before_fix=testgen.Result.GREEN,
                new_tests_after_fix=testgen.Result.GREEN,
                suite_before_fix=testgen.Result.GREEN,
                suite_after_fix=testgen.Result.GREEN,
            ),
        )
        assert not ok
        assert any("아무것도 지키지 않" in reason for reason in reasons)

    def test_a_code_fix_without_a_test_blocks_the_merge(self):
        ok, reasons = release.may_merge(
            _run(
                changes=(
                    ChangeRecord(
                        "src/collectors/job/saramin/parser.py",
                        diff="+    pass",
                        rationale="사이트 구조가 바뀌어 본문 선택자가 맞지 않게 된 자리를 고친다",
                    ),
                )
            ),
            GOOD_OBSERVATIONS,
        )
        assert not ok
        assert any("시험이 하나도" in reason for reason in reasons)

    def test_a_crossed_fence_blocks_the_merge(self):
        ok, reasons = release.may_merge(
            _run(crossed_fences=("scripts/check_error_codes.py: 바꿀 수 없는 자리다",)),
            GOOD_OBSERVATIONS,
        )
        assert not ok
        assert any("울타리" in reason for reason in reasons)

    def test_a_diagnosis_run_on_the_cheap_model_blocks_the_merge(self):
        """진단이 틀리면 그 뒤 전부가 헛되므로 그 회차의 결과를 믿을 근거가 없다."""
        ok, reasons = release.may_merge(
            _run(steps=(ModelStep("diagnose", "claude-haiku-5-5", 400, 80, size="small"),)),
            GOOD_OBSERVATIONS,
        )
        assert not ok
        assert any("진단" in reason for reason in reasons)

    def test_using_the_big_model_for_the_edit_does_not_block_the_merge(self):
        """비싸다는 이유로 맞게 고친 변경을 버리지 않는다 — 그쪽은 기록하고 알린다."""
        ok, reasons = release.may_merge(
            _run(
                steps=(
                    ModelStep("diagnose", "claude-opus-5-5", 1000, 200, size="big"),
                    ModelStep("edit", "claude-opus-5-5", 900, 300, size="big"),
                )
            ),
            GOOD_OBSERVATIONS,
        )
        assert ok, reasons

    def test_an_unverified_suite_run_blocks_the_merge(self):
        ok, _ = release.may_merge(_run(), testgen.Observations())
        assert not ok


def _after(**state) -> str:
    defaults = {"revision": "abc1234", "healthy": True, "verified": True, "attempts": 1}
    return release.next_step(release.ReleaseState(**{**defaults, **state})).action


class TestWhatHappensAfterDeploying:
    def test_passing_the_verifier_is_the_success_condition(self):
        assert _after() == "stop"

    @pytest.mark.parametrize(
        "failure", [{"healthy": False, "verified": None}, {"healthy": True, "verified": False}]
    )
    def test_a_failure_retries_inside_the_cap_and_rolls_back_at_it(self, failure):
        """배포되지 않은 것도 시도로 센다. 세지 않으면 같은 실패가 끝없이 반복된다."""
        assert _after(**failure, attempts=1) == "retry"
        assert _after(**failure, attempts=2) == "rollback"

    def test_the_cap_is_the_agreed_number(self):
        """상한을 상수로 비교하면 상한을 올려도 시험이 따라와 통과한다."""
        assert budget.MAX_ATTEMPTS == 2


class TestTheRevertItselfIsVerified:
    def test_a_verified_revert_still_needs_a_human(self):
        assert _after(is_revert=True) == "reverted"

    @pytest.mark.parametrize(
        "failure", [{"healthy": False, "verified": None}, {"healthy": True, "verified": False}]
    )
    def test_a_failed_revert_escalates_and_is_not_retried(self, failure):
        assert _after(**failure, is_revert=True, attempts=0) == "escalate"


class TestARoundThatOutgrewItsPlan:
    """한 회차가 쓸 수 있는 몫을 넘긴 회차를 받아들이지 않는다.

    토큰을 아끼려는 것이 아니다. 넘겼다는 것은 맥락이 계획보다 커졌다는 뜻이고, 그 회차의
    판단은 계획한 모양으로 내려지지 않았다.
    """

    def test_a_round_over_the_cap_may_not_merge(self):
        ok, reasons = release.may_merge(
            _run(
                steps=(
                    ModelStep(
                        "diagnose",
                        "claude-opus-5-5",
                        budget.MAX_ROUND_TOKENS,
                        1,
                        size="big",
                    ),
                )
            ),
            GOOD_OBSERVATIONS,
        )
        assert not ok
        assert any("한 회차 몫" in reason for reason in reasons)

    def test_the_cap_exists_at_all(self):
        """값이 미정이어도 상한은 있어야 한다 — 없으면 한 회차가 한도를 통째로 먹는다."""
        assert budget.MAX_ROUND_TOKENS > 0
        assert budget.round_too_expensive(budget.MAX_ROUND_TOKENS) is None


class TestTheSignalThatTheQuotaIsGone:
    """남은 한도를 수로 읽는 길이 없으므로, 실제로 관측되는 신호로 가린다."""

    @pytest.mark.parametrize(
        "output",
        [
            "Claude usage limit reached. Your limit will reset at 3pm.",
            "Error: rate limit exceeded",
            "monthly quota exhausted",
            "한도에 도달했다",
        ],
    )
    def test_a_limit_message_is_recognised(self, output):
        assert budget.quota_exhausted(output)

    @pytest.mark.parametrize(
        "output",
        ["ModuleNotFoundError: No module named 'bs4'", "exit code 1", ""],
    )
    def test_an_ordinary_failure_is_not_a_limit(self, output):
        assert not budget.quota_exhausted(output)
