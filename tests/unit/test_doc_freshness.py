"""신선도 검사가 **실제로 잡는가.**

이 저장소는 현재 상태 문서의 판 머리말과 짝이 되는 `logs/` 이력으로 손으로 쓴 사실의 신선도를
지킨다. 그런데 `check_doc_format`은 머리말의 **모양**만 보므로, 문서를 고치고 날짜를 두고 와도
아무것도 실패하지 않는다.

실제로 그랬다: 목차 표를 늘리고 머리말 단락을 새로 쓰고도 판이 그대로였고, 짝이 되는 로그의
최신 항목은 **지워진 내용을 설명**하고 있었다. 다음 사람이 그 로그를 읽으면 이미 없는 사실을
현재로 읽는다. 문서 전체를 재면 마흔일곱 개 중 스물다섯 개가 낡아 있었다.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from scripts.checks.doc_freshness import (
    check_repo,
    find_base,
    header_date,
    last_touched,
)

CRAWLING_ROOT = Path(__file__).resolve().parents[2]

HEADER = "> 버전: 1.0 · 최종 갱신: 2020-01-01\n> 역할/범위: 시험용.\n\n# 제목\n"


def _repo(root: Path) -> None:
    """작은 git 저장소 하나 — `main`을 기준으로 쓴다."""
    run = lambda *args: subprocess.run(  # noqa: E731
        ["git", *args], cwd=root, check=True, capture_output=True
    )
    run("init", "-q", "-b", "main")
    run("config", "user.email", "t@example.invalid")
    run("config", "user.name", "t")
    (root / "docs").mkdir()
    (root / "docs" / "thing.md").write_text(HEADER, encoding="utf-8")
    run("add", "-A")
    run("commit", "-q", "-m", "첫 커밋")
    # 작업은 **다른 가지**에서 한다 — `main`에서 작업하면 기준과 HEAD가 같이 움직여서
    # 비교할 것이 없어진다.
    run("checkout", "-q", "-b", "work")


def test_the_real_repository_is_fresh():
    """지금 저장소에 위반이 없는지 — 이 시험이 관문의 본래 일이다."""
    assert check_repo(CRAWLING_ROOT) == []


def test_a_changed_document_with_a_stale_header_is_caught(tmp_path):
    """고쳤는데 머리말을 두고 오면 잡힌다."""
    _repo(tmp_path)
    doc = tmp_path / "docs" / "thing.md"
    doc.write_text(HEADER + "\n새 줄을 더했다.\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-q", "-m", "문서를 고치고 머리말은 두고 왔다"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
    )
    violations = check_repo(tmp_path)

    assert len(violations) == 1
    assert f"docs/{'thing'}.md" in violations[0]
    assert "머리말이 그대로다" in violations[0]


def test_bumping_the_header_clears_it(tmp_path):
    """날짜를 올리면 통과한다 — 그러지 않으면 고칠 방법이 없다는 뜻이 된다."""
    _repo(tmp_path)
    doc = tmp_path / "docs" / "thing.md"
    today = subprocess.run(
        ["git", "log", "-1", "--format=%cs"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    doc.write_text(HEADER.replace("2020-01-01", today) + "\n새 줄.\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-q", "-m", "고치고 머리말도 올렸다"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
    )
    assert check_repo(tmp_path) == []


def test_a_file_without_the_header_is_not_judged(tmp_path):
    """머리말이 없는 파일(코드·로그)에는 이 규칙이 없다 — 있으면 모든 커밋이 막힌다."""
    _repo(tmp_path)
    (tmp_path / "code.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-q", "-m", "코드"], cwd=tmp_path, check=True, capture_output=True
    )
    assert check_repo(tmp_path) == []


def test_without_a_base_it_passes_instead_of_guessing(tmp_path):
    """비교 기준이 없으면 통과한다.

    얕게 받은 저장소에서는 알 수 없는 것이고, 알 수 없을 때 위반을 만들면 사람이 할 수 있는 일이
    없다 — 그런 검사는 곧 무시된다. 대신 CI가 전체 이력을 받는다.
    """
    subprocess.run(
        ["git", "init", "-q", "-b", "feature"], cwd=tmp_path, check=True, capture_output=True
    )

    assert find_base(tmp_path) == ""
    assert check_repo(tmp_path) == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("> 버전: 2.1 · 최종 갱신: 2026-12-11\n", "2026-12-11"),
        ("> 버전: 2.1\n", ""),
        ("아무 머리말도 없다\n", ""),
    ],
)
def test_the_header_is_read_exactly(tmp_path, text, expected):
    """머리말을 잘못 읽으면 판정 전체가 무의미하다."""
    (tmp_path / "doc.md").write_text(text, encoding="utf-8")

    assert header_date(tmp_path, "doc.md") == expected


def test_a_missing_file_does_not_crash(tmp_path):
    """지운 문서도 비교 목록에 올라온다 — 그 자리에서 터지면 검사가 아예 돌지 못한다."""
    assert header_date(tmp_path, "없는파일.md") == ""
    assert last_touched(tmp_path, "없는파일.md", "main") == ""
