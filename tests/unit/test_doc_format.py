"""
`scripts/checks/doc_format.py`(문서 헤더·이력 로그 서식 검사) 자체 테스트.

역할/범위: 검사기가 위반을 실제로 잡는지와, 정상 문서에 오탐을 내지 않는지를 검증한다. 규칙
본문은 `docs/README.md`가 소유하고 이 파일은 그 규칙이 기계적으로 작동하는지만 본다.

오탐을 특히 조심해서 본다 — 이 저장소는 규칙에 예외를 두지 않으므로, 정상 문서를 잡는 검사기는
규칙 자체를 무너뜨린다.
"""

import subprocess
from pathlib import Path

import pytest

from scripts.checks.doc_format import (
    GENERATED_DOCS,
    check_log,
    check_repo,
    check_state_document,
    log_documents,
    state_documents,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _tracked() -> list[str]:
    return subprocess.run(
        ["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    ).stdout.splitlines()


# ── 저장소 자신이 규칙을 지키는가 ────────────────────────────────────────


def test_repository_documents_follow_the_format():
    assert check_repo(REPO_ROOT, _tracked()) == []


def test_document_sets_are_not_empty():
    """대상 목록이 비면 위 검사가 공회전한다 — 목록을 손으로 적지 않으므로 더 필요한 확인이다."""
    tracked = _tracked()
    assert len(state_documents(REPO_ROOT, tracked)) >= 20
    assert len(log_documents(tracked)) >= 20


# ── 현재 상태 문서 ───────────────────────────────────────────────────────


def test_missing_version_line_is_caught(tmp_path):
    doc = tmp_path / "x.md"
    doc.write_text("# 제목\n\n> 역할/범위: 무엇을 다루는가\n", encoding="utf-8")

    violations = check_state_document(doc, "docs/<이름>.md")

    assert len(violations) == 1
    assert "버전" in violations[0]


def test_missing_scope_line_is_caught(tmp_path):
    doc = tmp_path / "x.md"
    doc.write_text("# 제목\n\n> 버전: 1.0 · 최종 갱신: 2026-09-30\n", encoding="utf-8")

    violations = check_state_document(doc, "docs/<이름>.md")

    assert len(violations) == 1
    assert "역할/범위" in violations[0]


def test_well_formed_state_document_is_not_flagged(tmp_path):
    doc = tmp_path / "x.md"
    doc.write_text(
        "# 제목\n\n> 버전: 2.3 · 최종 갱신: 2026-09-30\n> 역할/범위: 무엇을 다루는가\n",
        encoding="utf-8",
    )

    assert check_state_document(doc, "docs/<이름>.md") == []


@pytest.mark.parametrize("generated", sorted(GENERATED_DOCS))
def test_generated_documents_are_not_subject_to_the_header_rule(tmp_path, generated):
    """손으로 고치지 않는 문서다 — 규칙이 애초에 말을 거는 대상이 아니다(유예가 아니다)."""
    doc = tmp_path / "x.md"
    doc.write_text("자동 생성 안내 문구\n", encoding="utf-8")

    assert check_state_document(doc, generated) == []


# ── 이력 로그 ────────────────────────────────────────────────────────────


def _log(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "log.md"
    path.write_text(body, encoding="utf-8")
    return path


def test_missing_corresponding_block_is_caught(tmp_path):
    doc = _log(tmp_path, "# 이력\n\n## 2026-09-30 — v1.0 무엇\n")

    violations = check_log(doc, "logs/<이름>.md")

    assert len(violations) == 1
    assert "대응 문서" in violations[0]


def test_entries_out_of_order_are_caught(tmp_path):
    doc = _log(
        tmp_path,
        "# 이력\n\n> 대응 문서: [`../docs/<이름>.md`](../docs/<이름>.md).\n\n"
        "## 2026-09-01 — v1.0 먼저\n\n## 2026-09-30 — v1.1 나중\n",
    )

    violations = check_log(doc, "logs/<이름>.md")

    assert len(violations) == 1
    assert "날짜 역순" in violations[0]


def test_non_entry_heading_at_entry_level_is_caught(tmp_path):
    """`##`는 항목 제목 전용이다 — 묶음 소제목이 같은 단계에 있으면 항목처럼 읽힌다."""
    doc = _log(
        tmp_path,
        "# 이력\n\n> 대응 문서: [`../docs/<이름>.md`](../docs/<이름>.md).\n\n"
        "## 합치기 전 이력\n\n## 2026-09-30 — v1.0 무엇\n",
    )

    violations = check_log(doc, "logs/<이름>.md")

    assert any("항목 제목" in v for v in violations)


def test_same_day_entries_are_allowed(tmp_path):
    """같은 날 여러 번 고치는 일은 흔하다 — 막으면 사람이 날짜를 거짓으로 적게 된다."""
    doc = _log(
        tmp_path,
        "# 이력\n\n> 대응 문서: [`../docs/<이름>.md`](../docs/<이름>.md).\n\n"
        "## 2026-09-30 — v1.1 나중\n\n## 2026-09-30 — v1.0 먼저\n",
    )

    assert check_log(doc, "logs/<이름>.md") == []


def test_date_range_entries_are_allowed(tmp_path):
    """여러 날에 걸친 작업을 하루로 줄여 적으면 언제부터 한 일인지가 사라진다."""
    doc = _log(
        tmp_path,
        "# 이력\n\n> 대응 문서: [`../docs/<이름>.md`](../docs/<이름>.md).\n\n"
        "## 2026-09-01 ~ 2026-09-03 — v1.0 무엇\n",
    )

    assert check_log(doc, "logs/<이름>.md") == []


def test_version_notation_is_not_forced(tmp_path):
    """대응 문서가 여럿인 로그는 문서마다 버전이 달라 `v<버전>` 하나로 적을 수 없다.

    하나로 강제하면 그런 로그가 규칙을 지킬 수 없게 되고, 그러면 규칙이 아니라 권고가 된다.
    """
    doc = _log(
        tmp_path,
        "# 이력\n\n> 대응 문서: [`../<진입점>.md`](../<진입점>.md)와 계층별 파일들.\n\n"
        "## 2026-09-30 — 루트 AGENTS.md v1.6 · `src/api` v1.3 무엇\n",
    )

    assert check_log(doc, "logs/<이름>.md") == []


def test_narrative_logs_are_not_subject_to_the_entry_rules(tmp_path):
    """대응 문서가 없는 로그는 날짜가 아니라 주제로 절을 나눈다 — 규칙의 대상이 아니다."""
    doc = _log(
        tmp_path,
        "# 작업 기록\n\n> 대응 문서: 없음 — 조사와 판단을 모으는 기록이다.\n\n"
        "## 처음에 정리한 판단 지점\n\n## 아직 열려 있는 기획 판단\n",
    )

    assert check_log(doc, "logs/<이름>.md") == []
