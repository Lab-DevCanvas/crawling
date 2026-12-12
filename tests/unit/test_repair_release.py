"""
병합·배포·배포 후 검증과 되돌리기의 판정.

이 단계에서 조용히 지나갈 수 있는 것은 **되돌린 자리가 성하지 않은 것**이다. 되돌리고 멈추는
것으로 끝내면 아무도 그것을 확인하지 않는다. 그래서 그 경우가 가장 먼저 잡히는지 본다.
"""

from __future__ import annotations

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
        steps=(ModelStep("diagnose", "big", 1000, 200),),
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
        ok, _ = release.may_merge(
            _run(revert_went_red=None), GOOD_OBSERVATIONS
        )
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

    def test_an_unverified_suite_run_blocks_the_merge(self):
        ok, _ = release.may_merge(_run(), testgen.Observations())
        assert not ok


class TestWhatHappensAfterDeploying:
    def test_a_container_that_came_up_is_not_yet_verified(self):
        outcome = release.next_step(
            release.ReleaseState(revision="abc123", healthy=True)
        )
        assert outcome.action == "verify"

    def test_passing_the_verifier_is_the_success_condition(self):
        outcome = release.next_step(
            release.ReleaseState(revision="abc123", healthy=True, verified=True)
        )
        assert outcome.action == "stop"

    def test_a_container_that_did_not_come_up_is_retried(self):
        outcome = release.next_step(
            release.ReleaseState(revision="abc123", healthy=False, attempts=0)
        )
        assert outcome.action == "retry"

    def test_a_failed_verification_inside_the_cap_is_retried(self):
        outcome = release.next_step(
            release.ReleaseState(
                revision="abc123", healthy=True, verified=False, attempts=1
            )
        )
        assert outcome.action == "retry"

    def test_a_failed_verification_at_the_cap_rolls_back(self):
        outcome = release.next_step(
            release.ReleaseState(
                revision="abc123",
                healthy=True,
                verified=False,
                attempts=budget.MAX_ATTEMPTS,
                rollback_available=True,
                last_accepted="deadbee",
            )
        )
        assert outcome.action == "rollback"

    def test_the_cap_is_the_agreed_number(self):
        """상한을 상수로 비교하면 상한을 올려도 시험이 따라와 통과한다."""
        assert budget.MAX_ATTEMPTS == 2

    def test_having_nowhere_to_roll_back_to_calls_a_human(self):
        outcome = release.next_step(
            release.ReleaseState(
                revision="abc123",
                healthy=True,
                verified=False,
                attempts=budget.MAX_ATTEMPTS,
                rollback_available=False,
            )
        )
        assert outcome.action == "escalate"
        assert release.ROLLBACK_TAG in outcome.reason


class TestTheRollbackItselfIsVerified:
    def test_a_rollback_that_verified_is_a_safe_stop(self):
        outcome = release.next_step(
            release.ReleaseState(
                revision="abc123",
                healthy=True,
                verified=False,
                attempts=budget.MAX_ATTEMPTS,
                rollback_available=True,
                rollback_verified=True,
            )
        )
        assert outcome.action == "stop"
        assert "마지막으로 검증된" in outcome.reason

    def test_a_rollback_that_did_not_verify_is_the_loudest_state(self):
        outcome = release.next_step(
            release.ReleaseState(
                revision="abc123",
                healthy=True,
                verified=False,
                attempts=budget.MAX_ATTEMPTS,
                rollback_available=True,
                rollback_verified=False,
            )
        )
        assert outcome.action == "escalate"

    def test_a_broken_rollback_is_seen_before_anything_else(self):
        """다른 판정에 묻히면 아무도 모르게 지나간다 — 검증이 통과한 상태에서도 먼저 잡혀야 한다."""
        outcome = release.next_step(
            release.ReleaseState(
                revision="abc123",
                healthy=True,
                verified=True,
                rollback_verified=False,
            )
        )
        assert outcome.action == "escalate"


class TestTheRollbackPathMatchesTheDeployScript:
    def test_it_rolls_back_through_the_image_tag(self):
        commands = release.rollback_commands("taco-api", "taco-crawling")
        assert f"taco-crawling:{release.ROLLBACK_TAG}" in commands[0]

    def test_the_tag_names_are_the_ones_the_deploy_script_uses(self):
        """다른 이름을 쓰면 배포가 아는 되돌리기와 고리가 아는 되돌리기가 둘이 된다."""
        from dags._config import REPO_ROOT

        script = (REPO_ROOT / "scripts" / "gcp_deploy.sh").read_text(encoding="utf-8")
        assert f":{release.ROLLBACK_TAG}" in script

    def test_the_rollback_ends_with_the_verifier_not_with_health(self):
        commands = release.rollback_commands("taco-api", "taco-crawling")
        assert "verify_deployment.py" in commands[-1]
