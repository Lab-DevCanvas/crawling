"""
`scripts/checks/external_refs.py`(CLI 진입점: `scripts/check_external_refs.py`) 자체 테스트.

역할/범위: "저장소 밖 자료를 가리키는 참조를 남기지 않는다"는 규칙을 강제하는 검사기가
위반 픽스처를 잡아내고 저장소 안 참조에는 오탐을 내지 않는지 검증한다. "저장소 전체에 위반 0건"
자체는 여기가 아니라 CI 스텝(`.github/workflows/ci.yml`의 `python scripts/check_external_refs.py`)과
pre-commit 훅이 강제한다 — 검사 범위(`DEFAULT_ROOTS`)를 한 곳에서만 정의하기 위해서다.
"""

from pathlib import Path

from scripts.checks.external_refs import (
    DEFAULT_ROOTS,
    PATTERNS,
    SELF_EXEMPT,
    check_file,
    check_repo,
)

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


def test_interview_round_references_are_flagged(tmp_path):
    """`N회차 인터뷰`처럼 회차를 붙인 인터뷰 인용도 저장소 밖 참조다."""
    doc = tmp_path / "doc.md"
    doc.write_text(
        "회차 인터뷰에서 나온 기준이다.\n3회차 인터뷰에서 결정했다.\n인터뷰 회차마다 정리한다.\n",
        encoding="utf-8",
    )

    violations = check_file(doc)

    assert len(violations) == 3, violations


def test_round_numbers_in_the_domain_are_not_flagged(tmp_path):
    """`회차`는 공고 도메인의 정상 용법이기도 하다 — 인터뷰와 붙지 않으면 잡지 않는다."""
    clean = tmp_path / "clean.md"
    clean.write_text(
        "같은 공고의 다른 회차/시기는 별개 문서로 본다.\n제목이 `3회차 모집`이어도 같은 규칙이다.\n",
        encoding="utf-8",
    )

    assert check_file(clean) == []


def test_typescript_sdk_is_inside_the_checked_scope(tmp_path):
    """`sdk/`의 `.ts`/`.mjs`/`.json`도 저장소에 커밋되므로 같은 규칙을 받는다."""
    (tmp_path / "sdk" / "scripts").mkdir(parents=True)
    (tmp_path / "sdk" / "scripts" / "gen.mjs").write_text(
        "// 이 스크립트는 검수 후에 돌린다.\n", encoding="utf-8"
    )
    (tmp_path / "sdk" / "src").mkdir()
    (tmp_path / "sdk" / "src" / "client.ts").write_text(
        "// GraphNode 저장소의 클라이언트와 같은 모양이다.\n", encoding="utf-8"
    )

    violations = check_repo(tmp_path, roots=("sdk",))

    messages = " | ".join(violations)
    assert len(violations) == 2, violations
    assert "gen.mjs" in messages
    assert "client.ts" in messages


def test_codegen_and_dependency_output_is_outside_the_scope(tmp_path):
    """코드젠·빌드 산출물과 내려받은 의존성은 clone에 없으므로 규칙의 적용 대상이 아니다."""
    generated = tmp_path / "sdk" / "src" / "generated"
    generated.mkdir(parents=True)
    (generated / "endpoints.ts").write_text("// 검수 대상\n", encoding="utf-8")
    modules = tmp_path / "sdk" / "node_modules" / "pkg"
    modules.mkdir(parents=True)
    (modules / "index.mjs").write_text("// 검수 대상\n", encoding="utf-8")

    assert check_repo(tmp_path, roots=("sdk",)) == []


def test_root_file_without_a_text_suffix_is_checked(tmp_path):
    """`Dockerfile`처럼 확장자가 없는 루트 파일도 이름으로 지목하면 검사한다."""
    (tmp_path / "Dockerfile").write_text("# GraphNode용 이미지\n", encoding="utf-8")

    violations = check_repo(tmp_path, roots=("Dockerfile",))

    assert len(violations) == 1, violations
    assert "Dockerfile:1" in violations[0]


def test_default_roots_cover_the_committed_tree():
    """검사 범위가 조용히 좁아지지 않게 — 커밋되는 상위 항목이 전부 들어 있어야 한다."""
    for root in ("src", "scripts", "sdk", "tests", "docs", "logs", "cron", ".github"):
        assert root in DEFAULT_ROOTS, root
    for root in (
        "Dockerfile",
        "pyproject.toml",
        ".env.example",
        ".pre-commit-config.yaml",
        ".gitignore",
        ".dockerignore",
    ):
        assert root in DEFAULT_ROOTS, root


def test_bad_fixture_is_exempt_from_repository_scan():
    """픽스처는 패턴을 담고 있어야 하므로 저장소 전체 스캔에서는 제외된다."""
    assert "tests/fixtures/bad_external_refs.md" in SELF_EXEMPT

    violations = check_repo(REPO_ROOT, roots=("tests",))

    assert all("bad_external_refs.md" not in violation for violation in violations)
