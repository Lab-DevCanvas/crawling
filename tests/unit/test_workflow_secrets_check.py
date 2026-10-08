"""`scripts/checks/workflow_secrets.py`가 저장소 비밀값 직접 사용을 실제로 잡는지 확인한다.

이 검사가 막으려는 것은 "값이 두 곳에 사는 상태"다. 새 워크플로를 쓰는 사람은 기존 것을 복사해
시작하므로, 거기 비밀값을 직접 꺼내 쓰는 줄이 있으면 그대로 퍼진다 — 통과만 확인하면 아무것도
안 잡는 검사기도 초록불을 낸다.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.checks import workflow_secrets


def _workflow(root: Path, name: str, body: str) -> None:
    directory = root / ".github" / "workflows"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_text(body, encoding="utf-8")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """허용된 비밀값만 쓰는 최소 저장소."""
    allowed = "\n".join(f"  X: ${{{{ secrets.{name} }}}}" for name in workflow_secrets.ALLOWED)
    _workflow(tmp_path, "deploy.yml", f"on: push\nenv:\n{allowed}\n")
    return tmp_path


def test_allowed_secrets_only_is_clean(repo: Path):
    assert workflow_secrets.find_violations(repo) == []


def test_a_directly_used_secret_is_caught(repo: Path):
    """비밀값 저장소에 둬야 하는 값을 워크플로가 직접 꺼내 쓰는 모양 — 이 검사의 존재 이유다."""
    _workflow(repo, "verify.yml", "on: push\nenv:\n  M: ${{ secrets.MONGODB_URI }}\n")
    violations = workflow_secrets.find_violations(repo)
    assert any("verify.yml" in v and "MONGODB_URI" in v for v in violations)


def test_the_violation_names_the_file_so_it_can_be_found(repo: Path):
    _workflow(repo, "a.yml", "on: push\nenv:\n  K: ${{ secrets.SOME_KEY }}\n")
    _workflow(repo, "b.yml", "on: push\nenv:\n  K: ${{ secrets.SOME_KEY }}\n")
    violation = next(v for v in workflow_secrets.find_violations(repo) if "SOME_KEY" in v)
    assert "a.yml" in violation and "b.yml" in violation


def test_the_automatic_token_is_not_a_violation(repo: Path):
    """실행마다 자동 발급되는 값은 사람이 등록하는 비밀값이 아니다."""
    _workflow(repo, "c.yml", "on: push\nenv:\n  T: ${{ secrets.GITHUB_TOKEN }}\n")
    assert workflow_secrets.find_violations(repo) == []


def test_an_allowed_entry_nobody_uses_is_reported(repo: Path):
    """쓰지 않게 된 허용 항목이 남으면 목록이 실제와 어긋나고, 저장소에도 죽은 비밀값이 남는다."""
    (repo / ".github" / "workflows" / "deploy.yml").write_text("on: push\n", encoding="utf-8")
    violations = workflow_secrets.find_violations(repo)
    assert len(violations) == len(workflow_secrets.ALLOWED)
    assert all("목록에서 지우고" in v for v in violations)


def test_missing_workflow_directory_is_not_a_violation(tmp_path: Path):
    """워크플로가 없는 저장소에서 검사기가 터지면 다른 저장소에 재사용할 수 없다."""
    assert workflow_secrets.find_violations(tmp_path) == []


@pytest.mark.parametrize("reason", workflow_secrets.ALLOWED.values())
def test_every_allowed_entry_carries_a_real_reason(reason: str):
    assert len(reason) > 20


def test_the_real_repository_is_clean():
    assert workflow_secrets.find_violations(Path(__file__).resolve().parents[2]) == []


def test_lowercase_secret_names_are_caught(repo: Path):
    """저장소 비밀값 이름은 대문자가 강제되지 않는다 — 대문자만 보면 소문자 이름이 빠져나간다."""
    _workflow(repo, "lower.yml", "on: push\nenv:\n  T: ${{ secrets.myToken }}\n")
    violations = workflow_secrets.find_violations(repo)
    assert any("myToken" in v for v in violations)


def test_file_names_containing_the_word_are_not_violations(repo: Path):
    """`secrets.` 뒤를 아무 데서나 집으면 파일 이름까지 비밀값으로 읽는다 — 실제로 오탐이 났다."""
    _workflow(
        repo,
        "runs.yml",
        "on: push\njobs:\n  a:\n    steps:\n"
        "      - run: python scripts/check_workflow_secrets.py\n",
    )
    assert workflow_secrets.find_violations(repo) == []
