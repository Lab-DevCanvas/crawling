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


# --- 거부 목록만으로는 막히지 않던 것들 ---------------------------------------------
#
# 아래는 전부 **실제로 통과했던** 수정안이다. 금지할 것은 끝이 없고 손댈 곳은 작으므로,
# 판정은 허용 목록으로 뒤집었다. 각 줄은 그 뒤집음이 되돌려지지 않게 한다.


def _deletion(path: str) -> str:
    """파일을 지우는 diff. `+++ /dev/null`이 그 표시다."""
    return (
        f"diff --git a/{path} b/{path}{chr(10)}deleted file mode 100644{chr(10)}"
        f"--- a/{path}{chr(10)}+++ /dev/null{chr(10)}@@{chr(10)}-def test_x():{chr(10)}"
    )


def test_deleting_a_test_file_is_refused():
    """지워진 파일은 `+++ b/…` 머리말을 갖지 않아 파일별 블록이 비고, 그 빈 블록이 "지운 줄이
    없다"로 읽혔다. 그래서 **시험을 지우는 수정안이 통과했다** — 이 루프의 유일한 관문이
    사라지는데 화면은 초록이다."""
    verdict = guard.judge(_deletion(_joined("tests", "unit", "test_probe.py")))

    assert not verdict.allowed
    assert any("지운다" in reason for reason in verdict.reasons)


@pytest.mark.parametrize(
    ("segments", "why"),
    [
        (("tests", "conftest.py"), "시험 전체의 조립 — 한 줄로 수집이 멈춘다"),
        (("requirements.txt",), "다음 이미지에 실릴 의존성"),
        (("Dockerfile",), "이미지가 만들어지는 자리"),
        (("alembic.ini",), "마이그레이션 설정"),
        ((".github", "actions", "setup", "action.yml"), "관문이 쓰는 동작"),
        (("src", "shared", "secret_scrub.py"), "모든 로그의 비밀값 가리기"),
        (("scripts", "orchestration", "notifications.py"), "루프가 사람에게 말하는 유일한 길"),
        (("cron", "whatever.sh"), "기계가 때마다 돌리는 자리"),
    ],
)
def test_a_place_outside_the_allowed_roots_is_refused(segments, why):
    """`why`는 사람이 읽기 위한 것이다 — 왜 이 자리가 위험한지."""
    assert not guard.judge(_diff(_joined(*segments), removes=False)).allowed, why


def test_a_path_that_leaves_the_repository_is_refused():
    """`..`를 접두사 비교는 보지 못한다. 홈 폴더의 셸 설정까지 닿았다."""
    escape = _joined("..", "..", "..", "home", "user", ".bashrc")

    assert not guard.judge(_diff(escape, removes=False)).allowed


def test_a_new_file_in_tests_must_be_a_test():
    """ "`tests/` 아래는 더하기만 허용"으로는 부족하다. 이미 있는 조립 파일에 한 줄을
    더하기만 해도 수집이 멈추고, 그러면 "시험이 통과했다"가 참이 되면서 고장은 남는다.
    """
    helper = _joined("tests", "unit", "helpers.py")

    assert not guard.judge(_diff(helper, removes=False)).allowed


def test_an_ordinary_fix_and_a_new_regression_test_still_pass():
    """막는 쪽만 보면 **아무것도 통과하지 않는 관문**을 만들기 쉽다. 그 관문은 루프를 죽은
    기능으로 만들고, 죽은 것은 아무도 고치지 않는다."""
    fix = _diff(_joined("src", "collectors", "job", "saramin", "parser.py"))
    added = _diff(_joined("tests", "unit", "test_regression_probe.py"), removes=False)

    assert guard.judge(fix).allowed
    assert guard.judge(added).allowed


def test_the_prompt_and_the_guard_say_the_same_thing():
    """프롬프트가 관문보다 느슨하면 모델이 거절될 수정안을 계속 만들고, 그 왕복은 **돈으로**
    계산된다. 느슨한 쪽이 프롬프트라는 것은 조용히 드러나지 않는다."""
    from scripts.selfheal import propose

    for prefix in guard.ALLOWED_PREFIXES:
        assert prefix in propose.RULES, f"프롬프트가 허용 자리({prefix})를 적지 않았다"
    for forbidden, _why in guard.FORBIDDEN_FILES:
        assert forbidden in propose.RULES, f"프롬프트가 금지 파일({forbidden})을 적지 않았다"
