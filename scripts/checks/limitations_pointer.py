"""입구 문서들이 **"지금 무엇이 막혀 있는가"의 소유 문서를 가리키는지** 본다.

## 왜 이 검사가 있는가

이 저장소는 "한 사실은 한 문서가 소유한다"를 지킨다. 좋은 규칙인데 **반대 비용**이 있다 —
소유자만 알고 입구는 모른다. 실제로 그랬다: 자동 검사가 결제 때문에 아예 돌지 않는다는 사실을
아는 문서가 `docs/limitations.md` 하나뿐이었고, "자동 검사 장치의 단일 목차"라 자임하는
`docs/ci-cd.md`는 그 문서를 **한 번도 가리키지 않으면서** 워크플로 여섯 개를 전부 현재형으로
서술했다. 입구만 읽은 사람은 "검사가 지켜 주겠지"라고 판단한다.

## 왜 링크만 보는가

막힘의 **내용**을 입구에 베끼면, 막힘이 바뀔 때마다 여러 문서를 함께 고쳐야 한다. 그 품은
일시적인 사실을 영구 문서에 심었다가 걷어내는 일이라 낭비이고, 걷어내는 것을 잊으면 거짓이
남는다. 링크는 다르다 — **한 번 걸면 내용이 어떻게 바뀌어도 낡지 않는다.**

그래서 이 검사는 내용이 아니라 **길이 있는지만** 본다. 소유권은 이미 다른 규칙이 지킨다.
"""

from __future__ import annotations

from pathlib import Path

#: 소유 문서. "지금 무엇이 막혀 있는가"는 이 문서가 갖는다.
OWNER = "docs/limitations.md"

#: 가리켜야 하는 입구들과 **왜 그 문서가 입구인지**.
ENTRY_POINTS: dict[str, str] = {
    "README.md": "저장소를 처음 여는 사람이 읽는 첫 파일이다",
    "AGENTS.md": "맥락 없는 에이전트가 작업 전에 읽도록 지정된 파일이다",
    "docs/ci-cd.md": "자동 검사 장치의 단일 목차다 — 그 장치가 멈출 수 있다면 여기서 길을 내야 한다",
}

#: 링크로 인정하는 꼴. 상대 경로의 깊이는 문서마다 다르므로 파일 이름으로 본다.
_NEEDLE = OWNER.rsplit("/", maxsplit=1)[-1]


def check_repo(repo_root: Path) -> list[str]:
    """위반 목록. 비어 있으면 통과."""
    violations: list[str] = []
    for display, why in ENTRY_POINTS.items():
        path = repo_root / display
        if not path.is_file():
            violations.append(f"{display}: 입구 문서가 없다 — {why}")
            continue
        if _NEEDLE not in path.read_text(encoding="utf-8"):
            violations.append(
                f"{display}: {OWNER}로 가는 길이 없다({why}) — "
                "지금 무엇이 막혀 있는지 읽을 길이 없으면 입구만 읽은 사람이 "
                "잘못된 전제로 일한다"
            )
    return violations
