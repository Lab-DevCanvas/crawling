"""
`scripts/checks/external_refs.py`(CLI 진입점: `scripts/check_external_refs.py`) 자체 테스트.

역할/범위: "저장소 밖 자료를 가리키는 참조를 남기지 않는다"는 규칙을 강제하는 검사기가
위반 픽스처를 잡아내고 저장소 안 참조에는 오탐을 내지 않는지 검증한다. 저장소 전체에 아직
위반이 남아 있어 "위반 0건" 테스트는 두지 않는다 — 검사기 자체의 동작만 확인한다.
"""

from pathlib import Path

from scripts.checks.external_refs import SELF_EXEMPT, check_file, check_repo

REPO_ROOT = Path(__file__).resolve().parents[2]
BAD_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "bad_external_refs.md"


def test_detects_every_pattern_in_bad_fixture():
    violations = check_file(BAD_FIXTURE)

    messages = " | ".join(violations)
    assert len(violations) == 4, violations
    assert "REQ-FOO-001" in messages
    assert ".xlsx" in messages


def test_repository_internal_references_are_not_flagged(tmp_path):
    clean = tmp_path / "clean.md"
    clean.write_text(
        "# 문서\n\n"
        "`docs/layer-responsibilities.md`와 `src/api/routers/activities.py`를 참고한다.\n"
        "변경 이력은 `logs/architecture.md`에 있다.\n",
        encoding="utf-8",
    )

    assert check_file(clean) == []


def test_bad_fixture_is_exempt_from_repository_scan():
    """픽스처는 패턴을 담고 있어야 하므로 저장소 전체 스캔에서는 제외된다."""
    assert "tests/fixtures/bad_external_refs.md" in SELF_EXEMPT

    violations = check_repo(REPO_ROOT, roots=("tests",))

    assert all("bad_external_refs.md" not in violation for violation in violations)
