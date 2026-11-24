"""
평가 지표 선언(`pipelines/evaluation_metrics.toml`)으로부터 사람이 읽는 지표 레퍼런스
(`docs/evaluation-reference.md`)를 생성한다.

역할/범위: 선언 파일 "한 곳"만 읽는다. 회차 결과는 읽지 않는다 — 그 결과를 어떻게 모으고 판정하는지는
`docs/evaluation-design.md`가 소유하고, 이 스크립트는 선언에서 **결정적으로 나오는 사실**(어떤 지표가
몇 개 있고 임계가 얼마인지)만 표로 옮긴다. 숫자의 의미를 풀어 쓰는 문장을 생성하지 않는 이유는, 그
해석이 선언 파일 주석과 설계 문서에 이미 있고 여기서 다시 쓰면 같은 사실을 두 곳에서 관리하게 되기
때문이다. 선언에 정보가 없는 칸은 지어내지 않고 비워 둔다.

실행법:
    cd <저장소 루트>
    python scripts/gen_evaluation_report.py   # 선언으로부터 docs/evaluation-reference.md 재생성

출력: <repo root>/docs/evaluation-reference.md — 상단에 "AUTO-GENERATED, 손으로 고치지 않음" 경고를
포함한다(`scripts/gen_api_docs.py`와 같은 관례). 어긋남은 `tests/unit/test_evaluation_reference_docs.py`가
잡는다.
"""

import sys
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from src.shared.config.evaluation_metrics import (  # noqa: E402
    MetricDeclaration,
    load_declaration,
)

EVALUATION_REPORT_PATH = CRAWLING_ROOT / "docs" / "evaluation-reference.md"

#: "사람 확인 전까지 지표판" 열을 싣는 이유: 그 열이 없으면 읽는 사람이 표의 임계를 보고
#: **그 지표가 회차를 막는다고 읽는다.** 기계 라벨에서 나오는 지표는 임계가 적혀 있어도 지금은
#: 아무것도 막지 않으므로, 그 사실이 표 안에 있어야 한다.
_TABLE_HEADER = (
    "| 지표 | 좋은 방향 | 최소 표본 | 잡음 바닥 | 차단 경계(비율) | 차단 경계(절대) "
    "| 정답집 필요 | 예산 필요 | 사람 확인 전까지 지표판 |"
)
_TABLE_RULE = "|---|---|---|---|---|---|---|---|---|"


def _yes_no(flag: bool) -> str:
    return "예" if flag else "아니오"


def render_markdown(declaration: MetricDeclaration) -> str:
    lines: list[str] = []
    lines.append("# 평가 지표 레퍼런스\n")
    lines.append(
        "> **이 문서는 자동 생성됩니다.** `pipelines/evaluation_metrics.toml`로부터 "
        "`scripts/gen_evaluation_report.py`가 만든 파일이다 — 손으로 고치지 않는다. 선언이 "
        "바뀌면 `python scripts/gen_evaluation_report.py`로 재생성한다"
        "(`tests/unit/test_evaluation_reference_docs.py`가 어긋남을 감지한다).\n"
    )

    for pipeline in declaration.pipeline_order:
        metrics = declaration.for_pipeline(pipeline)
        lines.append(f"## {pipeline}\n")
        lines.append(_TABLE_HEADER)
        lines.append(_TABLE_RULE)
        for name, spec in metrics.items():
            lines.append(
                f"| `{name}` | {spec.direction.value} | {spec.min_sample_size} "
                f"| {spec.noise_floor:g} | {spec.block_relative:g} | {spec.block_absolute:g} "
                f"| {_yes_no(spec.needs_golden_set)} | {_yes_no(spec.needs_budget)} "
                f"| {_yes_no(spec.needs_human_review)} |"
            )
        lines.append("")
        lines.append(f"선언된 지표: {len(metrics)}개\n")

    return "\n".join(lines) + "\n"


def main() -> None:
    markdown = render_markdown(load_declaration())
    EVALUATION_REPORT_PATH.write_text(markdown, encoding="utf-8")
    print(f"[gen_evaluation_report] {EVALUATION_REPORT_PATH} 재생성 완료")


if __name__ == "__main__":
    main()
