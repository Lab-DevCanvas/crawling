"""이미지 정리가 복구·컨테이너 참조를 지키고 실패 시 삭제를 막는지 검증한다."""

from unittest.mock import MagicMock

import pytest

from scripts import cleanup_rag_images as policy


@pytest.fixture(autouse=True)
def isolated_state(monkeypatch, tmp_path):
    monkeypatch.setattr(policy, "STATE", tmp_path / "retired.json")


def image(number, *aliases):
    return {
        "Id": str(number),
        "Created": f"2026-10-{number:02d}T00:00:00Z",
        "RepoTags": [f"taco-rag-pilot:{number:040x}", *aliases],
    }


def running():
    return [
        {"Name": "/" + name, "Image": "8", "State": {"Running": True}} for name in policy.SERVICES
    ]


def images():
    return [image(n) for n in range(1, 8)] + [
        image(8, "taco-rag-pilot:local", "taco-rag-pilot:previous-release")
    ]


def test_preserves_recent_aliases_stopped_containers_and_other_repositories():
    items = images()
    items[0]["RepoTags"].append("taco-rag-pilot:manual-backup")
    items[1]["RepoTags"].append("another-service:latest")
    states = running() + [{"Image": "3", "State": {"Running": False}}]
    assert policy.candidates(items, states) == [f"taco-rag-pilot:{n:040x}" for n in [5, 4]]
    assert policy.candidates([{"Id": "x", "RepoTags": None}], []) == []


def test_requires_rollback_and_matching_running_services(monkeypatch):
    opener = MagicMock()
    opener.return_value.__enter__.return_value.status = 200
    monkeypatch.setattr(policy, "urlopen", opener)
    policy.verify(images(), running())
    for state in [False, True]:
        services = running()
        services[0]["State"]["Running"] = state
        services[0]["Image"] = "7"
        with pytest.raises(RuntimeError):
            policy.verify(images(), services)
    items = images()
    items[-1]["RepoTags"].remove("taco-rag-pilot:previous-release")
    with pytest.raises(RuntimeError, match="rollback"):
        policy.verify(items, running())
    opener.return_value.__enter__.return_value.status = 503
    with pytest.raises(RuntimeError, match="health"):
        policy.verify(images(), running())


def test_dry_run_never_removes(monkeypatch):
    monkeypatch.setattr(policy, "inventory", lambda: (images(), running()))
    monkeypatch.setattr(policy, "verify", lambda *args: None)
    command = MagicMock()
    monkeypatch.setattr(policy, "docker", command)
    policy.cleanup(apply=False)
    command.assert_not_called()


def test_rechecks_references_before_each_delete(monkeypatch):
    first = (images(), running())
    changed = (images(), running() + [{"Image": "5"}])
    inventory = MagicMock(side_effect=[first] + [changed] * 9)
    monkeypatch.setattr(policy, "inventory", inventory)
    monkeypatch.setattr(policy, "verify", lambda *args: None)
    command = MagicMock(return_value="removed")
    monkeypatch.setattr(policy, "docker", command)
    policy.cleanup(apply=True)
    assert command.call_args_list == [
        (("image", "rm", f"taco-rag-pilot:{n:040x}"),) for n in [4, 3, 2, 1]
    ]


def test_health_failure_blocks_all_deletions(monkeypatch):
    monkeypatch.setattr(policy, "inventory", lambda: (images(), running()))
    monkeypatch.setattr(policy, "verify", MagicMock(side_effect=RuntimeError("unhealthy")))
    command = MagicMock()
    monkeypatch.setattr(policy, "docker", command)
    with pytest.raises(RuntimeError):
        policy.cleanup(apply=True)
    command.assert_not_called()


def test_inventory_and_docker_errors(monkeypatch):
    command = MagicMock(side_effect=["a a", '[{"Id":"a"}]', "c", '[{"Image":"a"}]'])
    monkeypatch.setattr(policy, "docker", command)
    assert policy.inventory() == ([{"Id": "a"}], [{"Image": "a"}])
    command.side_effect = ["", ""]
    assert policy.inventory() == ([], [])


def test_resumes_scoped_dangling_cleanup_and_preserves_retained_revisions(monkeypatch):
    import json

    old = f"{1:040x}"
    current = f"{8:040x}"
    policy.STATE.write_text(json.dumps([old, current]))
    monkeypatch.setattr(policy, "inventory", lambda: (images()[5:], running()))
    monkeypatch.setattr(policy, "verify", lambda *args: None)
    command = MagicMock(return_value="reclaimed")
    monkeypatch.setattr(policy, "docker", command)
    policy.cleanup(apply=False)
    command.assert_not_called()
    policy.cleanup(apply=True)
    command.assert_called_once_with(
        "image", "prune", "--force", "--filter", f"label={policy.REVISION_LABEL}={old}"
    )


def test_container_revision_protects_intermediate_images():
    assert policy.protected_revisions(
        [], [{"Config": {"Labels": {policy.REVISION_LABEL: "abc"}}}]
    ) == {"abc"}


@pytest.mark.parametrize("state", ['["unknown"]', "{}", "[123]"])
def test_corrupt_retired_state_fails_closed(state):
    policy.STATE.write_text(state)
    with pytest.raises(ValueError):
        policy.retired_revisions()
