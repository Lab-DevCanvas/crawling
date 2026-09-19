"""
`scripts/checks/external_refs.py`(CLI 진입점: `scripts/check_external_refs.py`) 자체 테스트.

역할/범위: "저장소 밖 자료를 가리키는 참조를 남기지 않는다"는 규칙을 강제하는 검사기가
위반 픽스처를 잡아내고 저장소 안 참조에는 오탐을 내지 않는지 검증한다. "저장소 전체에 위반 0건"
자체는 여기가 아니라 CI 스텝(`.github/workflows/ci.yml`의 `python scripts/check_external_refs.py`)과
pre-commit 훅이 강제한다 — 검사 범위(`DEFAULT_ROOTS`)를 한 곳에서만 정의하기 위해서다.
"""

from pathlib import Path

from scripts.checks.external_refs import PATTERNS, SELF_EXEMPT, check_file, check_repo

REPO_ROOT = Path(__file__).resolve().parents[2]
BAD_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "bad_external_refs.md"


def test_detects_every_pattern_in_bad_fixture():
    """픽스처가 패턴마다 한 줄씩 담고 있으므로, 잡힌 위반 수가 패턴 수와 같아야 한다."""
    violations = check_file(BAD_FIXTURE)

    messages = " | ".join(violations)
    assert len(violations) == len(PATTERNS), violations
    for fragment in (
        "REQ-FOO-001",
        ".xlsx",
        "GraphNode",
        "Project/crawling",
        "seed가",
        "서브에이전트",
        "라운드",
        "검수",
        "완료조건",
        "0단계",
    ):
        assert fragment in messages, (fragment, messages)


def test_repository_internal_references_are_not_flagged(tmp_path):
    clean = tmp_path / "clean.md"
    clean.write_text(
        "# 문서\n\n"
        "`docs/layer-responsibilities.md`와 `src/api/routers/activities.py`를 참고한다.\n"
        "허용값의 유일 진실은 `src/core/services/refinement/categorization.py`의 `CATEGORY_CHOICES`다.\n"
        "변경 이력은 `logs/architecture.md`에 있다.\n"
        "`find_next_sibling()`으로 다음 형제 노드를 찾는다.\n"
        "테스트 헬퍼 `_seed()`가 fake DB에 문서를 넣는다.\n"
        "`_seed_bokjiro_activity()`가 픽스처를 넣는다.\n",
        encoding="utf-8",
    )

    assert check_file(clean) == []


def test_bad_fixture_is_exempt_from_repository_scan():
    """픽스처는 패턴을 담고 있어야 하므로 저장소 전체 스캔에서는 제외된다."""
    assert "tests/fixtures/bad_external_refs.md" in SELF_EXEMPT

    violations = check_repo(REPO_ROOT, roots=("tests",))

    assert all("bad_external_refs.md" not in violation for violation in violations)
