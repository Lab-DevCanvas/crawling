"""
배포가 쌓이는 이미지를 **정리하는지** 고정한다.

왜 필요한가: 회차 배포 스크립트는 배포마다 `taco-rag-pilot:<커밋>` 태그를 새로 만들고 지우지
않았다. 쌓이는 것을 아무것도 막지 않아 이미지가 서른일곱 개까지 늘고, 19GB 디스크에 1.4GB만
남았다. 그 상태로는 **다음 배포의 이미지 빌드가 실패할 수 있다.**

문서에는 "이미지와 빌드 캐시가 쌓이면 배포가 실패할 수 있다"는 경고가 이미 있었다. 경고만 있고
**보는 기계가 없어서** 그 일이 실제로 일어났다. 이 확인이 그 경고를 관문으로 바꾼다.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

CRAWLING_ROOT = Path(__file__).resolve().parents[2]

#: 배포마다 **회차 이름으로 태그를 새로 만드는** 스크립트들. 쌓이는 쪽이 여기다.
TAGGING_DEPLOYS = ("gcp_deploy_rag.sh",)

#: 지워지면 되돌릴 수 없는 태그들.
PROTECTED_TAGS = ("local", "previous-release")


def _source(name: str) -> str:
    path = CRAWLING_ROOT / "scripts" / name
    assert path.is_file(), f"{name}이 없다 — 이 확인이 공회전한다"
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize("script", TAGGING_DEPLOYS)
def test_a_tagging_deploy_removes_stale_images(script):
    """정리하지 않으면 **쌓이는 것을 아무것도 막지 않는다.**"""
    source = _source(script)

    assert "docker image rm" in source, (
        f"{script}이 옛 회차 이미지를 지우지 않는다 — 디스크가 차면 다음 배포가 실패한다"
    )


@pytest.mark.parametrize("script", TAGGING_DEPLOYS)
def test_the_retention_count_is_declared_in_one_place(script):
    """숫자가 흩어지면 바꿀 때 한쪽만 바뀌고, 그러면 의도와 실제가 갈린다."""
    source = _source(script)
    match = re.search(r'^IMAGE_RETENTION="\$\{[A-Z_]+:-(\d+)\}"', source, re.MULTILINE)

    assert match, f"{script}에 보존 개수 선언이 없다"
    assert int(match.group(1)) >= 2, (
        "되돌릴 여유가 없다 — 지금 도는 것 말고 적어도 하나는 남겨야 한다"
    )


@pytest.mark.parametrize("script", TAGGING_DEPLOYS)
def test_the_rollback_tags_are_never_pruned(script):
    """`:previous-release`를 지우면 **되돌릴 것이 사라진다.**"""
    source = _source(script)

    for tag in PROTECTED_TAGS:
        assert tag in source, f"{script}이 `{tag}`를 다루지 않는다"
    # 정리 대상에서 빼는 자리에 두 태그가 함께 적혀 있어야 한다.
    assert re.search(r"grep -vE '\^\([^']*local[^']*previous-release[^']*\)", source), (
        f"{script}의 정리가 되돌리기 태그를 제외하지 않는다"
    )


@pytest.mark.parametrize("script", TAGGING_DEPLOYS)
def test_pruning_happens_after_the_rollback_window(script):
    """되돌릴 가능성이 남은 동안 지우면 되돌릴 것이 사라진다 — **순서가 내용이다.**"""
    source = _source(script)
    rollback = source.index("previous-release taco-rag-pilot:local")
    pruning = source.index("docker image rm")

    assert rollback < pruning, (
        f"{script}이 되돌리기 경로보다 **먼저** 지운다 — 되돌릴 것이 사라진다"
    )
