"""
텍스트 검사기의 **범위가 조용히 좁아지지 않는지** 검증한다.

## 왜 이 파일이 있는가

검사 범위(`DEFAULT_ROOTS`)가 손으로 적은 목록이라, 새 최상위 항목이 생겨도 아무도 알려주지
않았다. 실제로 관계형 저장소 관련 파일들이 그렇게 범위 밖에 놓여 있었다 — 검사기는 초록불인데
그 폴더는 애초에 보지 않는 상태였다. 검사가 "통과했다"와 "보지 않았다"를 구분할 수 없으면
검사기가 있다는 사실 자체가 잘못된 안심을 준다.

그래서 목록을 믿지 않고 **저장소에 실제로 커밋된 것**을 직접 읽어 견준다. 새 최상위 항목은
검사 범위에 들어가거나, 대상이 아닌 이유를 적거나, 둘 중 하나여야 한다.
"""

import subprocess
from pathlib import Path

import pytest

from scripts.checks.external_refs import DEFAULT_ROOTS as EXTERNAL_REFS_ROOTS
from scripts.checks.repo_paths import DEFAULT_ROOTS as REPO_PATHS_ROOTS
from scripts.checks.scope import TEXT_CHECK_OUT_OF_SCOPE

REPO_ROOT = Path(__file__).resolve().parents[2]

# `repo_paths`만 보지 않는 경로 — 이유를 여기 적는다(범위를 좁히는 결정의 기록).
_REPO_PATHS_ONLY_OUT_OF_SCOPE: dict[str, str] = {
    "logs": (
        "이력 로그는 과거의 기록이라 그 시점에 실재했던 경로를 인용한다. 구조가 바뀌었다고 과거"
        " 기록을 고치면 그것은 더 이상 기록이 아니다 — 대신 저장소 밖 참조 검사는 그대로 받는다"
    ),
}


def _committed_top_level_entries() -> set[str]:
    """커밋된 파일 목록에서 최상위 항목 이름을 뽑는다 — 목록을 손으로 적지 않기 위해서다."""
    result = subprocess.run(
        ["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    )
    return {line.split("/")[0] for line in result.stdout.splitlines() if line.strip()}


def test_git_is_available_so_this_file_is_not_vacuous():
    """`git ls-files`가 빈 결과를 주면 아래 검사가 전부 공회전한다 — 그 함정을 먼저 막는다."""
    assert len(_committed_top_level_entries()) >= 10


@pytest.mark.parametrize(
    ("checker", "roots", "extra_out_of_scope"),
    [
        ("external_refs", EXTERNAL_REFS_ROOTS, {}),
        ("repo_paths", REPO_PATHS_ROOTS, _REPO_PATHS_ONLY_OUT_OF_SCOPE),
    ],
)
def test_every_committed_top_level_entry_is_either_checked_or_declared(
    checker, roots, extra_out_of_scope
):
    """새 폴더나 루트 파일을 만들고 검사 범위에 넣지 않으면 여기서 실패한다.

    실패했다면 둘 중 하나를 하면 된다 — 그 검사기의 `DEFAULT_ROOTS`에 더하거나,
    `scripts/checks/scope.py`의 `TEXT_CHECK_OUT_OF_SCOPE`에 **대상이 아닌 이유**를 적는 것.
    """
    declared = set(TEXT_CHECK_OUT_OF_SCOPE) | set(extra_out_of_scope)
    unchecked = sorted(_committed_top_level_entries() - set(roots) - declared)

    assert unchecked == [], (
        f"{checker}가 보지 않는데 대상 밖이라고 적히지도 않은 최상위 항목: {unchecked} — "
        f"검사 범위에 넣거나 scripts/checks/scope.py의 TEXT_CHECK_OUT_OF_SCOPE에 이유를 적을 것"
    )


def test_out_of_scope_entries_really_exist():
    """저장소에서 사라진 이름이 목록에 남아 있으면 그것도 드리프트다 — 목록은 결정의 기록이므로
    없는 것에 대한 결정이 남아 있으면 읽는 사람을 오도한다."""
    committed = _committed_top_level_entries()
    stale = sorted(
        name
        for name in {*TEXT_CHECK_OUT_OF_SCOPE, *_REPO_PATHS_ONLY_OUT_OF_SCOPE}
        if name not in committed
    )

    assert stale == [], f"저장소에 없는 이름이 대상 밖 목록에 남아 있다: {stale}"


def test_out_of_scope_entries_state_a_reason():
    """이유 없이 적는 것만으로 범위에서 빠질 수 있으면, 이 목록은 결정의 기록이 아니라 도피처가
    된다. 이 저장소는 규칙에 예외를 두지 않으므로 '왜 대상이 아닌가'가 항상 있어야 한다."""
    for name, reason in {**TEXT_CHECK_OUT_OF_SCOPE, **_REPO_PATHS_ONLY_OUT_OF_SCOPE}.items():
        assert len(reason) >= 20, f"{name}: 이유가 너무 짧다 — 왜 대상이 아닌지 적을 것"


def test_relational_storage_paths_are_checked():
    """관계형 저장소 경로가 범위 밖에 놓여 있던 것이 이 파일을 만든 계기다 — 되돌아가지 않게
    이름으로 직접 고정한다."""
    for root in ("migrations", "alembic.ini"):
        assert root in REPO_PATHS_ROOTS, root
        assert root in EXTERNAL_REFS_ROOTS, root
