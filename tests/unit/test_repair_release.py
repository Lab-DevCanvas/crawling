"""
병합·배포·배포 후 검증과 되돌리기의 판정.

이 단계에서 조용히 지나갈 수 있는 것은 **되돌린 자리가 성하지 않은 것**이다. 되돌리고 멈추는
것으로 끝내면 아무도 그것을 확인하지 않는다. 그래서 그 경우가 가장 먼저 잡히는지 본다.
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


def _rollback(container="taco-api", image="taco-crawling", **extra):
    return release.rollback_commands(
        container,
        image,
        deploy_dir="/home/u/crawling",
        verify=["python", "-X", "utf8", "scripts/verify_deployment.py"],
        **extra,
    )


class TestTheRollbackPathMatchesTheDeployScript:
    def test_it_rolls_back_through_the_image_tag(self):
        assert any(
            f"taco-crawling:{release.ROLLBACK_TAG}" in part
            for step in _rollback()
            for part in step
        )

    def test_the_rollback_passes_the_fence_that_sends_it(self):
        """**보내는 울타리를 실제로 지나게 한다.**

        한때 `&&`로 이어 붙인 한 줄을 돌려주었다. 생김새만 보는 시험은 그것을 통과시켰지만,
        그 줄을 그 기계로 보내는 울타리는 `&`를 거절한다 — 되돌리기가 집행 직전에 예외로 죽고,
        검증을 통과하지 못한 리비전이 그대로 돌면서 아무도 되돌리지 않는다.
        """
        from scripts.orchestration.remote import RemoteHost, wherever

        host = RemoteHost(project="p", zone="us-central1-a", name="taco-crawling-vm")
        for step in _rollback():
            sent = wherever(host, ["env", "-C", "/ws", *step])
            assert sent[0] == "gcloud"

    def test_the_rolled_back_container_uses_the_env_the_deploy_uses(self):
        """작업 폴더에 기대면 고리의 작업 복사본에서 돌 때 그 파일이 없거나 다른 것이 잡힌다."""
        assert any("--env-file" in step and "/home/u/crawling/.env" in step for step in _rollback())

    def test_the_rolled_back_container_keeps_the_memory_limit(self):
        """되돌린 자리만 상한이 빠지면 배포된 자리와 다른 설정으로 돈다."""
        assert any("--memory=700m" in part for step in _rollback(memory_limit="700m") for part in step)

    def test_the_tag_names_are_the_ones_the_deploy_script_uses(self):
        """다른 이름을 쓰면 배포가 아는 되돌리기와 고리가 아는 되돌리기가 둘이 된다."""
        from dags._config import REPO_ROOT

        script = (REPO_ROOT / "scripts" / "gcp_deploy.sh").read_text(encoding="utf-8")
        assert f":{release.ROLLBACK_TAG}" in script

    def test_the_rollback_ends_with_the_verifier_not_with_health(self):
        assert any("verify_deployment.py" in part for part in _rollback()[-1])


class TestTheNamesTheLoopRollsBackWith:
    """고리가 되돌릴 이름이 배포가 쓰는 이름과 같은가.

    처음에 이미지 이름을 `taco-crawling`으로 적었는데 그 기계에 그런 이미지가 없었다. 되돌리기는
    없는 태그를 걸려다 실패하고, **그 실패는 되돌려야 하는 순간에 처음 드러난다** — 고리가 사람을
    부르려는 바로 그 자리다.
    """

    @staticmethod
    def _declared(name: str) -> str:
        import re

        from dags._config import REPO_ROOT

        script = (REPO_ROOT / "scripts" / "gcp_deploy.sh").read_text(encoding="utf-8")
        found = re.search(rf'^{name}="([^"]+)"', script, re.M)
        assert found, f"배포 스크립트에 {name}이 없다 — 이 시험의 전제가 깨졌다"
        return found.group(1)

    def test_the_image_name_matches_the_deploy_script(self):
        from dags._config import RepairConfig

        assert RepairConfig.from_environment().image == self._declared("IMAGE_NAME")

    def test_the_container_name_matches_the_deploy_script(self):
        from dags._config import RepairConfig

        assert RepairConfig.from_environment().container == self._declared("CONTAINER_NAME")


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


class TestTheStatesThatCouldLoopForever:
    """배포가 **구조적으로** 실패하는 상태에서 재시도가 영원히 반복되지 않는가.

    처음에는 "배포하지 못했다"를 상한 밖의 재시도로 두었다. 배포 명령에 인자가 빠져 있으면 그
    상태는 다시 시도해도 똑같이 실패하므로, 같은 고장에 모형 회차를 10분마다 다시 돌리며 사람이
    쓸 한도를 태운다. "아직 안 해 봤다"가 아니라 "해 봤는데 안 됐다"이다.
    """

    def test_a_deploy_that_never_produced_a_revision_hits_the_cap(self):
        spent = release.next_step(
            release.ReleaseState(
                revision="", healthy=False, attempts=budget.MAX_ATTEMPTS,
                last_accepted="abc1234",
            )
        )
        assert spent.action == "rollback"

    def test_a_container_that_never_came_up_hits_the_cap(self):
        spent = release.next_step(
            release.ReleaseState(
                revision="abc1234", healthy=False, attempts=budget.MAX_ATTEMPTS,
                last_accepted=None,
            )
        )
        assert spent.action == "rollback"
        assert "돌아갈 통과 상태가 없다" in spent.reason

    def test_the_first_failure_still_retries(self):
        """상한을 지나되 한 번은 다시 해 본다 — 일시적인 실패를 영구로 보지 않는다."""
        first = release.next_step(
            release.ReleaseState(revision="abc1234", healthy=False, attempts=1)
        )
        assert first.action == "retry"
