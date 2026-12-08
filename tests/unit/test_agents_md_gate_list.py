"""
`AGENTS.md`가 선언한 "CI와 같은 명령"이 실제 CI와 어긋나지 않는지 본다.

## 왜 이 확인이 필요한가

그 문서는 자기 명령 블록을 **"CI의 test 잡이 도는 것과 같은 순서·같은 명령"**이라고 선언한다.
그런데 실제로는 CI의 검사기 열넷 중 여섯만 적혀 있었다. 틀린 코드를 초록으로 만들지는 않지만,
**사람이 로컬에서 관문 여덟 개를 건너뛰게 만든다** — 그 사람은 CI에서 처음 막히고, 왜 막혔는지
문서에서 찾지 못한다.

문서가 "단일 목차"를 자임하면 그 목차가 비어 있는 것 자체가 결함이다. 그리고 그 부류는 검사기를
더할 때마다 다시 생긴다 — 사람이 두 곳을 같이 고치는 일을 기억해야 하기 때문이다.

## 무엇을 비교하는가

CI 워크플로의 `python scripts/check_*.py` 스텝과 `AGENTS.md` 명령 블록의 같은 꼴을 대조한다.
CI에만 있는 것은 **문서에 빠진 것**이고, 문서에만 있는 것은 **없는 관문을 적어 둔 것**이다.
"""

from __future__ import annotations

import re
from pathlib import Path

from scripts.checks.registration import GATE_EXEMPT

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
AGENTS = CRAWLING_ROOT / "AGENTS.md"
WORKFLOW = CRAWLING_ROOT / ".github" / "workflows" / "ci.yml"

#: `python scripts/check_<이름>.py` 꼴에서 이름을 뽑는다.
CHECKER = re.compile(r"python scripts/(check_[a-z_]+)\.py")

#: CI에 있지만 문서의 명령 블록에 **일부러** 넣지 않은 것과 그 이유.
#:
#: 이유를 함께 적게 한 것은 "임시로 빼 둔 것"이 영구히 남는 것을 막기 위함이다.
DECLARED_ABSENT: dict[str, str] = {
    "check_infisical_parity": (
        "비밀값 저장소 자격증명이 필요해 로컬에서 돌 수 없다 — CI에서만 돈다"
    ),
}


def _checkers(path: Path) -> set[str]:
    return set(CHECKER.findall(path.read_text(encoding="utf-8")))


def test_the_document_lists_every_checker_the_workflow_runs():
    """CI에만 있는 검사기는 **문서에서 빠진 것**이다 — 사람이 로컬에서 그 관문을 건너뛴다."""
    in_ci = _checkers(WORKFLOW)
    assert in_ci, "CI에서 검사기를 하나도 읽지 못했다 — 이 확인이 공회전한다"

    missing = in_ci - _checkers(AGENTS) - set(DECLARED_ABSENT)

    assert not missing, (
        f"AGENTS.md의 명령 목록에 빠진 검사기: {', '.join(sorted(missing))} — "
        f"그 문서는 자기 목록을 'CI와 같은 명령'이라고 선언한다"
    )


def test_the_document_does_not_list_a_checker_that_does_not_run():
    """문서에만 있는 것은 **없는 관문을 적어 둔 것**이다 — 읽는 사람이 돌지 않는 것을 믿는다."""
    extra = _checkers(AGENTS) - _checkers(WORKFLOW)

    assert not extra, f"CI에 없는 검사기가 AGENTS.md에 적혀 있다: {', '.join(sorted(extra))}"


def test_every_declared_absence_is_still_in_ci():
    """CI에서 사라진 것을 제외 목록에 남겨 두면 그 자리는 영원히 비교되지 않는다."""
    gone = set(DECLARED_ABSENT) - _checkers(WORKFLOW)

    assert not gone, f"CI에 없는 것이 제외 목록에 남아 있다: {', '.join(sorted(gone))}"


def test_every_checker_file_is_reachable_from_one_of_the_two():
    """만들어 두고 어디에도 걸지 않은 검사기는 **아무것도 막지 않는다.**"""
    on_disk = {path.stem for path in (CRAWLING_ROOT / "scripts").glob("check_*.py")}
    assert on_disk, "검사기 파일을 하나도 찾지 못했다"

    unwired = on_disk - _checkers(WORKFLOW) - _checkers(AGENTS)

    # 걸지 않는 이유가 등록된 것만 허용한다. 목록을 이 파일에 또 적지 않는 이유: 두 곳에
    # 적으면 한쪽만 고쳐도 아무것도 깨지지 않고, 그때 둘 중 어느 쪽이 맞는지 알 수 없다.
    assert unwired <= set(GATE_EXEMPT), f"어디에도 걸리지 않은 검사기: {', '.join(sorted(unwired))}"


def _checker_order(path: Path) -> list[str]:
    """나온 순서대로, 중복은 처음 것만. 문서에는 디버깅용 재언급이 있다."""
    seen: list[str] = []
    for name in CHECKER.findall(path.read_text(encoding="utf-8")):
        if name not in seen:
            seen.append(name)
    return seen


def test_the_document_lists_the_checkers_in_the_order_ci_runs_them():
    """문서가 "CI와 **같은 순서**"라고 단정한다 — 그 주장을 기계가 지킨다.

    실제로 어긋나 있었다(두 자리). 순서가 다르면 로컬에서 먼저 터지는 검사와 CI에서 먼저 터지는
    검사가 달라, "로컬에서는 여기까지 통과했다"는 말이 CI의 어디까지인지 알려 주지 못한다.
    집합만 견주던 위 시험은 그 어긋남을 보지 못했다.
    """
    in_ci = [name for name in _checker_order(WORKFLOW)]
    in_doc = [name for name in _checker_order(AGENTS) if name in set(in_ci)]
    expected = [name for name in in_ci if name in set(in_doc)]

    assert in_doc == expected, f"문서 순서 {in_doc}\nCI 순서   {expected}"
