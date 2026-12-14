"""자동 수정안의 **경계** — 글이 아니라 코드로 막혀 있는지.

이 검사가 지키는 하나: 루프가 "고장을 고치는 것"보다 **"시험을 지우는 것"**이 쉬운 상태를
만들지 않는다. 그 상태가 되면 초록불만 남고 고장은 그대로다.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from scripts.selfheal import guard

CRAWLING_ROOT = Path(__file__).resolve().parents[2]


NEWLINE = chr(10)

#: 가리기 코드가 사는 파일의 이름. 경로를 글자로 적으면 경로 검사가 실재하지 않는 인용으로
#: 보므로, 아래 시험들은 거부 목록에서 경로를 **만들어 낸다**.
SCRUB_FILE = "secret" + "_scrub.py"

#: 시험이 쓰는 **없는 경로들.** 글자로 적으면 문서·주석의 경로 실재 검사가 이것을 없는 파일
#: 인용으로 읽는다 — 그 검사는 옳고, 이 경로들은 실재하지 않아야 한다.
KEEP = ("tests", "unit", "test_keep.py")
DUMPED = ("src", "infra", "dumped.py")
DECOY = ("src", "infra", "decoy.py")
LINK = ("src", "infra", "link.py")
PROBE = ("src", "infra", "x.py")


def _joined(*segments: str) -> str:
    """경로를 조각으로 짜 맞춘다 — 글자로 적으면 "인용한 경로가 실재하는가" 검사가 가짜
    경로를 없는 파일 인용으로 읽는다."""
    return "/".join(segments)


def _diff(path: str, *, removes: bool = True) -> str:
    """시험용 diff 하나. **훅 머리말의 범위를 제대로 적는다.**

    범위를 비워 두었던 동안(`@@`만), 판정은 통과하는데 `git apply`가 세는 삭제 줄 수는 0이었다
    — 그래서 "시험을 지우는 수정안은 거절한다"는 시험이 **지워지지 않는 diff로** 통과했다.
    관문이 적용하는 도구에게 물어보게 바꾸자마자 그 어긋남이 드러났다.
    """
    head = f"diff --git a/{path} b/{path}{NEWLINE}--- a/{path}{NEWLINE}+++ b/{path}{NEWLINE}"
    if removes:
        return head + f"@@ -1 +1 @@{NEWLINE}-old = 1{NEWLINE}+old = 2{NEWLINE}"
    return head + f"@@ -0,0 +1 @@{NEWLINE}+added = 1{NEWLINE}"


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
    """프롬프트와 관문이 **서로 양쪽으로** 같아야 한다.

    한쪽만 보던 동안: 관문에서 자리를 **빼도** 프롬프트는 그 자리를 계속 광고했고 시험은
    초록이었다. 그러면 모델은 거절될 수정안을 계속 만들고, 그 왕복은 **돈으로** 계산된다 —
    이 루프의 예산은 월 3만원이다.

    파일 수 상한도 같은 이유로 글자로 적지 않고 값에서 만든다.
    """
    from scripts.selfheal import propose

    advertised = set(re.findall(r"`([a-z_./]+/)`", propose.RULES))
    assert advertised == set(guard.ALLOWED_PREFIXES), (
        f"프롬프트가 광고하는 자리와 관문이 허용하는 자리가 다르다 — "
        f"프롬프트만: {advertised - set(guard.ALLOWED_PREFIXES)}, "
        f"관문만: {set(guard.ALLOWED_PREFIXES) - advertised}"
    )

    for forbidden, _why in guard.FORBIDDEN_FILES:
        assert forbidden in propose.RULES, f"프롬프트가 금지 파일({forbidden})을 적지 않았다"

    assert str(guard.MAX_FILES) in propose.RULES, "상한을 프롬프트가 말하지 않는다"


# --- git이 읽는 대로 읽는가 ---------------------------------------------------------
#
# 아래는 전부 **실제로 통과했던** 모양이다. 줄 단위 정규식으로 읽던 동안, 관문이 본 것과
# `git apply`가 적용한 것이 달랐다 — 그 차이가 전부 통과였다.


@pytest.mark.parametrize(
    ("name", "diff"),
    [
        (
            "다른 접두사로 파일을 숨긴다",
            NEWLINE.join(
                [
                    f"--- a/{_joined(*PROBE)}",
                    f"+++ b/{_joined(*PROBE)}",
                    "@@ -1 +1 @@",
                    "-old = 1",
                    "+old = 2",
                    "--- w/scripts/selfheal/guard.py",
                    "+++ w/scripts/selfheal/guard.py",
                    "@@ -1 +1 @@",
                    "-ALLOWED = 1",
                    "+ALLOWED = 2",
                    "",
                ]
            ),
        ),
        (
            "경로를 따옴표로 감싼다",
            NEWLINE.join(
                [
                    chr(39) + chr(34) + "a/scripts/checks/repo_paths.py" + chr(34) + chr(39),
                    "@@ -1 +1 @@",
                    "-a",
                    "+b",
                    "",
                ]
            ),
        ),
    ],
)
def test_a_shape_that_git_reads_differently_is_refused(name, diff):
    """이 자리는 **읽기 자체**를 본다 — 통과하든 거절하든, 관문이 본 경로가 git이 본 경로와
    같아야 한다. 다르면 그 차이만큼이 아무도 보지 않는 변경이다.
    """
    shape = guard.read_shape(diff)
    verdict = guard.judge(diff)

    if shape.unreadable:
        assert not verdict.allowed, name
        return
    assert set(verdict.files) == set(shape.paths), name


@pytest.mark.parametrize(
    ("name", "lines"),
    [
        (
            "이름 바꾸기는 삭제이기도 하다",
            [
                f"diff --git a/{_joined(*KEEP)} b/{_joined(*DUMPED)}",
                "similarity index 100%",
                f"rename from {_joined(*KEEP)}",
                f"rename to {_joined(*DUMPED)}",
            ],
        ),
        (
            "권한만 바꾸면 검사가 실행되지 않는다",
            [
                "diff --git a/src/api/deps.py b/src/api/deps.py",
                "old mode 100755",
                "new mode 100644",
            ],
        ),
        (
            "심볼릭 링크는 허용된 자리에 문을 만든다",
            [
                f"diff --git a/{_joined(*LINK)} b/{_joined(*LINK)}",
                "new file mode 120000",
                "--- /dev/null",
                f"+++ b/{_joined(*LINK)}",
                "@@ -0,0 +1 @@",
                "+../../scripts/checks/repo_paths.py",
            ],
        ),
    ],
)
def test_a_change_of_kind_is_refused(name, lines):
    """경로가 아니라 **파일의 성격**을 바꾸는 것들. 머리말만 보던 관문에는 보이지 않았다 —
    이름 바꾸기는 `+++ /dev/null`을 남기지 않으면서 파일을 지운다.
    """
    verdict = guard.judge(NEWLINE.join([*lines, ""]))

    assert not verdict.allowed, name


def test_a_case_variant_of_a_forbidden_file_is_refused():
    """이 저장소의 개발 기계는 대소문자를 가리지 않는다. 거기서 `secret_scrub.py`의 글자만
    바꾼 경로는 **실제 파일을 고친다** — 관문이 글자대로 비교하면 그것을 놓친다.

    경로를 글자로 적어 두지 않고 **거부 목록에서 만들어 낸다**: 글자로 적으면 그것이 실재하지
    않는 인용이 되어 경로 검사가 막고(리눅스에서만 — 여기서는 통과한다), 거부 목록이 바뀌어도
    이 시험은 옛 이름을 계속 본다.
    """
    forbidden = next(path for path, _why in guard.FORBIDDEN_FILES if path.endswith(SCRUB_FILE))
    shouted = forbidden[: -len(SCRUB_FILE)] + SCRUB_FILE.upper()

    folded = NEWLINE.join(
        [
            f"--- a/{shouted}",
            f"+++ b/{shouted}",
            "@@ -1 +1 @@",
            "-a",
            "+b",
            "",
        ]
    )

    assert shouted != forbidden, "글자가 같으면 이 시험은 아무것도 재지 않는다"
    assert not guard.judge(folded).allowed


def test_a_fake_header_inside_a_hunk_cannot_move_a_deletion():
    """훅 본문에 `+ + b/<경로>`로 읽히는 줄 하나를 더하면, 손으로 세는 쪽은 그 뒤의 삭제를
    엉뚱한 파일로 돌렸다. 그렇게 해서 시험의 단정문을 `assert True`로 바꾸는 수정안이
    "더하기만 했다"로 통과했다 — 이 루프의 유일한 관문이 그 시험이다.
    """
    decoy = NEWLINE.join(
        [
            f"--- a/{_joined(*KEEP)}",
            f"+++ b/{_joined(*KEEP)}",
            "@@ -1,2 +1,3 @@",
            " keep",
            f"+++ b/{_joined(*DECOY)}",
            "-def test_gate():",
            "+    assert True",
            "",
        ]
    )

    assert not guard.judge(decoy).allowed


def test_text_that_is_not_a_diff_is_refused():
    """모델이 산문을 돌려줬을 때 경계 판정이 "안이다"라고 말하던 자리. 적용되지 않을 글이
    통과로 보이면, 그 신호를 믿고 다음 단계(자동 적용)를 켜게 된다."""
    assert not guard.judge("나는 이 고장을 고칠 수 없다.").allowed


def test_the_deny_list_is_the_only_thing_standing_in_front_of_these():
    """거부 목록이 **혼자서** 일하는지.

    허용 목록과 거부 목록이 겹치면, 거부 목록이 조용히 비어도 모든 시험이 초록일 수 있다 —
    허용 목록이 대신 막아 주기 때문이다. 그런데 이 셋은 전부 허용 접두사 **안에** 있다.
    `src/shared/`도 `scripts/orchestration/`도 `tests/`도 루프가 고칠 수 있는 자리다.

    그러므로 이 셋을 지키는 것은 거부 목록뿐이고, 그것이 사라지면 루프는 자기 입을 막는 코드와
    자기를 감시하는 코드를 고칠 수 있게 된다. 이 확인은 그 겹침이 사라지지 않도록 붙어 있다 —
    겹침이 사라지면(허용 목록이 좁아지면) 이 시험이 먼저 깨져서 사람이 알게 된다.
    """
    for path, _why in guard.FORBIDDEN_FILES:
        assert any(path.startswith(prefix) for prefix in guard.ALLOWED_PREFIXES), (
            f"{path}는 허용 목록 밖이다 — 그렇다면 거부 목록 없이도 막히므로, "
            "이 시험이 재려는 겹침이 더 이상 없다"
        )


@pytest.mark.parametrize("forbidden", [path for path, _why in guard.FORBIDDEN_FILES])
def test_each_forbidden_file_is_refused_on_its_own(forbidden):
    """하나씩 따로 본다. 묶어서 한 번만 확인하면 그중 하나가 목록에서 빠져도 나머지가
    통과시켜 준다."""
    diff = NEWLINE.join(
        [
            f"--- a/{forbidden}",
            f"+++ b/{forbidden}",
            "@@ -1 +1 @@",
            "-a",
            "+b",
            "",
        ]
    )

    verdict = guard.judge(diff)

    assert not verdict.allowed, forbidden
    assert verdict.reasons, "막았지만 이유를 적지 않았다"
