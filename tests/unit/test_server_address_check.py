"""`scripts/checks/server_address.py`가 실제로 어긋남을 잡는지 확인한다.

주소는 고정 IP가 아니라 바뀐다. 바뀔 때 한 곳을 빠뜨리는 것이 이 검사의 존재 이유이므로,
**빠뜨린 모양을 만들어 실제로 걸리는지** 고정한다 — 통과만 확인하면 아무것도 안 잡는 검사기도
초록불을 낸다.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.checks import server_address


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """선언된 자리들이 모두 같은 주소를 가진 최소 저장소를 만든다."""
    files = {
        "docs/deployment-gcp.md": "| API 베이스 URL | `http://10.0.0.1:8000` |\n",
        "src/shared/config/settings.py": 'base = "http://10.0.0.1:8000"\n',
        "sdk/src/config.ts": 'const X = "http://10.0.0.1:8000";\n',
        ".github/workflows/server-verify.yml": 'url: "http://10.0.0.1:8000"\n',
        ".env.example": "API=http://10.0.0.1:8000\n",
        "logs/deployment-gcp.md": "옛 주소는 http://9.9.9.9:8000 이었다\n",
    }
    for relative, content in files.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    monkeypatch.setattr(server_address, "tracked_files", lambda _root: sorted(files))
    return tmp_path


def test_clean_repo_has_no_violations(repo: Path):
    assert server_address.find_violations(repo) == []


def test_one_place_left_behind_is_caught(repo: Path):
    """주소를 바꾸면서 SDK 쪽을 빠뜨린 모양 — 이 검사가 존재하는 이유다."""
    (repo / "docs/deployment-gcp.md").write_text(
        "| API 베이스 URL | `http://10.0.0.2:8000` |\n", encoding="utf-8"
    )
    violations = server_address.find_violations(repo)
    assert any("sdk/src/config.ts" in v and "10.0.0.1:8000" in v for v in violations)
    assert any("src/shared/config/settings.py" in v for v in violations)


def test_history_logs_are_not_touched(repo: Path):
    """이력은 그때의 사실이므로 옛 주소가 남아 있어도 위반이 아니다."""
    assert all("logs/" not in v for v in server_address.find_violations(repo))


def test_a_new_undeclared_place_must_be_registered(repo: Path, monkeypatch: pytest.MonkeyPatch):
    # 선언 목록에 없는 아무 파일 — 실재하는 경로를 써야 저장소 경로 검사기를 통과한다.
    new = repo / "scripts/console.py"
    new.parent.mkdir(parents=True, exist_ok=True)
    new.write_text('url = "http://10.0.0.1:8000"\n', encoding="utf-8")
    monkeypatch.setattr(
        server_address,
        "tracked_files",
        lambda _root: [
            *server_address.DECLARED_SOURCES,
            "logs/deployment-gcp.md",
            "scripts/console.py",
        ],
    )
    violations = server_address.find_violations(repo)
    assert any("scripts/console.py" in v and "선언 목록에 없다" in v for v in violations)


def test_a_declared_place_that_lost_the_address_is_caught(repo: Path):
    (repo / ".env.example").write_text("API=\n", encoding="utf-8")
    violations = server_address.find_violations(repo)
    assert any(".env.example" in v and "목록에서 지울 것" in v for v in violations)


def test_unreadable_single_source_table_is_reported(repo: Path):
    (repo / "docs/deployment-gcp.md").write_text("주소가 적혀 있지 않다\n", encoding="utf-8")
    violations = server_address.find_violations(repo)
    assert len(violations) == 1
    assert "하나로 읽을 수 없다" in violations[0]


def test_the_real_repository_is_consistent():
    assert server_address.find_violations(Path(__file__).resolve().parents[2]) == []
