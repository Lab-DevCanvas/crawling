"""
`scripts/checks/repo_paths.py`(CLI 진입점: `scripts/check_repo_paths.py`) 자체 테스트.

역할/범위: "문서·주석이 인용한 저장소 안 경로는 실재해야 한다"는 규칙을 강제하는 검사기가
위반 픽스처를 잡아내고, 자리표시자·`sdk/` 기준 경로·의도적으로 없는 경로에는 오탐을 내지
않는지 검증한다. "저장소 전체에 위반 0건" 자체는 여기가 아니라 CI 스텝
(`.github/workflows/ci.yml`의 `python scripts/check_repo_paths.py`)과 pre-commit 훅이 강제한다 —
검사 범위(`DEFAULT_ROOTS`)를 한 곳에서만 정의하기 위해서다.
"""

import subprocess
from pathlib import Path

from scripts.checks.repo_paths import (
    DEFAULT_ROOTS,
    KNOWN_ABSENT,
    SELF_EXEMPT,
    check_file,
    check_repo,
    top_level_dirs,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
BAD_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "bad_repo_paths.md"


def test_detects_missing_paths_in_bad_fixture():
    """픽스처의 "위반" 줄 넷만 정확히 잡아야 한다."""
    violations = check_file(REPO_ROOT, BAD_FIXTURE)

    messages = " | ".join(violations)
    assert len(violations) == 4, violations
    for fragment in (
        "src/core/services/normalize.py",
        "tests/unit/test_run_collectors.py",
        "docs/migration.md",
        "core/services/refinement_runner.py",
    ):
        assert fragment in messages, (fragment, messages)


def test_existing_paths_and_placeholders_are_not_flagged(tmp_path):
    clean = tmp_path / "clean.md"
    clean.write_text(
        "# 문서\n\n"
        "실패 격리는 `src/core/services/collection/crawl_runner.py`의 `run_all()`에 있다.\n"
        "예외 카탈로그는 `docs/exceptions.md`가 소유한다.\n"
        "수집기는 `src/collectors/<category>/<site>/__main__.py`로 단독 실행한다.\n"
        "로컬 저장 경로는 `res/results_YYYY-MM-DD.json`이다.\n"
        "삭제는 `DELETE /raw/{source}/{native_id}`다.\n"
        "SDK 코어는 `src/client.ts`(경로는 `sdk/` 기준)다.\n"
        "훅 대상은 `^src/collectors/registry\\.py$` 정규식으로 적는다.\n",
        encoding="utf-8",
    )

    assert check_file(REPO_ROOT, clean) == []


def test_relative_links_resolve_against_the_citing_file():
    """마크다운 상대 링크는 저장소 루트가 아니라 그 링크가 있는 파일 기준으로 해석한다."""
    violations = check_file(REPO_ROOT, REPO_ROOT / "docs" / "README.md")

    assert violations == []


def test_known_absent_entries_are_really_absent():
    """`KNOWN_ABSENT`가 낡지 않게 — 여기 적힌 경로가 생겼으면 목록에서 빼야 한다.

    판정 기준은 "디스크에 있는가"가 아니라 "저장소에 커밋돼 있는가"다. 코드젠 산출물은
    로컬에서 생성 스크립트를 돌리면 디스크에 생기지만 커밋되지 않으므로, clone만 한 사람에게는
    여전히 없는 경로다 — 문서가 그 이름을 인용해도 되는지는 커밋된 상태로 판단해야 한다.
    """
    tracked = {
        line.strip()
        for line in subprocess.run(
            ["git", "ls-files"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.splitlines()
        if line.strip()
    }

    def is_committed(cited: str) -> bool:
        candidates = (cited.rstrip("/"), f"sdk/{cited.rstrip('/')}")
        return any(
            path == candidate or path.startswith(f"{candidate}/")
            for candidate in candidates
            for path in tracked
        )

    now_existing = [cited for cited in KNOWN_ABSENT if is_committed(cited)]

    assert now_existing == [], now_existing


def test_bad_fixture_is_exempt_from_repository_scan():
    """픽스처는 없는 경로를 담고 있어야 하므로 저장소 전체 스캔에서는 제외된다."""
    assert "tests/fixtures/bad_repo_paths.md" in SELF_EXEMPT

    violations = check_repo(REPO_ROOT, roots=("tests",))

    assert all("bad_repo_paths.md" not in violation for violation in violations)


def test_top_level_dirs_are_read_from_the_repository():
    """최상위 폴더 목록은 손으로 적지 않는다 — 읽어온 이름이 전부 실제 폴더여야 한다."""
    names = top_level_dirs(REPO_ROOT)

    assert names, "최상위 폴더를 하나도 못 읽었다"
    for name in names:
        assert (REPO_ROOT / name).is_dir(), name
    assert {"src", "scripts", "tests", "docs", "logs", ".github"} <= set(names)


def test_missing_path_under_a_real_top_level_dir_is_flagged(tmp_path):
    """실재하는 최상위 폴더로 시작하지만 그 아래 파일이 없으면 잡는다."""
    doc = tmp_path / "doc.md"
    doc.write_text("자세한 내용은 docs/does-not-exist.md 참고.", encoding="utf-8")

    violations = check_file(REPO_ROOT, doc)

    assert len(violations) == 1, violations
    assert "docs/does-not-exist.md" in violations[0]


def test_stale_path_without_the_top_level_folder_is_flagged(tmp_path):
    """최상위 폴더를 뗀 표기도 인용이다 — 끝이 같은 파일이 저장소에 없으면 잡는다."""
    doc = tmp_path / "doc.md"
    doc.write_text("정제 배치는 `core/services/refinement_runner.py`가 돈다.", encoding="utf-8")

    violations = check_file(REPO_ROOT, doc)

    assert len(violations) == 1, violations
    assert "core/services/refinement_runner.py" in violations[0]


def test_path_without_the_top_level_folder_that_exists_is_not_flagged(tmp_path):
    """같은 표기라도 끝이 같은 파일이 실재하면 위반이 아니다(오탐 방지)."""
    doc = tmp_path / "doc.md"
    doc.write_text(
        "예외 베이스는 `errors/base.py`이고, 정제 배치는 "
        "`services/refinement/refinement_runner.py`가 돈다.\n"
        "응답 타입은 `application/json`이다.\n",
        encoding="utf-8",
    )

    assert check_file(REPO_ROOT, doc) == []


def test_path_under_an_unknown_top_level_name_is_not_flagged(tmp_path):
    """최상위 폴더가 아닌 이름으로 시작하는 표기는 저장소 루트 기준 경로가 아니다.

    수집기의 로컬 저장 경로처럼 모듈 디렉터리 기준으로 적는 상대 표기를 루트 경로로 오해하지
    않아야 한다.
    """
    doc = tmp_path / "doc.md"
    doc.write_text("로컬 저장 경로는 res/results_2026-01-01.json이다.", encoding="utf-8")

    assert check_file(REPO_ROOT, doc) == []


def test_build_output_under_a_committed_folder_is_not_flagged(tmp_path):
    """빌드가 만드는 자리는 clone 직후에 없는 것이 정상이다.

    `dist/`로 시작하는 표기는 이미 판정 대상이 아니었다. 그 자리가 커밋된 폴더 **아래**에
    있을 때도 같은 이유가 성립하는데, 시작하는 이름이 커밋돼 있다는 것만으로 판정 대상이 되면
    빌드 결과를 가리키는 코드가 전부 위반이 된다 — 그리고 그 실패는 로컬에서는 보이지 않고
    (빌드해 둔 상태라 파일이 있다) 깨끗한 체크아웃에서만 나타난다.
    """
    module = tmp_path / "harness.mjs"
    module.write_text('await import("../../sdk/dist/index.js");', encoding="utf-8")

    assert check_file(REPO_ROOT, module) == []


def test_a_stale_path_in_the_same_folder_is_still_flagged(tmp_path):
    """빌드 결과를 풀어 준 것이 그 폴더 전체를 풀어 주지는 않는다."""
    module = tmp_path / "harness.mjs"
    module.write_text('await import("../../sdk/src/no_such_module.ts");', encoding="utf-8")

    violations = check_file(REPO_ROOT, module)

    assert len(violations) == 1, violations
    assert "no_such_module.ts" in violations[0]


def test_typescript_sdk_sources_are_checked():
    """`sdk/`의 `.ts`/`.mjs`도 경로 인용을 담으므로 검사 대상이다 — 저장소 전체에 위반이 없다."""
    assert "sdk" in DEFAULT_ROOTS
    assert check_repo(REPO_ROOT, roots=("sdk",)) == []


def test_stale_sdk_relative_path_is_flagged(tmp_path):
    """`sdk/` 기준 경로는 인정하되, 그 기준으로도 없는 경로는 잡는다."""
    source = tmp_path / "errors.ts"
    source.write_text("// 설명은 src/generated/gone.ts에 있다\n", encoding="utf-8")

    violations = check_file(REPO_ROOT, source)

    assert len(violations) == 1, violations
    assert "src/generated/gone.ts" in violations[0]


def test_root_config_files_are_checked():
    """루트 설정 파일도 실제 경로를 인용한다 — per-file-ignore와 무시 규칙이 대표적이다."""
    roots = ("pyproject.toml", "Dockerfile", ".env.example", ".gitignore", ".dockerignore")
    for root in roots:
        assert root in DEFAULT_ROOTS, root
    assert check_repo(REPO_ROOT, roots=roots) == []


def test_stale_per_file_ignore_path_is_flagged(tmp_path):
    """per-file-ignore가 가리키는 파일이 옮겨지면 ignore가 조용히 꺼진다 — 그것을 잡는다."""
    config = tmp_path / "pyproject.toml"
    config.write_text(
        '[tool.ruff.lint.per-file-ignores]\n"src/core/gone/runner.py" = ["T20"]\n',
        encoding="utf-8",
    )

    violations = check_file(REPO_ROOT, config)

    assert len(violations) == 1, violations
    assert "src/core/gone/runner.py" in violations[0]


def test_external_url_path_is_not_local_but_adjacent_local_path_is_checked(tmp_path):
    doc = tmp_path / "doc.md"
    doc.write_text(
        "[공식 문서](https://example.org/billing/docs/how-to/budgets) docs/does-not-exist.md",
        encoding="utf-8",
    )
    violations = check_file(REPO_ROOT, doc)
    assert len(violations) == 1
    assert "docs/does-not-exist.md" in violations[0]


def test_a_relative_link_inside_code_is_not_judged(tmp_path):
    """코드 파일 안의 상대 링크는 **내보낼 글**이고, 그 글이 어디에 쓰일지는 알 수 없다.

    문서 생성기가 그렇다 — 링크는 생성된 트리 안에서 성립하지, 생성기의 이웃에서 성립하지
    않는다. 그것을 낡은 인용으로 잡으면 생성기를 둘 수 없게 된다.
    """
    generator = tmp_path / "gen-docs.mjs"
    generator.write_text('lines.push("- [에러 참조](./errors.md)");\n', encoding="utf-8")

    assert check_file(REPO_ROOT, generator) == []


def test_a_relative_link_inside_markdown_is_still_judged(tmp_path):
    """마크다운 안에서는 그 파일의 이웃이 뜻이다 — 거기서는 낡은 링크를 잡아야 한다."""
    document = tmp_path / "doc.md"
    document.write_text("자세한 것은 [여기](./no_such_file.md).\n", encoding="utf-8")

    violations = check_file(REPO_ROOT, document)

    assert len(violations) == 1, violations
    assert "no_such_file.md" in violations[0]


def test_a_url_route_is_not_read_as_a_repo_path(tmp_path):
    """API가 여는 **길**은 저장소 경로가 아니다.

    최상위 폴더 이름과 겹치는 길을 열면(`/marketing/cards`) 검사기가 "실재하지 않는 경로"로
    보고했다. 그 보고를 따르면 **맞는 코드를 고치게 된다** — 규칙이 틀린 자리다.
    """
    module = tmp_path / "router.py"
    module.write_text('router = APIRouter(prefix="/marketing/cards")', encoding="utf-8")

    assert check_file(REPO_ROOT, module) == []


def test_a_relative_citation_after_a_slash_is_still_checked(tmp_path):
    """`../`로 시작하는 인용은 **여전히 본다** — 그쪽은 진짜 저장소 경로다.

    위의 완화가 여기까지 번지면 규칙이 할 수 있는 일을 통째로 잃는다.
    """
    module = tmp_path / "harness.mjs"
    module.write_text('import("../../sdk/src/no_such.ts");', encoding="utf-8")

    violations = check_file(REPO_ROOT, module)

    assert len(violations) == 1, violations
