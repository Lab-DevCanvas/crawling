"""
`docs/evaluation-reference.md`(자동 생성 문서) ↔ `pipelines/evaluation_metrics.toml` 정합성 테스트.

역할/범위: 선언을 고치고 `scripts/gen_evaluation_report.py` 재생성을 깜빡하면 이 테스트가 실패한다.
선언 파일 자체의 형식 검증은 `src/shared/config/evaluation_metrics.py`가 읽는 시점에 하므로, 여기서는
"선언 → 사람이 읽는 문서" 한 구간만 본다(생성 스크립트가 보는 입력과 같다).

어긋나면: `python scripts/gen_evaluation_report.py`를 실행해 문서를 재생성한 뒤 커밋한다.
"""

from scripts.gen_evaluation_report import EVALUATION_REPORT_PATH, render_markdown
from src.shared.config.evaluation_metrics import load_declaration


def test_evaluation_reference_matches_the_committed_declaration():
    assert EVALUATION_REPORT_PATH.exists(), (
        f"{EVALUATION_REPORT_PATH}가 없다 — `python scripts/gen_evaluation_report.py`를 "
        "실행해 생성 후 커밋하라."
    )

    assert EVALUATION_REPORT_PATH.read_text(encoding="utf-8") == render_markdown(
        load_declaration()
    ), (
        "docs/evaluation-reference.md가 pipelines/evaluation_metrics.toml과 어긋난다 — "
        "`python scripts/gen_evaluation_report.py`로 재생성한 뒤 커밋하라."
    )
