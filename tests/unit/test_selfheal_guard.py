"""자동 수정안의 **경계** — 글이 아니라 코드로 막혀 있는지.

이 검사가 지키는 하나: 루프가 "고장을 고치는 것"보다 **"시험을 지우는 것"**이 쉬운 상태를
만들지 않는다. 그 상태가 되면 초록불만 남고 고장은 그대로다.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.selfheal import guard

CRAWLING_ROOT = Path(__file__).resolve().parents[2]


def _joined(*segments: str) -> str:
    """경로를 조각으로 짜 맞춘다 — 글자로 적으면 "인용한 경로가 실재하는가" 검사가 가짜
    경로를 없는 파일 인용으로 읽는다."""
    return "/".join(segments)


def _diff(path: str, *, removes: bool = True) -> str:
    body = "-old = 1\n+old = 2\n" if removes else "+added = 1\n"
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@\n{body}"


def test_an_ordinary_source_fix_is_allowed():
    verdict = guard.judge(_diff("src/collectors/job/saramin/parser.py"))

    assert verdict.allowed, verdict.reasons
    assert verdict.files == ("src/collectors/job/saramin/parser.py",)


@pytest.mark.parametrize(
    "segments",
    [
        ("scripts", "checks", "doc_format.py"),
        ("scripts", "check_doc_format.py"),
        ("scripts", "selfheal", "guard.py"),
        ("migrations", "0001_init.py"),
        ("src", "core", "types", "persistence", "raw", "saramin.py"),
        (".github", "workflows", "ci.yml"),
        ("pyproject.toml",),
        ("deploy", "observability.toml"),
    ],
)
def test_the_places_that_must_not_move_are_refused(segments: tuple[str, ...]):
    path = _joined(*segments)

    verdict = guard.judge(_diff(path))

    assert not verdict.allowed
    assert any(path in reason for reason in verdict.reasons)


def test_adding_a_test_is_allowed_but_deleting_one_is_not():
    """재현 시험을 **더하는** 것은 좋은 수정의 모양이다. 지우는 것은 관문을 지우는 일이다."""
    probe = _joined("tests", "unit", "test_probe.py")

    assert guard.judge(_diff(probe, removes=False)).allowed
    assert not guard.judge(_diff(probe, removes=True)).allowed


def test_a_patch_is_taken_whole_or_not_at_all():
    """부분 허용은 **아무도 설계하지 않은 변경**을 만든다."""
    fine = _joined("src", "api", "handlers.py")
    mixed = _diff(fine) + _diff(_joined("scripts", "checks", "scope.py"))

    verdict = guard.judge(mixed)

    assert not verdict.allowed
    assert fine in verdict.files, "허용된 쪽도 목록에는 있어야 한다"


def test_too_many_files_is_refused():
    """열 파일을 넘는 수정은 고장 수정이 아니라 설계 변경이고, 그것은 사람의 일이다."""
    many = "".join(
        _diff(_joined("src", "core", "services", f"module_{index}.py")) for index in range(11)
    )

    verdict = guard.judge(many)

    assert not verdict.allowed
    assert any("상한" in reason for reason in verdict.reasons)
    assert guard.MAX_FILES == 10


def test_something_that_is_not_a_diff_is_refused():
    """모델이 설명을 섞어 보내는 일이 있다 — 그것을 '변경 없음'으로 읽으면 통과한다."""
    verdict = guard.judge("이 고장은 파서의 정규식이 원인입니다. 다음을 고치세요…")

    assert not verdict.allowed
    assert verdict.files == ()


def test_every_forbidden_prefix_points_at_something_real():
    """없는 자리를 막아 두면 그 줄은 **아무것도 막지 못하는 규칙**이다."""
    for prefix, _why in guard.FORBIDDEN_PREFIXES:
        target = CRAWLING_ROOT / prefix
        if prefix.endswith("/"):
            assert target.is_dir(), prefix
        else:
            assert target.exists(), prefix
    for folder, name_prefix, _why in guard.FORBIDDEN_FILENAMES:
        assert (CRAWLING_ROOT / folder).is_dir(), folder
        assert list((CRAWLING_ROOT / folder).glob(f"{name_prefix}*")), name_prefix


def test_every_boundary_carries_its_reason():
    """이유 없는 금지는 다음 사람이 지운다 — 왜 있는지 모르는 줄이기 때문이다."""
    for prefix, why in (*guard.FORBIDDEN_PREFIXES, *guard.APPEND_ONLY_PREFIXES):
        assert why.strip(), prefix
    for folder, _name, why in guard.FORBIDDEN_FILENAMES:
        assert why.strip(), folder
