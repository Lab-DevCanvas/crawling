"""문서가 지금 수집을 깨우는 자리를 틀리게 말하지 않는지 본다.

전환 뒤에도 "지금 수집을 깨우는 것은 cron", "DAG가 전부 멈춘 상태"가 진입 문서에 남아 있었다. 고장을
조사하는 사람이 가장 먼저 읽는 문서가 틀리면 엉뚱한 곳부터 본다.
"""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ENTRY_DOCUMENTS = (
    "README.md",
    "AGENTS.md",
    "docs/README.md",
    "docs/deployment-gcp.md",
    "docs/limitations.md",
    "docs/airflow-operations.md",
)
OUTDATED_PHRASES = (
    "지금 수집을 깨우는",
    "여전히 OS cron",
    "전부 멈춘 상태",
    "아직 아무 DAG도 돌지 않는다",
)


@pytest.mark.parametrize("document", ENTRY_DOCUMENTS)
def test_entry_documents_state_the_current_collection_wakeup(document):
    text = (ROOT / document).read_text(encoding="utf-8")

    assert not [phrase for phrase in OUTDATED_PHRASES if phrase in text]
