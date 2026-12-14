"""정상 RAG 배포의 오래된 커밋 태그와 해당 커밋의 미사용 중간 이미지를 정리한다.

실행: sudo python3 scripts/cleanup_rag_images.py [--apply]
로직: 이 파일. 기본은 계획 출력이며 Docker 조회/health 실패 시 삭제하지 않는다.
"""

import argparse
import json
import re
import subprocess
from pathlib import Path
from urllib.request import urlopen

REPOSITORY = "taco-rag-pilot"
STATE = Path("/var/lib/taco-rag-maintenance/retired-revisions.json")
REVISION_LABEL = "org.opencontainers.image.revision"
#: 정리 전에 **살아 있어야 하는** 컨테이너. 하나라도 아니면 아무것도 지우지 않는다 — 고장 중에
#: 이미지를 지우면 되돌릴 자리가 사라진다.
#:
#: 이 목록은 `src/shared/config/containers.py`의 사본이다. 그 모듈을 불러오지 않는 이유: 이
#: 파일은 그 기계의 `/opt/taco-rag-maintenance/`에 홀로 올라가고 거기에는 이 저장소가 없다.
#: 사본이 어긋나는 것은 `tests/unit/test_cleanup_rag_images.py`가 막는다 — 전에 상시 색인
#: 워커를 내렸을 때 이 줄이 그대로 남아, 배포가 **끝까지 성공한 뒤 마지막 한 줄에서** 실패했다.
SERVICES = ("taco-rag-pilot-api-1",)


def docker(*args: str) -> str:
    return subprocess.check_output(["docker", *args], text=True).strip()


def inventory() -> tuple[list[dict], list[dict]]:
    ids = docker("image", "ls", "--quiet", "--no-trunc", REPOSITORY).split()
    images = json.loads(docker("image", "inspect", *sorted(set(ids)))) if ids else []
    containers = docker("ps", "-aq").split()
    states = json.loads(docker("inspect", *containers)) if containers else []
    return images, states


def candidates(images: list[dict], containers: list[dict]) -> list[str]:
    """최근 3개 커밋과 모든 컨테이너·별칭의 이미지 ID를 보호한다."""
    protected = {c["Image"] for c in containers}
    commits = []
    for image in images:
        for tag in image.get("RepoTags") or []:
            if tag.startswith(REPOSITORY + ":") and re.fullmatch(
                "[0-9a-f]{40}", tag.split(":")[-1]
            ):
                commits.append((image["Created"], tag, image["Id"]))
            else:
                protected.add(image["Id"])
    commits.sort(reverse=True)
    protected.update(image_id for _, _, image_id in commits[:3])
    return [tag for _, tag, image_id in commits if image_id not in protected]


def verify(images: list[dict], containers: list[dict]) -> None:
    tags = {tag: image["Id"] for image in images for tag in image.get("RepoTags") or []}
    current = tags[REPOSITORY + ":local"]
    if REPOSITORY + ":previous-release" not in tags:
        raise RuntimeError("rollback image missing")
    for name in SERVICES:
        service = next(c for c in containers if c["Name"] == "/" + name)
        if not service["State"]["Running"] or service["Image"] != current:
            raise RuntimeError("service stopped or deployment in progress")
    with urlopen("http://127.0.0.1:8001/health", timeout=10) as response:
        if response.status != 200:
            raise RuntimeError("health failed")


def retired_revisions() -> set[str]:
    values = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else []
    if not isinstance(values, list) or any(
        not isinstance(value, str) or not re.fullmatch("[0-9a-f]{40}", value) for value in values
    ):
        raise ValueError("invalid retired revision state")
    return set(values)


def protected_revisions(images: list[dict], containers: list[dict]) -> set[str]:
    protected = set()
    for item in [*images, *containers]:
        revision = (item.get("Config", {}).get("Labels") or {}).get(REVISION_LABEL)
        if revision:
            protected.add(revision)
        for tag in item.get("RepoTags") or []:
            if re.fullmatch("[0-9a-f]{40}", tag.split(":")[-1]):
                protected.add(tag.split(":")[-1])
    return protected


def cleanup(*, apply: bool) -> None:
    images, containers = inventory()
    verify(images, containers)
    planned = candidates(images, containers)
    retired = retired_revisions()
    print(json.dumps({"apply": apply, "remove_tags": planned}, ensure_ascii=False), flush=True)
    if apply:
        for tag in planned:
            images, containers = inventory()
            verify(images, containers)
            if tag in candidates(images, containers):
                # 태그 삭제 후 중단돼도 다음 실행에서 잔여 중간 이미지를 정리한다.
                retired.add(tag.split(":")[-1])
                STATE.parent.mkdir(parents=True, exist_ok=True)
                temporary = STATE.with_suffix(".tmp")
                temporary.write_text(json.dumps(sorted(retired)))
                temporary.replace(STATE)
                print(docker("image", "rm", tag), flush=True)
    for revision in sorted(retired):
        images, containers = inventory()
        verify(images, containers)
        if revision in protected_revisions(images, containers):
            continue
        print(json.dumps({"prune_retired_revision": revision, "apply": apply}), flush=True)
        if apply:
            # -a 없이 이 커밋 라벨의 dangling 이미지만. Docker도 컨테이너 참조를 보호한다.
            print(
                docker(
                    "image", "prune", "--force", "--filter", f"label={REVISION_LABEL}={revision}"
                ),
                flush=True,
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    # `fcntl`을 여기서 들여온다 — 이 잠금은 리눅스 서버에서만 쓰지만, 모듈 최상단에서 들여오면
    # 그 모듈을 **불러오기만 해도** 다른 운영체제에서 실패한다. 실제로 그 때문에 Windows에서
    # 테스트 수집이 통째로 중단돼 `pytest`가 아무것도 돌지 않았다 — 판정 로직은 운영체제와
    # 무관하므로 그 로직을 확인하는 일까지 막을 이유가 없다.
    import fcntl

    with Path("/run/taco-rag-maintenance.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        cleanup(apply=args.apply)


if __name__ == "__main__":
    main()
