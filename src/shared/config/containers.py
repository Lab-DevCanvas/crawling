"""
배포되는 컨테이너의 **단일 출처** — 이름·기계·포트·메모리 상한·공개 경로.

역할/범위: 값만 갖는다. 띄우는 일은 배포 스크립트가, 확인하는 일은 배포 워크플로와 상시 검증이
한다. 이 모듈은 그 셋이 **같은 목록을 순회**하게 만드는 자리다.

## 왜 목록이 필요한가

컨테이너가 하나일 때는 배포 스크립트·배포 검증·이미지 스모크·상시 검증이 각자 그 이름을 적어
두어도 어긋날 일이 없었다. 둘이 되는 순간 어긋난다 — 배포 검증은 실행 중인 컨테이너의 수를
**숫자로 박아** 두고 있었고, 그래서 **새 컨테이너가 아예 뜨지 않아도 전부 초록이었다.** 숫자가
아니라 목록을 세면 그 실패가 드러난다.

## 왜 `src/shared`인가

배포에 쓰는 값이지만 읽는 쪽이 셸·워크플로·시험이라, "읽어서 값으로 바꾸는 일"만 하는 자리가
맞다. 도메인도 저장 기술도 모른다. 셸과 워크플로는 이 파일을 직접 읽지 않고, **시험이 그 셋과
이 목록이 어긋나지 않는지 본다** — 셸에서 파이썬을 부르게 하면 배포가 파이썬 환경에 묶인다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final


@dataclass(frozen=True)
class DeployedContainer:
    """배포된 컨테이너 하나."""

    name: str
    #: 이 컨테이너가 도는 기계 이름.
    machine: str
    #: `uvicorn` 대상. ASGI 앱이 아니면 None.
    app: str | None = None
    #: 기계 안에서 `/health`를 받는 포트. 없으면 None.
    port: int | None = None
    #: 메모리 상한(`docker run --memory`). 선언하지 않으면 None.
    memory_env: str | None = None
    #: 바깥에 열리지 않고 **loopback에만** 묶이는가. 참이면 nginx를 거쳐야만 닿는다.
    loopback_only: bool = False
    #: nginx가 이 경로를 이 컨테이너로 넘긴다. 없으면 바깥에서 닿는 경로가 없다.
    public_path: str | None = None
    #: 배포 검증이 **이미지 리비전을 대조**하는 대상인가.
    revision_checked: bool = True


#: 지금 배포되는 컨테이너 전부. 더하거나 지우면 배포 스크립트·배포 검증·상시 검증이 함께
#: 바뀌어야 하고, 그것을 `tests/unit/test_deployed_containers.py`가 본다.
#:
#: 여기서 **빠진 것**: 상시 색인 워커(`taco-rag-pilot-sync-worker-1`). 색인을 깨우는 자리가
#: 수집 회차에 매달린 DAG로 옮겨져 배포가 그 컨테이너를 내린다 — 목록에 남겨 두면 배포 검증이
#: 매번 "없는 컨테이너"로 실패한다. 되돌리려면 `dags/index_changes.py`의 멈춤 값과 배포
#: 스크립트를 함께 되돌리고 이 항목을 다시 넣는다(그 배타는 검사기가 본다).
CONTAINERS: Final[tuple[DeployedContainer, ...]] = (
    DeployedContainer(
        name="taco-api",
        machine="taco-crawling-vm",
        app="src.api.main:app",
        port=8000,
        memory_env="API_MEMORY_LIMIT",
        public_path="/",
    ),
    DeployedContainer(
        name="taco-redis",
        memory_env="REDIS_MEMORY_LIMIT",
        machine="taco-crawling-vm",
        revision_checked=False,
    ),
    DeployedContainer(
        name="taco-workbench",
        machine="taco-crawling-vm",
        app="src.api.workbench:app",
        port=8002,
        memory_env="WORKBENCH_MEMORY_LIMIT",
        # 바깥에 열지 않는다. 열면 nginx를 우회하는 입구가 하나 더 생기고, 그 입구에는 운영
        # API에 걸어 둔 요청 크기·시간 제한이 없다.
        loopback_only=True,
        public_path="/workbench/",
    ),
    DeployedContainer(
        name="taco-rag-pilot-api-1",
        machine="taco-rag-pilot-vm",
        app="src.api.main:app",
        port=8001,
    ),
    DeployedContainer(
        name="taco-airflow",
        machine="taco-airflow-vm",
        port=8080,
        memory_env="AIRFLOW_MEMORY_LIMIT",
        # 리비전을 컨테이너 라벨로 보지 않는다 — 그 기계는 배포가 적어 둔 파일을 읽어 확인한다.
        revision_checked=False,
    ),
)


def on_machine(machine: str) -> tuple[DeployedContainer, ...]:
    """그 기계에서 도는 컨테이너."""
    return tuple(container for container in CONTAINERS if container.machine == machine)


def revision_checked() -> tuple[DeployedContainer, ...]:
    """배포 검증이 리비전을 대조하는 컨테이너."""
    return tuple(container for container in CONTAINERS if container.revision_checked)
