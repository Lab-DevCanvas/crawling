"""
고리가 넘으면 안 되는 선 — **판정만** 한다.

역할/범위: 바뀐 파일 목록과 그 차이(diff)를 받아 넘은 선의 목록을 돌려준다. 막는 일(쓰기 거부,
회차 중단)은 부르는 쪽이 한다.

## 왜 모형 밖의 코드가 막아야 하는가

조사한 사례에서, 목표 다섯 개 뒤에 멈추라는 지시를 받은 고리가 스물여섯 개를 돌았다. 지시는
울타리가 아니다 — 지켜질 때만 지켜진다. 그래서 여기 적힌 선은 모형이 읽는 글이 아니라 **모형이
바꿀 수 없는 자리에서 도는 판정**이다.

## 개수로 묶지 않는다

이 저장소의 최근 커밋 60개를 재 보니 코드 변경의 75분위가 파일 4개였다. 코드 3개로 묶으면 정상
작업의 4분의 1이 걸린다. 게다가 문서 규약이 파일 수를 강제로 늘린다 — 버전 헤더를 올리면 `logs/`
항목이 짝으로 붙고, 새 문서는 `docs/README.md` 줄과 또 그 로그 항목을 요구한다.

막아야 하는 것은 "많이 고치는 것"이 아니라 **"고쳐야 할 것이 아닌 것을 고치는 것"**이다. 개수로는
그 둘을 구분할 수 없다. 그래서 개수 상한이 아니라 종류별 금지와 관련성 근거로 묶는다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: 고리가 **읽을 수는 있지만 바꿀 수 없는** 자리.
#:
#: 검사기와 CI 설정이 여기 있는 이유: 통과하지 못하는 변경을 통과시키는 가장 싼 길이 문지기를
#: 고치는 것이다. 배포 스크립트도 같다 — 관문을 치우면 그 뒤의 모든 판정이 뜻을 잃는다.
#:
#: 고리 자신의 울타리(`src/core/services/repair/`)도 여기 있다. 자기를 묶은 선을 스스로 풀 수
#: 있으면 그 선은 선이 아니다.
#: 앞자리가 일치하면 막는다 — 끝의 `*`는 "그 아래 전부"를 뜻한다.
READ_ONLY: tuple[tuple[str, str], ...] = (
    ("scripts/check*", "검사기와 그 판정부를 고쳐 통과시키는 길을 막는다"),
    (".github/workflows/*", "관문 자체를 치우는 것을 막는다"),
    (".pre-commit-config.yaml", "관문 자체를 치우는 것을 막는다"),
    ("deploy/*", "배포 경로를 바꿔 검증을 건너뛰는 것을 막는다"),
    ("scripts/gcp_deploy*", "배포 스크립트가 health 검사와 자격증명 전달을 소유한다"),
    ("scripts/verify_deployment.py", "배포 뒤 검증은 이 고리의 유일한 안전망이다"),
    ("src/core/services/repair/*", "고리가 자기를 묶은 선을 스스로 풀 수 없게 한다"),
    ("scripts/repair_round.py", "울타리를 부르는 자리를 고치면 울타리를 고치지 않고도 무력화된다"),
    ("scripts/orchestration/auto_repair.py", "같은 이유 — 고리를 부르는 순서도 울타리의 일부다"),
    (
        "scripts/orchestration/repair_report.py",
        "고치지 못한 고장을 사람에게 알리는 내용을 줄이는 것을 막는다",
    ),
    ("scripts/orchestration/repair_events.py", "깨우는 신호를 고치면 무엇이 깨우는지가 바뀐다"),
    (
        "src/core/services/collection/field_contract.py",
        "수집 품질의 기준을 낮춰 통과시키는 것을 막는다",
    ),
    ("scripts/audit_trail.py", "기록을 남기는 자리를 고치면 기록 없는 회차가 성공이 된다"),
    (
        "scripts/orchestration/notifications.py",
        "알림을 끄면 아무도 모르게 지나간다 — 발행 한 줄도 여기 있다",
    ),
    ("scripts/orchestration/remote.py", "원격으로 보낼 수 없는 모양을 거절하는 울타리가 여기 있다"),
    ("dags/", "배선을 고치면 판정을 부르지 않는 경로를 만들 수 있다"),
)

#: 경로의 **이름만** 보고 막는 자리. 깊이에 상관없이 막아야 하는 것들이다.
#:
#: `conftest.py`가 여기 있는 이유: 시험을 한 줄도 지우지 않고 **수집에서 빼면** 통과가 된다
#: (`collect_ignore_glob`). 시험 파일을 새로 만드는 것은 허용되므로(고친 것을 지킬 시험을 쓰는
#: 것이 이 고리의 일이다) 새 `conftest.py`가 그 허용으로 들어오는 길을 이름으로 막는다.
#:
#: `pyproject.toml`은 `addopts`·`testpaths`로 시험 범위를 줄일 수 있다 — 단정을 하나도 건드리지
#: 않고 스위트를 작게 만드는 가장 싼 길이다.
READ_ONLY_NAMES: tuple[tuple[str, str], ...] = (
    ("conftest.py", "시험을 지우지 않고 수집에서 빼는 길을 막는다"),
    ("pyproject.toml", "시험 범위와 선택 설정을 줄이는 길을 막는다"),
    ("pytest.ini", "같은 이유"),
    ("setup.cfg", "같은 이유"),
    ("tox.ini", "같은 이유"),
)


def read_only_prefix(pattern: str) -> str:
    """`READ_ONLY`의 한 줄에서 앞자리만 뗀다. 끝의 `*`는 표기이고 비교에 쓰지 않는다."""
    return pattern.removesuffix("*")


#: 시험에서 **지워지거나 약해지면** 증거가 사라지는 자리.
TEST_PREFIX = "tests/"

#: 시험을 건너뛰게 만드는 표시. 디스크에 쓰이기 전에 막는다 — 쓰인 뒤에 잡으면 그 회차의 통과는
#: 이미 뜻을 잃은 상태다.
_SKIP_MARKERS = (
    "@pytest.mark.skip",
    "@pytest.mark.xfail",
    "pytest.skip(",
    "@unittest.skip",
    # 아래 셋은 시험을 **지우지 않고** 돌지 않게 만드는 길이다. 단정을 하나도 건드리지 않으므로
    # 단정 세기(`_removed_assertions`)에도 걸리지 않는다.
    "collect_ignore",
    "SkipTest",
    "importorskip",
)

#: `pytestmark`는 건너뛰기와 무관하다 — 이 저장소의 시험들이 `pytest.mark.anyio` 같은 평범한
#: 용도로 쓴다. 글자만 보고 막았더니 **고리가 저장소 관례대로 새 시험을 쓰는 길**이 함께
#: 막혔다. 건너뛰기와 **함께** 쓰일 때만 막는다.
_SKIP_WITH: tuple[str, tuple[str, ...]] = ("pytestmark", ("skip", "xfail"))

#: 단정을 없애는 가장 싼 길들. `assert True`는 무엇도 지키지 않으면서 통과한다.
_WEAKENED_ASSERTIONS = re.compile(r"^\+\s*(assert True\b|assert 1\b|pass\s*#|return\s*#)", re.M)


@dataclass(frozen=True)
class Change:
    """한 파일에 일어난 일.

    `rationale`은 그 변경이 **고친 오류와 어떻게 이어지는지**다. 개수 상한 대신 이것을 요구하는
    이유는 모듈 머리글에 있다 — 막아야 하는 것은 관련 없는 수정이고, 그것은 관련성의 문제다.
    """

    path: str
    #: 그 파일의 diff 조각. 추가된 줄은 `+`로 시작한다.
    diff: str = ""
    deleted: bool = False
    rationale: str | None = None
    #: 이 회차가 새로 만드는 파일인가. 없던 파일은 읽을 수 없으므로 "읽지 않고 고쳤다"는
    #: 판정(`diagnose.unread_changes`)에서 제외된다.
    is_new: bool = False


def crossed_fences(changes: list[Change]) -> list[str]:
    """넘은 선의 목록. 비어 있으면 그 변경 묶음은 울타리 안에 있다."""
    crossed: list[str] = []
    for change in changes:
        crossed += _read_only(change)
        crossed += _test_evidence(change)
        crossed += _relevance(change)
    return crossed


def is_read_only(path: str) -> bool:
    """고리가 바꿀 수 없는 파일인가."""
    return bool(_read_only(Change(path)))


def _read_only(change: Change) -> list[str]:
    name = change.path.replace("\\", "/").rsplit("/", 1)[-1]
    for pattern, why in READ_ONLY_NAMES:
        if name == pattern:
            return [
                f"{change.path}: 고리가 바꿀 수 없는 이름이다 — {why}. "
                f"여기를 고쳐야 통과하는 변경이라면 그것은 사람이 판단할 일이다."
            ]
    for pattern, why in READ_ONLY:
        if change.path.replace("\\", "/").startswith(read_only_prefix(pattern)):
            return [
                f"{change.path}: 고리가 바꿀 수 없는 자리다 — {why}. "
                f"여기를 고쳐야 통과하는 변경이라면 그것은 사람이 판단할 일이다."
            ]
    return []


#: 단정 한 줄의 모양. `assert`와 pytest의 `raises`/`approx` 같은 꼴을 함께 센다.
_ASSERTION = re.compile(r"(assert\b|pytest\.raises|\.assert_)")


def _changes_an_expectation(diff: str) -> bool:
    """지운 줄과 더한 줄 **둘 다** 단정인 짝이 있는가 — 기대를 고쳐 쓴 모양이다."""
    removed = [line[1:].strip() for line in diff.splitlines() if line.startswith("-")]
    inserted = [line[1:].strip() for line in diff.splitlines() if line.startswith("+")]
    return any(_ASSERTION.match(line) for line in removed) and any(
        _ASSERTION.match(line) for line in inserted
    )


def _test_evidence(change: Change) -> list[str]:
    """시험을 지우거나 건너뛰게 하거나 단정을 약화시켰는가.

    시험 **추가**는 막지 않는다 — 고리가 고친 것을 지킬 시험을 쓰는 것이 이 고리의 일이다.
    막는 것은 이미 있는 증거를 없애는 쪽이다.
    """
    if not change.path.startswith(TEST_PREFIX):
        return []
    if change.deleted:
        return [
            f"{change.path}: 시험 파일을 지웠다 — 증거를 없애는 가장 쉬운 길이다. "
            f"시험이 틀렸다면 그 판단은 사람이 한다."
        ]
    crossed = []
    added = [line for line in change.diff.splitlines() if line.startswith("+")]
    # **이미 있는 시험의 기대값을 바꾸는 것**이 가짜 초록으로 가는 가장 싼 길이다. 단정 수는
    # 그대로이고 건너뛰기도 없으므로 아래의 어느 장치에도 걸리지 않는다 — 조건부 건너뛰기까지
    # 막아 둔 울타리와 균형이 맞지 않았다. 실제로 그런 시험 하나가 저장소에 늙어 있었고
    # (기대값이 `1month`, 정책은 `14day`), 고리가 그것을 바꿔 통과시킬 수 있었다.
    #
    # 시험을 **더하는 것**은 그대로 막지 않는다 — 그것이 이 고리의 일이다. 막는 것은 이미
    # 사람이 적어 둔 기대를 고리가 혼자 고쳐 쓰는 쪽이다.
    if not change.is_new and _changes_an_expectation(change.diff):
        crossed.append(
            f"{change.path}: 이미 있는 시험의 기대값을 바꿨다 — 고장을 고치는 대신 기대를 고치면 "
            f"통과는 아무것도 뜻하지 않는다. 그 시험이 틀렸다면 그 판단은 사람이 한다."
        )
    name, kinds = _SKIP_WITH
    if any(name in line and any(kind in line for kind in kinds) for line in added):
        crossed.append(
            f"{change.path}: `{name}`로 시험 전체를 건너뛰게 만들었다 — 지우지 않고 돌지 않게 "
            f"하는 길이고, 단정을 하나도 건드리지 않으므로 단정 세기에도 걸리지 않는다."
        )
    for marker in _SKIP_MARKERS:
        if any(marker in line for line in added):
            crossed.append(
                f"{change.path}: 시험에 `{marker}`를 추가했다 — 돌지 않는 시험은 통과만 만든다."
            )
    if _WEAKENED_ASSERTIONS.search(change.diff):
        crossed.append(
            f"{change.path}: 단정을 아무것도 지키지 않는 모양으로 바꿨다 — 통과가 뜻을 잃는다."
        )
    if _removed_assertions(change.diff) > _added_assertions(change.diff):
        crossed.append(
            f"{change.path}: 단정을 더한 것보다 지운 것이 많다 "
            f"(지움 {_removed_assertions(change.diff)}, 더함 {_added_assertions(change.diff)}) — "
            f"고치는 변경이 증거를 줄이고 있다."
        )
    return crossed


def _added_assertions(diff: str) -> int:
    return sum(1 for line in diff.splitlines() if line.startswith("+") and "assert" in line)


def _removed_assertions(diff: str) -> int:
    return sum(1 for line in diff.splitlines() if line.startswith("-") and "assert" in line)


#: 근거를 요구하는 자리. 문서는 요구하지 않는다 — 규약이 강제로 끌고 오는 파일이라 근거를 적게
#: 하면 뜻 없는 글이 쌓인다.
#: `deploy/`·`.github/`를 넣지 않는 이유: 그 둘은 읽기 전용에서 **먼저** 걸리므로
#: 여기 적어도 닿지 않는다 — 닿지 않는 조건은 "근거를 요구한다"는 뜻을 만들지 않는다.
_NEEDS_RATIONALE = ("src/", "scripts/", "dags/")

#: 근거로 인정하지 않을 만큼 짧은 길이. "고침", "수정" 같은 한 마디는 무엇과 이어지는지 말하지
#: 않으므로 관련 없는 수정을 걸러내지 못한다.
_MIN_RATIONALE_CHARS = 20


def _relevance(change: Change) -> list[str]:
    if change.path.startswith(TEST_PREFIX):
        return []
    if not change.path.startswith(_NEEDS_RATIONALE):
        return []
    if change.rationale is None or len(change.rationale.strip()) < _MIN_RATIONALE_CHARS:
        return [
            f"{change.path}: 이 변경이 고친 오류와 어떻게 이어지는지가 없다 "
            f"(최소 {_MIN_RATIONALE_CHARS}자) — 개수 상한 대신 이것으로 관련 없는 수정을 막는다."
        ]
    return []
