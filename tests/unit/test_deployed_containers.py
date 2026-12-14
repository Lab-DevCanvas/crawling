"""
배포되는 컨테이너 목록과 **그 목록을 쓰는 네 자리**가 어긋나지 않는지 본다.

## 왜 이 확인이 필요한가

컨테이너가 하나일 때는 배포 스크립트·배포 검증·상시 검증·앞단 설정이 각자 이름을 적어 두어도
어긋날 일이 없었다. 둘이 되는 순간 어긋난다 — 배포 검증은 실행 중인 컨테이너의 **수를 숫자로
박아** 두고 있었고, 그래서 새 컨테이너가 **아예 뜨지 않아도 전부 초록**이었다. 숫자가 아니라
목록을 세면 그 실패가 드러난다.

여기서 고정하는 것은 "어떻게 띄우는가"가 아니라 **목록과 배선이 같은 것을 말하는가**다.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.shared.config.containers import CONTAINERS, on_machine, revision_checked

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
API_MACHINE = "taco-crawling-vm"


def _text(relative: str) -> str:
    return (CRAWLING_ROOT / relative).read_text(encoding="utf-8")


def test_every_container_name_is_unique():
    """이름이 겹치면 배포가 서로의 컨테이너를 지운다."""
    names = [container.name for container in CONTAINERS]

    assert len(names) == len(set(names))


@pytest.mark.parametrize(
    "container", [c for c in on_machine(API_MACHINE) if c.app], ids=lambda c: c.name
)
def test_the_deploy_script_runs_each_container_on_the_api_machine(container):
    """목록에 있는데 배포 스크립트가 띄우지 않으면, 그 컨테이너는 영원히 뜨지 않는다."""
    script = _text("scripts/gcp_deploy.sh")

    assert container.name in script
    assert str(container.port) in script
    assert container.memory_env is not None and container.memory_env in script


def test_the_deploy_script_binds_loopback_only_containers_to_loopback():
    """바깥에 열면 앞단을 우회하는 입구가 하나 더 생기고, 그 입구에는 요청 크기·시간 제한이 없다."""
    script = _text("scripts/gcp_deploy.sh")

    for container in on_machine(API_MACHINE):
        if not container.loopback_only or container.port is None:
            continue
        assert "-p 127.0.0.1:" in script, (
            f"{container.name}을 loopback에만 묶는 바인딩이 배포 스크립트에 없다"
        )
        assert f"-p {container.port}:{container.port}" not in script, (
            f"{container.name}의 포트가 바깥에 열려 있다 — 앞단을 우회하는 입구가 된다"
        )


def test_the_deploy_workflow_inspects_every_revision_checked_container():
    """하나를 빠뜨리면 그 컨테이너가 낡거나 죽어도 배포 검증이 초록으로 끝난다."""
    workflow = _text(".github/workflows/deploy-gcp.yml")

    for container in revision_checked():
        assert container.name in workflow, f"{container.name}을 배포 검증이 보지 않는다"


def test_the_deploy_workflow_counts_the_containers_it_expects():
    """수를 세지 않으면 컨테이너가 하나 빠져도 그 단계가 통과한다."""
    workflow = _text(".github/workflows/deploy-gcp.yml")

    assert f"-ne {len(revision_checked())}" in workflow


def test_the_front_door_routes_every_public_path():
    """공개 경로가 앞단 설정에 없으면 바깥에서 닿을 길이 없다."""
    config = _text("deploy/api-https/api.conf.template")

    for container in CONTAINERS:
        if container.public_path is None or container.machine != API_MACHINE:
            continue
        assert f"127.0.0.1:{container.port}" in config, (
            f"{container.name}({container.port})로 넘기는 자리가 앞단 설정에 없다"
        )
        if container.public_path != "/":
            assert container.public_path in config


def test_the_standing_verification_knocks_on_every_container_it_can_reach(monkeypatch):
    """상시 검증이 목록을 **순회**하는지 본다 — 하나만 두드리면 다른 하나의 죽음이 조용하다.

    루프백에만 열린 컨테이너는 두드리지 않는다. 바깥에서는 그 경로가 없어(운영 포트로는 404,
    앞단으로는 TLS가 없어 301) 컨테이너가 멀쩡해도 반드시 실패했고, 거짓 실패는 놓친 실패만큼
    해롭다 — 이 결과로 배포를 되돌리는 자리가 있어서 멀쩡한 배포가 되돌려진다.
    """
    import httpx

    from scripts import verify_deployment

    knocked: list[str] = []

    class _Response:
        status_code = 200
        text = ""

    def _record(url: str, **_: object) -> _Response:
        knocked.append(url)
        return _Response()

    monkeypatch.setattr(httpx, "get", _record)
    verify_deployment.check_health()

    expected = {
        f"{container.public_path.rstrip('/')}/health"
        for container in CONTAINERS
        if container.public_path is not None and not container.loopback_only
    }
    assert {url.replace(verify_deployment.API_BASE_URL, "") for url in knocked} == expected
    assert expected, "두드릴 대상이 하나도 없으면 이 검증은 아무것도 지키지 않는다"
    for container in CONTAINERS:
        if container.loopback_only and container.public_path:
            assert f"{container.public_path.rstrip('/')}/health" not in expected


def test_the_front_door_routes_the_path_without_a_trailing_slash():
    """화면 경로는 `/workbench`이고 앱은 `/workbench/`를 그쪽으로 되돌린다.

    슬래시 없는 자리가 없으면 그 되돌림이 운영 앱으로 가서 404가 된다 — 팀원이 받는 주소에서
    바로 드러나는 종류의 실패다.
    """
    config = _text("deploy/api-https/api.conf.template")

    for container in CONTAINERS:
        path = container.public_path
        if path is None or path == "/" or container.machine != API_MACHINE:
            continue
        bare = path.rstrip("/")
        assert f"location = {bare} " in config or f"location = {bare}\n" in config, (
            f"{bare}(슬래시 없는 주소)를 넘기는 자리가 앞단 설정에 없다"
        )
