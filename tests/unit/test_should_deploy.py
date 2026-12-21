"""실제 배포 커밋 기준의 누적 변경·문서 전용·과거 CI 판정을 Git 저장소로 검증한다."""

import subprocess
from pathlib import Path

import pytest

from tests.shell import bash_path, tool_directory
from tests.unit.conftest import posix_bash, posix_shell_runs

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/should_deploy.sh"

# 이 파일의 모든 테스트가 셸 스크립트를 직접 돌린다 — 돌릴 수 없는 환경에서는 스크립트가
# 멀쩡해도 전부 빨간불이 되므로, 판정 근거를 한 자리에 두고 모듈 단위로 건너뛴다.
pytestmark = pytest.mark.skipif(
    not posix_shell_runs(), reason="이 환경에서는 bash로 POSIX 스크립트를 실행할 수 없다"
)


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


@pytest.fixture
def history(tmp_path):
    git(tmp_path, "init")
    git(tmp_path, "config", "user.email", "test@example.test")
    git(tmp_path, "config", "user.name", "Test")
    revisions = []
    for path, content in [
        ("app.txt", "base"),
        ("src/api/main.py", "change"),
        ("docs/README.md", "one"),
        ("docs/README.md", "two"),
    ]:
        file = tmp_path / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content, encoding="utf-8")
        git(tmp_path, "add", ".")
        git(tmp_path, "commit", "-m", "fixture")
        revisions.append(git(tmp_path, "rev-parse", "HEAD"))
    return tmp_path, revisions


def decide(repo, target, *running):
    return subprocess.run(
        [posix_bash(), str(SCRIPT), target, *running], cwd=repo, text=True, capture_output=True
    )


def test_doc_only_success_does_not_hide_undeployed_code(history):
    repo, (base, code, _, docs) = history
    assert decide(repo, docs, base, code, code).stdout == "deploy=true\n"
    assert decide(repo, docs, code, code, code).stdout == "deploy=false\n"


def test_each_container_and_unknown_revision_are_checked(history):
    repo, (base, code, _, docs) = history
    assert decide(repo, docs, code, code, base).stdout == "deploy=true\n"
    assert decide(repo, docs, code, "", code).stdout == "deploy=true\n"
    assert decide(repo, docs, "a" * 40).stdout == "deploy=true\n"
    assert decide(repo, docs, docs).stdout == "deploy=false\n"


def test_old_ci_cannot_roll_back_newer_running_revision(history):
    repo, (base, code, _, docs) = history
    assert decide(repo, code, base, docs, code).stdout == "deploy=false\n"


def test_divergent_history_fails_closed(history):
    repo, (base, _, _, docs) = history
    git(repo, "checkout", "--detach", base)
    (repo / "branch.txt").write_text("branch", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "divergent")
    assert decide(repo, docs, git(repo, "rev-parse", "HEAD")).returncode != 0


def test_bad_target_is_not_treated_as_document_only(history):
    repo, revisions = history
    assert decide(repo, "invalid", revisions[0]).returncode != 0
    assert decide(repo, "f" * 40, revisions[0]).returncode != 0


def test_workflow_reads_remote_labels_and_verifies_all_three(history, tmp_path):
    import yaml

    repo, (base, _, _, target) = history
    script_dir = repo / "scripts"
    script_dir.mkdir()
    (script_dir / "should_deploy.sh").write_text(
        SCRIPT.read_text(encoding="utf-8"), encoding="utf-8"
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    mocks = {
        "gcloud": """#!/usr/bin/env bash
set -eu
printf "Generating public/private key pair.\nSSH bootstrap output\n"
for arg in "$@"; do
  case "$arg" in --project=*) test "$arg" = '--project=test-project';; esac
done
for arg in "$@"; do
  case "$arg" in --command=*) exec bash -c "${arg#--command=}";; esac
done
exit 1
""",
        "sudo": '#!/usr/bin/env bash\nexec "$@"\n',
        "curl": "#!/usr/bin/env bash\nexit 0\n",
        "docker": """#!/usr/bin/env bash
set -eu
expected='DEPLOY_REVISION {{.State.Running}} {{index .Config.Labels "org.opencontainers.image.revision"}}'
if [ "${@: -1}" != "$expected" ]; then exit 2; fi
for arg in "$@"; do
  case "$arg" in
  taco-api|taco-workbench|taco-rag-pilot-api-1)
    printf 'DEPLOY_REVISION true %s\\n' "$RUNNING_SHA";;
  esac
done
""",
    }
    for name, source in mocks.items():
        file = bin_dir / name
        file.write_text(source, encoding="utf-8")
        file.chmod(0o755)
    steps = yaml.safe_load(
        (SCRIPT.parents[1] / ".github/workflows/deploy-gcp.yml").read_text(encoding="utf-8")
    )["jobs"]["deploy"]["steps"]
    decision = next(s["run"] for s in steps if s.get("id") == "changed")
    # **마지막 단계를 집지 않는다.** 실패를 알리는 단계(`if: failure()`)가 검증 뒤에 와야
    # 하므로(앞에 두면 검증이 실패했을 때 그 단계가 이미 지나가 있다) 마지막이 그것이다.
    # 이름으로 집는다 — 단계가 더 붙어도 집는 대상이 바뀌지 않는다.
    verify = next(s["run"] for s in steps if "리비전과 health 검증" in s.get("name", ""))
    output = tmp_path / "output"
    env = {
        # 대역 폴더를 bash가 쓸 수 있는 꼴로 바꾼다 — 파이썬이 준 `C:/...` 꼴은 파이썬이 직접
        # 띄운 bash에서 탐색되지 않아 **대역 대신 진짜 명령이 실행된다**. 그리고 좁힌
        # PATH에 `git`을 더한다(Windows에서는 POSIX 기본 경로에 없다).
        "PATH": f"{bash_path(bin_dir)}:{tool_directory('git')}:/usr/bin:/bin",
        "HEAD_SHA": target,
        "PROJECT_ID": " test-project\n",
        "RUNNING_SHA": base,
        "GITHUB_OUTPUT": str(output),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
    }
    subprocess.run([posix_bash(), "-c", decision], cwd=repo, env=env, check=True)
    assert output.read_text(encoding="utf-8") == "deploy=true\n"
    assert subprocess.run([posix_bash(), "-c", verify], cwd=repo, env=env).returncode != 0
    env["RUNNING_SHA"] = target
    subprocess.run([posix_bash(), "-c", verify], cwd=repo, env=env, check=True)
    # 같은 커밋이 이미 돌면 배포하지 않지만, 손으로 깨우면 새 비밀값을 읽도록 다시 띄운다.
    for redeploy, expected in (("false", "deploy=false\n"), ("true", "deploy=true\n")):
        output.unlink()
        subprocess.run(
            [posix_bash(), "-c", decision], cwd=repo, env={**env, "REDEPLOY": redeploy}, check=True
        )
        assert output.read_text(encoding="utf-8") == expected
    output.unlink()
    subprocess.run([posix_bash(), "-c", decision], cwd=repo, env=env, check=True)
    assert output.read_text(encoding="utf-8") == "deploy=false\n"


def test_maintenance_unit_change_triggers_deployment(history):
    repo, revisions = history
    service = repo / "deploy/rag-maintenance/taco-rag-cleanup.service"
    service.parent.mkdir(parents=True)
    service.write_text("[Service]\nExecStart=python3 cleanup.py\n")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "maintenance")
    assert decide(repo, git(repo, "rev-parse", "HEAD"), revisions[-1]).stdout == "deploy=true\n"
