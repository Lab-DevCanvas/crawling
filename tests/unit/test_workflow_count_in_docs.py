"""문서가 적어 둔 **워크플로 개수**가 실제와 맞는지 본다.

## 왜 이 확인이 필요한가

실제로 그랬다. `docs/ci-cd.md`는 스스로
"자동 검사 장치의 단일 목차"라 자임하면서 **"워크플로 4개"**라고 적고 표에 넷만 들고 있었는데,
실제로는 **여섯**이었다. 빠진 둘(`n8n-wire.yml`, `secrets-refresh.yml`)은 다른 문서들이
"손으로 한 번 실행해야 하는 **필수 걸음**"으로 적고 있는 것이다. README도 그 "4개"를 복창했다.

틀린 수가 왜 나쁜가: 처음 오는 사람은 목차를 읽고 멈춘다. 목차에 없는 워크플로는 **없는 것**이
되고, 그것이 "손으로 한 번 돌려야 켜지는" 걸음이면 아무도 돌리지 않는다 — 그러면 아무것도
실패하지 않은 채로 기능이 켜지지 않는다.

이 문서는 자기 본문에서 과거에 "표가 관문 아홉 개를 빠뜨렸던" 일을 반성하고 있었다. 같은 종류의
누락이 또 있었다는 것이, 손으로 쓰는 수를 기계가 봐야 하는 이유다.

세는 틀은 `tests/unit/test_dag_count_in_docs.py`와 같다 — DAG 개수는 이미 그렇게 지키고 있었고,
여기서는 그 기계를 워크플로로 넓힌다.
"""

from __future__ import annotations

import re
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_DIR = CRAWLING_ROOT / ".github" / "workflows"

#: 이 저장소 문서가 쓰는 우리말 수사. 범위를 넘기면 그 자리에서 실패한다 — 조용히 통과하면
#: 이 확인이 아무것도 보지 않게 된다.
NUMERALS = {
    1: "한",
    2: "두",
    3: "세",
    4: "네",
    5: "다섯",
    6: "여섯",
    7: "일곱",
    8: "여덟",
    9: "아홉",
    10: "열",
}

#: 수를 말하는 꼴들. 아라비아 숫자(`워크플로 4개`)와 수사(`워크플로 네 개`) 둘 다 본다 —
#: 실제로 틀려 있던 자리가 숫자 꼴이었다.
#: 서술형 수사. `세`·`네`는 뒤에 이름이 붙는 꼴이고(`네 개`), `셋`·`넷`은 홀로 선다
#: (`넷이 깨어 있다`). 한쪽만 보면 다른 꼴로 적힌 틀린 수가 눈에서 사라진다 — 실제로
#: `docs/airflow-operations.md`가 "표의 **셋이** 깨어 있으며"로 틀린 수를 들고 있었고,
#: `개`만 보던 검사는 그것을 지나쳤다.
STANDALONE = "하나|둘|셋|넷|다섯|여섯|일곱|여덟|아홉|열"
ATTRIBUTIVE = "한|두|세|네|다섯|여섯|일곱|여덟|아홉|열"

CLAIM = re.compile(
    rf"워크플로 (?:({ATTRIBUTIVE}|\d+) ?(?:개|중)|({STANDALONE})(?:이|가|은|는|다))",
)

#: 개수를 적는 안내 문서들.
#: 홀로 서는 꼴의 수사. `NUMERALS`와 짝이다.
STANDALONE_NUMERALS = {
    1: "하나",
    2: "둘",
    3: "셋",
    4: "넷",
    5: "다섯",
    6: "여섯",
    7: "일곱",
    8: "여덟",
    9: "아홉",
    10: "열",
}

WATCHED = ("README.md", "AGENTS.md", "docs/README.md", "docs/ci-cd.md")

#: 워크플로 목차를 들고 있는 문서. 이 목차가 **모든 워크플로를 들고 있어야** 한다.
INDEX_DOCUMENT = "docs/ci-cd.md"


#: 워크플로 파일로 읽히는 확장자. **둘 다 본다** — 한쪽만 보면 다른 쪽으로 더한 워크플로가
#: 이 확인의 눈에서 사라지고, 목차 누락을 막겠다는 확인이 바로 그 누락을 못 본다.
WORKFLOW_SUFFIXES = ("*.yml", "*.yaml")


def workflow_names() -> set[str]:
    """`.github/workflows/`가 실제로 들고 있는 파일 이름들."""
    return {path.name for pattern in WORKFLOW_SUFFIXES for path in WORKFLOW_DIR.glob(pattern)}


def test_the_count_is_readable():
    """셀 수 없으면 아래 확인이 조용히 통과한다."""
    assert len(workflow_names()) >= 1
    assert len(workflow_names()) in NUMERALS, f"수사 목록에 없는 개수다: {len(workflow_names())}"


def test_every_document_that_claims_a_count_says_the_right_one():
    """틀린 수가 적혀 있으면 처음 오는 사람이 목차에 없는 워크플로를 찾지 않는다."""
    count = len(workflow_names())
    allowed = {NUMERALS[count], STANDALONE_NUMERALS[count], str(count)}
    wrong: list[str] = []

    for relative in WATCHED:
        path = CRAWLING_ROOT / relative
        if not path.is_file():
            continue
        for groups in set(CLAIM.findall(path.read_text(encoding="utf-8"))):
            claimed = next(one for one in groups if one)
            if claimed not in allowed:
                wrong.append(f"{relative}: '워크플로 {claimed}'(실제 {count}개)")

    assert not wrong, "문서가 틀린 워크플로 수를 말한다 — " + "; ".join(wrong)


def test_the_index_names_every_workflow():
    """목차에서 빠진 워크플로는 **없는 것이 된다.**

    빠져 있던 둘은 손으로 한 번 돌려야 기능이 켜지는 걸음이었다 — 목차를 읽고 "자동으로 다
    돈다"고 읽으면 아무도 돌리지 않고, 그러면 아무것도 실패하지 않은 채로 켜지지 않는다.
    """
    text = (CRAWLING_ROOT / INDEX_DOCUMENT).read_text(encoding="utf-8")
    missing = sorted(name for name in workflow_names() if name not in text)

    assert not missing, f"{INDEX_DOCUMENT}가 {missing}를 한 번도 말하지 않는다"


def test_at_least_one_document_states_the_count():
    """아무 문서도 수를 말하지 않으면 이 확인이 아무것도 보지 않는다."""
    stated = [
        relative
        for relative in WATCHED
        if (CRAWLING_ROOT / relative).is_file()
        and CLAIM.search((CRAWLING_ROOT / relative).read_text(encoding="utf-8"))
    ]

    assert stated, "워크플로 개수를 적은 안내 문서가 없다"


# ---------------------------------------------------------------------------
# 관문이 **어디에** 걸려 있는가 — 그 수도 손으로 적혀 있었다
# ---------------------------------------------------------------------------

#: 관문 배선 수를 적는 문서.
GATE_WIRING_DOCUMENT = "README.md"

#: 아라비아 숫자와 수사를 함께 쓰는 수사표 — 관문 수는 열을 넘는다.
GATE_NUMERALS = {
    **NUMERALS,
    11: "열한",
    12: "열두",
    13: "열세",
    14: "열네",
    15: "열다섯",
    16: "열여섯",
    17: "열일곱",
    18: "열여덟",
    19: "열아홉",
    20: "스무",
    21: "스물한",
    22: "스물두",
    23: "스물세",
    24: "스물네",
    25: "스물다섯",
}


def _gate_scripts() -> set[str]:
    return {path.name for path in (CRAWLING_ROOT / "scripts").glob("check_*.py")}


def _wired_in(relative: str, marker: str) -> set[str]:
    """그 파일이 실제로 부르는 검사 스크립트 이름들."""
    text = (CRAWLING_ROOT / relative).read_text(encoding="utf-8")
    return {name for name in _gate_scripts() if f"{marker}{name}" in text}


def test_the_readme_states_the_real_wiring_count():
    """**실제로 그랬다.** README가 "열아홉 개가 양쪽에 걸려 있다"고 적었는데,
    양쪽 다 걸린 것은 열일곱이고 하나는 CI 전용, 하나는 어느 쪽도 아니었다(배포 때 보고용).

    과장은 거짓보다 찾기 어렵다 — 읽는 사람이 "관문이 촘촘하다"는 결론까지는 맞게 내리고,
    **어느 검사가 로컬에서 돌지 않는지**만 모른 채로 로컬만 고친다.
    """
    everywhere = _wired_in(".github/workflows/ci.yml", "python scripts/") & _wired_in(
        ".pre-commit-config.yaml", "entry: python scripts/"
    )
    text = (CRAWLING_ROOT / GATE_WIRING_DOCUMENT).read_text(encoding="utf-8")

    assert len(_gate_scripts()) in GATE_NUMERALS, "수사 목록에 없는 개수다"
    assert len(everywhere) in GATE_NUMERALS, "수사 목록에 없는 개수다"
    claim = f"{GATE_NUMERALS[len(_gate_scripts())]} 개 중 {GATE_NUMERALS[len(everywhere)]} 개"
    assert claim in text, (
        f"README가 배선 수를 틀리게 적었다 — 적어야 할 것: '{claim}' "
        f"(검사기 {len(_gate_scripts())}개 중 양쪽 배선 {len(everywhere)}개)"
    )
