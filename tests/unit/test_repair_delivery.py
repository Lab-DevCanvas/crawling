"""고친 것을 병합하고 되돌리는 절차와, 병합한 커밋의 배포·검증 결과를 읽는 판정.

GitHub에는 접속하지 않는다. `gh`와 `git`의 답을 대역으로 준다.
"""

from __future__ import annotations

import contextlib
import json
from datetime import UTC, datetime, timedelta

import pytest

from scripts import repair_round
from src.core.services.repair import delivery

START = datetime(2026, 12, 17, 0, 0, tzinfo=UTC)
COMMIT = "a" * 40


def _run(start: int, end: int, conclusion: str = "success", sha: str = "f" * 40):
    """`start`분에 시작해 `end`분에 끝난 실행. 결론이 비면 진행 중이다."""
    return delivery.WorkflowRun(
        head_sha=sha,
        status="completed" if conclusion else "in_progress",
        conclusion=conclusion,
        created_at=START + timedelta(minutes=start),
        updated_at=START + timedelta(minutes=end),
        url=f"https://example/{start}",
    )


def _judge(ci, deploys=(), verifications=()):
    return delivery.judge(COMMIT, ci=ci, deploys=deploys, verifications=verifications)


CI = [_run(0, 4, sha=COMMIT)]


class TestReadingTheWorkflowResults:
    def test_the_runs_are_linked_by_time_not_by_commit(self):
        """`workflow_run`으로 시작한 실행의 커밋은 시작한 순간의 main 최신 커밋이다."""
        result = _judge(CI, [_run(-20, -10, "failure"), _run(4, 9)], [_run(9, 12)])
        assert (result.pending, result.healthy, result.verified) == (False, True, True)

    @pytest.mark.parametrize(
        ("ci", "deploys", "verifications"),
        [
            ([], [], []),
            ([_run(0, 1, "", sha=COMMIT)], [], []),
            (CI, [], []),
            (CI, [_run(4, 5, "")], []),
            (CI, [_run(4, 9)], []),
            # 앞선 배포의 검증을 이 커밋의 검증으로 읽지 않는다.
            (CI, [_run(4, 9)], [_run(2, 5, "failure")]),
        ],
    )
    def test_an_unfinished_step_is_pending(self, ci, deploys, verifications):
        assert _judge(ci, deploys, verifications).pending

    def test_a_cancelled_deploy_is_replaced_by_the_next_one(self):
        result = _judge(CI, [_run(4, 5, "cancelled"), _run(6, 9)], [_run(9, 12)])
        assert result.verified is True

    def test_a_failed_deploy_was_never_verified(self):
        result = _judge(CI, [_run(4, 9, "failure")], [])
        assert (result.pending, result.healthy, result.verified) == (False, False, None)

    def test_a_failed_verification_is_a_healthy_deploy(self):
        result = _judge(CI, [_run(4, 9)], [_run(9, 12, "failure")])
        assert (result.healthy, result.verified) == (True, False)

    def test_a_later_ci_does_not_replace_a_failed_one(self):
        later = _run(30, 34, sha="b" * 40)
        assert _judge([later, _run(0, 4, "failure", sha=COMMIT)]).healthy is False


class Remote:
    """`git`과 `gh`의 대역. 이름에 든 글자로 답을 고르고 호출을 기록한다."""

    def __init__(self, **answers):
        self.calls: list[str] = []
        self.answers = answers

    def __call__(self, command):
        line = " ".join(command)
        self.calls.append(line)
        if "pr checks" in line:
            answer = self.answers.get("checks", [(True, "")])
            return answer.pop(0) if len(answer) > 1 else answer[0]
        if "pr view" in line:
            merged = any("pr merge" in call for call in self.calls) and self.answers.get(
                "merges", True
            )
            return True, json.dumps(
                {
                    "url": "https://example/pr/1",
                    "state": "MERGED" if merged else "OPEN",
                    "mergeCommit": {"oid": COMMIT} if merged else None,
                }
            )
        if "pr merge" in line:
            return self.answers.get("merge_response", (True, ""))
        return True, ""

    def did(self, part: str) -> bool:
        return any(part in call for call in self.calls)


def _merge(remote: Remote) -> repair_round.Merge:
    commands = repair_round.commit_commands("repair/t", "fix", ["src/core/types/golden.py"])
    return repair_round.merge_through_pull_request(
        remote, commands, "repair/t", sleep=lambda _seconds: None
    )


class TestMergingThroughAPullRequest:
    def test_a_green_pull_request_is_merged(self):
        remote = Remote()
        assert _merge(remote).commit == COMMIT
        order = [
            remote.calls.index(next(c for c in remote.calls if part in c))
            for part in (
                "git push --set-upstream",
                "gh pr create",
                "gh pr checks",
                "gh pr merge",
            )
        ]
        assert order == sorted(order)

    def test_a_red_pull_request_is_not_merged(self):
        remote = Remote(checks=[(False, "test fail")])
        result = _merge(remote)
        assert result.commit == "" and "test fail" in result.log
        assert not remote.did("pr merge")

    def test_checks_that_are_not_registered_yet_are_asked_again(self):
        missing = (False, "no checks reported on the 'repair/t' branch")
        assert _merge(Remote(checks=[missing, missing, (True, "")])).commit == COMMIT

    def test_checks_that_never_appear_do_not_merge(self):
        remote = Remote(checks=[(False, "no checks reported on the 'repair/t' branch")])
        assert _merge(remote).commit == ""
        assert not remote.did("pr merge")

    def test_the_state_of_the_pull_request_decides_not_the_exit_code(self):
        """병합됐는데 응답만 실패하면, 종료 코드로는 배포된 커밋을 놓친다."""
        assert _merge(Remote(merge_response=(False, "timeout"))).commit == COMMIT
        assert _merge(Remote(merges=False)).commit == ""


def test_reverting_goes_through_the_same_procedure_newest_first():
    remote = Remote()
    result = repair_round._revert_payload({"commits": ["old", "new"], "trace_id": "t"}, remote)

    assert result["action"] == "reverted" and result["commit"] == COMMIT
    assert remote.did("git revert --no-commit new old")
    assert remote.did("gh pr checks")


class TestDecidingTheNextStep:
    @pytest.fixture(autouse=True)
    def _no_ledger(self, monkeypatch):
        monkeypatch.setattr(
            repair_round, "audited_round", lambda *_a, **_k: contextlib.nullcontext({})
        )

    @staticmethod
    def _settle(monkeypatch, runs: dict[str, list], *, minutes: int = 20) -> dict[str, object]:
        monkeypatch.setattr(
            repair_round, "workflow_runs", lambda _run, workflow: runs.get(workflow[0], [])
        )
        state = {"commit": COMMIT, "merged_at": START.isoformat(), "attempts": 1}
        return repair_round._settle_payload(
            state, lambda _c: (True, ""), now=START + timedelta(minutes=minutes)
        )

    def test_a_verified_commit_stops(self, monkeypatch):
        runs = {
            "ci.yml": CI,
            "deploy-gcp.yml": [_run(4, 9)],
            "server-verify.yml": [_run(9, 12)],
        }
        assert self._settle(monkeypatch, runs)["action"] == "stop"

    def test_a_missing_result_waits_and_then_calls_a_human(self, monkeypatch):
        assert self._settle(monkeypatch, {})["action"] == "pending"
        assert self._settle(monkeypatch, {}, minutes=121)["action"] == "escalate"

    def test_an_unreadable_history_is_not_a_failed_deploy(self, monkeypatch):
        state = {"commit": COMMIT, "merged_at": START.isoformat()}
        result = repair_round._settle_payload(state, lambda _c: (False, "HTTP 502"), now=START)
        assert result["action"] == "pending" and "502" in str(result["evidence"])


def test_the_run_list_is_read_as_github_returns_it():
    item = {
        "headSha": COMMIT,
        "status": "in_progress",
        "conclusion": "",
        "createdAt": "2026-12-17T00:00:00Z",
        "updatedAt": "2026-12-17T00:01:00Z",
        "url": "u",
    }
    runs = repair_round.workflow_runs(lambda _c: (True, json.dumps([item])), ("ci.yml", "push"))
    assert runs[0].created_at == START and not runs[0].finished


@pytest.mark.parametrize("name", ["CI_WORKFLOW", "DEPLOY_WORKFLOW", "VERIFY_WORKFLOW"])
def test_the_workflows_it_asks_about_exist(name):
    """파일 이름이 바뀌면 조회가 계속 실패하고, 고리는 매번 시간 초과로 끝난다."""
    file, event = getattr(repair_round, name)
    path = repair_round.CRAWLING_ROOT / ".github" / "workflows" / file
    assert f"{event}:" in path.read_text(encoding="utf-8")
