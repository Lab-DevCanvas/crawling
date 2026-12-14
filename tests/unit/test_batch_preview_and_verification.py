"""배치 미리보기가 쓰기나 유료 호출을 하지 않고 검증 실패가 전달되는지 확인한다."""

import sys
from unittest.mock import Mock

import mongomock
import pytest

from scripts import build_golden_set, verify_local
from src.api import deps
from src.infra import db


@pytest.mark.parametrize("mode", ["--dry-run", "--questions-only", "full"])
def test_empty_candidate_pool_never_requests_extraction(monkeypatch, mode, capsys):
    database = mongomock.MongoClient().db
    labeler = Mock()
    build = Mock(return_value=labeler)
    monkeypatch.setattr(db, "get_batch_db", lambda: database)
    monkeypatch.setattr(deps, "build_golden_labeler", build)
    monkeypatch.setattr(build_golden_set, "load_env_file", lambda: None)
    monkeypatch.setattr(
        sys, "argv", ["golden", "--limit", "1"] + ([] if mode == "full" else [mode])
    )
    if mode == "full":
        build_golden_set.main()
        assert "뽑기 호출 0회" in capsys.readouterr().out
    else:
        with pytest.raises(SystemExit) as stopped:
            build_golden_set.main()
        assert stopped.value.code == 0
        build.assert_not_called()
    assert not labeler.mock_calls
    assert database.evaluation_questions.count_documents({}) == int(mode != "--dry-run")
    assert database.evaluation_judgements.count_documents({}) == 0


@pytest.mark.parametrize("mode", ["list", "success", "failure", "missing"])
def test_local_verification_retains_failures_and_skips_install(monkeypatch, mode, capsys):
    steps = [
        verify_local.Step("test", "의존성 설치", "install"),
        verify_local.Step("test", "검사", "check"),
        verify_local.Step("test", "후속", "next"),
    ]
    monkeypatch.setattr(
        sys, "argv", ["verify", "--job", "test"] + (["--list"] if mode == "list" else [])
    )
    monkeypatch.setattr(verify_local, "read_steps", lambda job: [] if mode == "missing" else steps)
    run = Mock(side_effect=[Mock(returncode=int(mode == "failure")), Mock(returncode=0)])
    monkeypatch.setattr(verify_local.subprocess, "run", run)
    assert verify_local.main() == int(mode in ("failure", "missing"))
    output = capsys.readouterr()
    if mode in ("missing", "list"):
        run.assert_not_called()
    else:
        assert [c.args[0] for c in run.call_args_list] == ["check", "next"]
    if mode == "failure":
        assert "검사" in output.err
    if mode == "list":
        assert "건너뜀" in output.out
