"""
연기 시험이 **운영과 같은 상한**에서 띄우는지 고정한다.

연기 시험의 값어치는 전부 여기에 달려 있다 — 상한이 운영보다 넉넉하면 "뜬다"는 결론이
배포에서는 성립하지 않는다. 그런데 두 값은 서로 다른 파일에 있어 **한쪽만 올려도 아무것도
실패하지 않는다.** 그래서 기계가 묶는다.
"""

from __future__ import annotations

import re
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
SMOKE = CRAWLING_ROOT / "scripts" / "smoke_image.sh"
DEPLOY = CRAWLING_ROOT / "scripts" / "gcp_deploy.sh"


def _default_of(path: Path, name: str) -> str:
    """`NAME="${OVERRIDE:-값}"` 꼴에서 기본값을 읽는다."""
    source = path.read_text(encoding="utf-8")
    match = re.search(rf'^{name}="\$\{{[A-Z_]+:-([^}}]+)\}}"', source, re.MULTILINE)
    assert match, f"{path.name}에서 {name}의 기본값을 찾지 못했다 — 이 확인이 공회전한다"
    return match.group(1)


def test_the_smoke_uses_the_production_memory_ceiling():
    """넉넉하게 띄우면 "뜬다"가 배포에서 성립하지 않는다."""
    assert _default_of(SMOKE, "MEMORY_LIMIT") == _default_of(DEPLOY, "API_MEMORY_LIMIT")


def test_the_smoke_blocks_swap():
    """맞바꿈을 열어 두면 상한을 넘겨도 느려지기만 해 **사고가 보이지 않는다.**"""
    source = SMOKE.read_text(encoding="utf-8")

    assert "--memory-swap=" in source


def test_the_smoke_checks_a_route_that_reaches_the_store():
    """`/health`는 저장소를 건드리지 않는다 — 그것만 보면 DB 배선이 깨져도 통과한다."""
    source = SMOKE.read_text(encoding="utf-8")

    assert "/health" in source
    assert "/activities" in source
