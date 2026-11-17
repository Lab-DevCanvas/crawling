"""조합 명세를 선언에서 만든다.

실행:
    python scripts/gen_variants_reference.py         # docs/rag-variants-reference.md를 다시 쓴다
    python scripts/gen_variants_reference.py --check # 어긋났는지만 본다(CI가 쓰는 길)

로직: 이 파일. 읽는 것은 조합 선언(`pipelines/variants.toml`)과 질문 묶음 선언
(`pipelines/evaluation_datasets.toml`)이다.

## 왜 생성물인가

"지금 어떤 조합이 있고 각각 무엇을 포기하는가"는 **선언 파일이 이미 알고 있다.** 그것을 문서에
손으로 옮기면 조합을 더할 때 두 곳을 고쳐야 하고, 한쪽만 고친 날 문서가 거짓이 된다 — 그
거짓은 "이 조합을 돌려 보려는 사람"이 가장 먼저 읽는 자리에 있다.

사람도 에이전트도 같은 글을 읽는다. 에이전트가 쓰기 좋은 것은 선언 자체이고(기계가 읽는 모양),
이 문서는 그 선언을 **읽는 순서로 풀어 놓은** 것이다 — 단계마다 무엇이 바뀌는지, 어느 조합이
세대를 새로 요구하는지.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402
from src.core.services.evaluation.dataset_catalog import load_catalog as load_datasets  # noqa: E402
from src.shared.config.variants import (  # noqa: E402
    STAGE_NAMES,
    load_catalog,
    variant_fingerprint,
)

force_utf8_output()

OUTPUT = CRAWLING_ROOT / "docs" / "rag-variants-reference.md"

#: 단계를 **사람의 말**로 적는다. 선언의 키 이름만 적으면 처음 보는 사람에게 뜻이 없다.
_STAGE_LABELS = {
    "query_interpreter": "질문 해석",
    "keyword_retriever": "낱말 검색",
    "embedding": "질문 임베딩",
    "vector_retriever": "벡터 검색",
    "reranker": "재정렬",
    "relevance": "관련성 판정",
    "generator": "답 생성",
}

_HEADER = """# 검색 조합 명세 — 지금 무엇이 있는가

> 버전: 1.0 · 최종 갱신: {updated}
> 역할/범위: **자동 생성 문서다**(`python scripts/gen_variants_reference.py`). 손으로 고치지
> 않는다 — 조합과 그 설명은 [`pipelines/variants.toml`](../pipelines/variants.toml)이, 질문
> 묶음은 [`pipelines/evaluation_datasets.toml`](../pipelines/evaluation_datasets.toml)이
> 소유한다. 갈아끼우는 **절차**는 [조합 가이드](./rag-variants-guide.md)가 갖는다.

검색은 단계들의 조립이고, 각 단계에 어떤 구현을 쓸지 적은 것이 **조합**이다. 아래 표의 지문은
`<이름>:<해시>` 꼴이며, 이름이 같아도 해시가 다르면 **다른 것이 돈다**(기능 스위치가 끈 단계도
지문을 바꾼다).
"""


def _stage_table(catalog) -> list[str]:
    """단계 × 조합 표. 조합이 **무엇을 포기했는지** 한눈에 보이는 자리다."""
    names = sorted(catalog.variants)
    header = "| 단계 | " + " | ".join(names) + " |"
    divider = "|---" * (len(names) + 1) + "|"
    rows = [header, divider]
    for stage in sorted(STAGE_NAMES, key=lambda one: list(_STAGE_LABELS).index(one)):
        label = _STAGE_LABELS.get(stage, stage)
        cells = []
        for name in names:
            implementation = catalog.variants[name].implementation(stage)
            cells.append("—" if implementation == "none" else implementation)
        rows.append(f"| {label} | " + " | ".join(cells) + " |")
    return rows


def _variant_sections(catalog) -> list[str]:
    lines: list[str] = []
    for name in sorted(catalog.variants):
        variant = catalog.variants[name]
        mark = " (운영 기본값)" if name == catalog.default else ""
        lines += [f"\n### {name}{mark}", "", f"`{variant_fingerprint(variant)}`", ""]
        lines += [variant.description.strip(), ""]
        if variant.index is not None:
            index = variant.index
            lines.append(
                f"- 색인: `{index.model}` {index.dimension}차원 · 자르는 방식 `{index.chunker}`"
            )
        dropped = [
            _STAGE_LABELS.get(stage, stage)
            for stage in sorted(STAGE_NAMES, key=lambda one: list(_STAGE_LABELS).index(one))
            if not variant.uses(stage)
        ]
        if dropped:
            lines.append(f"- 쓰지 않는 단계: {', '.join(dropped)}")
        lines.append("")
    return lines


def _chunker_warning(catalog) -> list[str]:
    """자르는 방식이 기본값과 다른 조합 — **세대를 새로 만들어야** 재는 조합들이다."""
    default_index = catalog.variants[catalog.default].index
    base = default_index.chunker if default_index else ""
    needs = [
        name
        for name in sorted(catalog.variants)
        if catalog.variants[name].index and catalog.variants[name].index.chunker != base
    ]
    if not needs:
        return []
    return [
        "\n## 세대를 새로 만들어야 재는 조합",
        "",
        "자르는 방식이 운영 기본값과 다르면 **벡터가 다르다** — 지금 세대에 섞으면 저장된 벡터와",
        "질의 벡터가 같은 공간에 있지 않다. 아래 조합은 먼저 전수 재색인으로 그 세대를 만든 뒤에",
        "재야 한다(절차는 [조합 가이드](./rag-variants-guide.md) §2.5).",
        "",
        *[f"- `{name}`" for name in needs],
        "",
    ]


def _dataset_section() -> list[str]:
    catalog = load_datasets()
    lines = [
        "\n## 무엇으로 재는가 — 질문 묶음",
        "",
        "조합을 재는 회차는 질문 묶음을 받는다. 기대 답이 붙은 질문이 없으면 지표를 재지 않고",
        "나란히 놓기만 한다 — **지표 없음은 0점이 아니라 잴 기준이 없었다는 뜻이다.**",
        "",
        "| 묶음 | 읽는 방식 | 설명 |",
        "|---|---|---|",
    ]
    for name in sorted(catalog.datasets):
        declaration = catalog.datasets[name]
        mark = " (기본값)" if name == catalog.default else ""
        summary = declaration.description.strip().splitlines()[0]
        lines.append(f"| `{name}`{mark} | `{declaration.kind}` | {summary} |")
    lines.append("")
    return lines


def _updated() -> str:
    """갱신일은 **선언이 갖는다** — 파일 시간에서 뽑으면 기계마다 다른 문서가 된다."""
    import tomllib

    declaration = CRAWLING_ROOT / "pipelines" / "variants.toml"
    raw = tomllib.loads(declaration.read_text(encoding="utf-8"))
    meta = raw.get("meta")
    updated = meta.get("reference_updated") if isinstance(meta, dict) else None
    if not isinstance(updated, str) or not updated.strip():
        raise SystemExit(
            f"{declaration.name}의 `[meta] reference_updated`가 없다 — 갱신일을 적을 것"
        )
    return updated.strip()


def render() -> str:
    catalog = load_catalog()
    lines = [_HEADER.format(updated=_updated()).rstrip(), "", "## 단계별로 무엇이 다른가", ""]
    lines += _stage_table(catalog)
    lines += ["", "## 조합마다 무엇을 포기하고 무엇을 얻는가"]
    lines += _variant_sections(catalog)
    lines += _chunker_warning(catalog)
    lines += _dataset_section()
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="조합 명세를 선언에서 만든다")
    parser.add_argument("--check", action="store_true", help="다시 쓰지 않고 어긋났는지만 본다")
    args = parser.parse_args(argv)

    rendered = render()
    if args.check:
        current = OUTPUT.read_text(encoding="utf-8") if OUTPUT.is_file() else ""
        if current == rendered:
            print("[gen_variants_reference] 문서가 선언과 같다")
            return 0
        print(
            "[gen_variants_reference] 문서가 선언과 어긋났다 — "
            "`python scripts/gen_variants_reference.py`로 다시 생성할 것",
            file=sys.stderr,
        )
        return 1
    OUTPUT.write_text(rendered, encoding="utf-8")
    print(f"[gen_variants_reference] {OUTPUT.name}을 다시 썼다")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
