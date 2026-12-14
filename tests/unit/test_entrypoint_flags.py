"""
오케스트레이션이 넘기는 인자가 **진입점이 실제로 받는 인자인지** 대조한다.

## 왜 이 확인이 필요한가

전수 색인 명령이 `--max-new-per-day`를 넘겼는데 그 진입점의 파서에는 그 인자가 없었다. 넘기면
`argparse`가 종료 코드 2로 끝나므로 **전수 색인 DAG의 모든 회차가 실패**한다. 그런데 모든 관문이
초록이었다 — 명령을 만드는 테스트가 **그 명령을 만든 같은 상수**와 비교했기 때문이다. 상수를 아무
값으로 바꿔도 통과하는 모양이고, 진입점이 그 인자를 받는지는 아무도 보지 않았다.

증분 쪽 진입점은 그 인자를 받는다. 즉 상수 하나를 두 진입점에 재사용했는데 한쪽만 받는다는 사실이
어디에도 묶이지 않았다.

## 어떻게 보는가

진입점의 `add_argument` 호출을 **구문으로** 읽어 받는 인자 이름을 모으고, 오케스트레이션이 만드는
명령에서 `--`로 시작하는 토큰을 뽑아 그 집합에 속하는지 본다. 진입점을 실행하지 않으므로 공급자
키도 저장소도 필요 없고, 그래서 **항상 돈다.**
"""

from __future__ import annotations

import ast
import re
from collections.abc import Sequence
from pathlib import Path

import pytest

from scripts.orchestration.indexing import (
    ComposeTarget,
    build_index_argv,
    build_reindex_argv,
)

CRAWLING_ROOT = Path(__file__).resolve().parents[2]

TARGET = ComposeTarget(
    directory="/srv/pilot",
    compose_file="compose.yml",
    project_name="pilot",
    env_files=(".env.one",),
    service="worker",
    profile="sync",
)


def accepted_flags(relative: str) -> set[str]:
    """그 진입점이 받는 인자 이름.

    실행하지 않고 구문으로 읽는다 — 진입점을 돌리면 설정과 저장소가 필요해져 이 확인이
    "돌릴 수 있는 환경에서만" 도는 것이 되고, 그러면 평소에 아무것도 막지 않는다.
    """
    path = CRAWLING_ROOT / relative
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    flags: set[str] = set()
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        if node.func.attr != "add_argument":
            continue
        for argument in node.args:
            if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                if argument.value.startswith("-"):
                    flags.add(argument.value)
    return flags


def passed_flags(command: Sequence[str]) -> set[str]:
    """그 명령이 넘기는 인자 이름.

    인자 **목록**을 받는다. 셸 한 줄을 공백으로 쪼개 보던 때에는 값에 공백이 섞이면 그 조각이
    인자로 보였다 — 목록은 쪼갤 필요가 없다.
    """
    return {token for token in command if token.startswith("--")}


#: 컨테이너를 띄우는 쪽의 인자 — 진입점이 아니라 컨테이너 런타임이 받는다.
RUNTIME_FLAGS = frozenset({"--rm", "--no-deps", "--env-file", "-f", "-p", "--profile"})


@pytest.mark.parametrize(
    ("command", "entrypoint"),
    [
        (
            build_index_argv(TARGET, max_new_per_day=500),
            "scripts/run_search_sync.py",
        ),
        (
            build_reindex_argv(TARGET, max_new_chunks=10000, batch_limit=100),
            "scripts/index_ai_search.py",
        ),
    ],
    ids=["증분", "전수"],
)
def test_every_flag_the_wiring_passes_is_accepted_by_its_entrypoint(command, entrypoint):
    """받지 않는 인자를 넘기면 **그 DAG의 모든 회차가 인자 오류로 끝난다.**

    실제로 그 상태였다. 전수 색인에 증분의 예산 인자를 넘겼고, 명령 문자열만 고정한 테스트는
    그것을 보지 못했다.
    """
    accepted = accepted_flags(entrypoint)
    assert accepted, f"{entrypoint}에서 받는 인자를 하나도 읽지 못했다 — 이 확인이 공회전한다"

    unknown = passed_flags(command) - accepted - RUNTIME_FLAGS

    assert not unknown, (
        f"{entrypoint}가 받지 않는 인자를 넘긴다: {', '.join(sorted(unknown))} — "
        f"받는 것: {', '.join(sorted(accepted))}"
    )


def test_the_two_entrypoints_bound_their_cost_with_different_flags():
    """두 경로의 상한은 **다른 축**이다 — 증분은 하루 요청 수, 전수는 이 회차의 새 청크 수.

    같은 인자 이름을 두 진입점에 재사용하면 한쪽이 그것을 받지 않는다는 사실이 묶이지 않는다.
    """
    incremental = accepted_flags("scripts/run_search_sync.py")
    full = accepted_flags("scripts/index_ai_search.py")

    assert "--max-new-per-day" in incremental
    assert "--max-new-per-day" not in full
    assert "--max-new-chunks" in full


def test_the_flag_names_are_pinned_as_literals():
    """상수를 그 상수와 비교하면 값을 바꿔도 통과한다 — 실제로 그렇게 통과했다."""
    from scripts.orchestration.indexing import (
        BATCH_FLAG,
        BUDGET_FLAG,
        REINDEX_BUDGET_FLAG,
        REINDEX_ENTRYPOINT,
    )

    assert BATCH_FLAG == "--limit"
    assert BUDGET_FLAG == "--max-new-per-day"
    assert REINDEX_BUDGET_FLAG == "--max-new-chunks"
    assert REINDEX_ENTRYPOINT == ("python", "scripts/index_ai_search.py", "--all")


def _every_builder() -> list[tuple[str, tuple[str, ...], str]]:
    """회차를 만드는 빌더 전부와 그 진입점. `(이름, 만든 명령, 진입점 경로)`.

    **빌더를 더하면 이 목록에도 더한다.** 색인 쪽만 묶여 있던 동안, 같은 부류로 깨질 수 있는
    자리가 다섯 더 있으면서 아무도 보지 않았다 — 그중 하나는 바깥 플랫폼에 글을 올리는 회차다.
    """
    from scripts.orchestration.evaluation import (
        build_golden_command,
        build_rag_evidence_command,
        build_variant_command,
        pipeline_command,
    )

    return [
        (
            "evaluate_pipelines",
            pipeline_command("collection", "evaluation/observations", budget=True),
            "scripts/evaluate_pipelines.py",
        ),
        (
            "evaluate_variants",
            build_variant_command(["baseline", "keyword-only"], dataset="d", limit=5),
            "scripts/evaluate_variants.py",
        ),
        (
            "build_golden_set",
            build_golden_command(limit=5, candidates=3, questions_only=True, dry_run=True),
            "scripts/build_golden_set.py",
        ),
        (
            "gather_rag_evidence",
            build_rag_evidence_command(variant="baseline", limit=5, gating_only=True),
            "scripts/gather_rag_evidence.py",
        ),
    ]


@pytest.mark.parametrize(
    ("name", "command", "entrypoint"),
    [pytest.param(*row, id=row[0]) for row in _every_builder()],
)
def test_every_round_passes_only_flags_its_entrypoint_accepts(
    name: str, command: Sequence[str], entrypoint: str
) -> None:
    """진입점의 파서에서 이름이 바뀌면 **그 DAG의 모든 회차가 인자 오류로 끝난다.**

    `argparse`는 모르는 인자에 종료 코드 2를 내므로, 그 회차는 한 건도 하지 않고 실패한다.
    평가 쪽의 더 자세한 대조(진입점 상수와 값까지)는 `test_evaluation_dag_contract.py`가
    소유한다 — 이 자리는 **빌더가 하나도 빠지지 않았는지**를 본다.
    """
    accepted = accepted_flags(entrypoint)
    assert accepted, f"{entrypoint}에서 받는 인자를 하나도 읽지 못했다 — 이 확인이 공회전한다"

    unknown = passed_flags(command) - accepted
    assert not unknown, (
        f"{name}: {entrypoint}가 받지 않는 인자를 넘긴다: {', '.join(sorted(unknown))} — "
        f"받는 것: {', '.join(sorted(accepted))}"
    )


def test_the_wrapper_passes_only_flags_the_round_accepts() -> None:
    """발행 회차의 명령은 **셸 wrapper가 소유한다**(n8n이 그것을 ssh로 돌린다). 그러므로
    진입점과 어긋나는지도 그 파일을 직접 읽어서 봐야 한다 — 파이썬 쪽에 같은 명령을 한 벌 더
    두고 그것을 검사하면, 실제로 도는 글자는 아무도 보지 않는다(실제로 그렇게 됐다).

    어긋나면 `argparse`가 종료 코드 2로 끝내고, 회차는 **한 건도 하지 않고** 실패한다.
    """
    entrypoint = "scripts/marketing/run_round.py"
    wrapper = (CRAWLING_ROOT / "deploy" / "n8n" / "run-round.sh").read_text(encoding="utf-8")

    accepted = accepted_flags(entrypoint)
    assert accepted, "진입점에서 받는 인자를 하나도 읽지 못했다 — 이 확인이 공회전한다"

    # 진입점 **뒤쪽만** 본다. 앞쪽에는 docker와 timeout의 인자가 있고, 그것들은 진입점이
    # 받을 이유가 없다.
    arguments = wrapper[wrapper.index("run_round.py") :]
    passed = set(re.findall(r"\s(--[a-z][a-z0-9-]*)", arguments))
    assert passed, "wrapper가 진입점에 넘기는 인자를 하나도 읽지 못했다"

    unknown = passed - accepted
    assert not unknown, (
        f"wrapper가 {entrypoint}가 받지 않는 인자를 넘긴다: {chr(44).join(sorted(unknown))}"
    )
