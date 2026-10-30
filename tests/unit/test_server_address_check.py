"""`scripts/checks/server_address.py`가 실제로 어긋남을 잡는지 확인한다.

배포 서버 주소는 고정 IP가 아니라 바뀐다. 바뀔 때 한 곳을 빠뜨리는 것이 이 검사의 존재 이유이므로,
**빠뜨린 모양을 만들어 실제로 걸리는지** 고정한다 — 통과만 확인하면 아무것도 안 잡는 검사기도
초록불을 낸다.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.checks import server_address


def _address(last_octet: int) -> str:
    """검사에 쓸 주소를 **런타임에 만든다.**

    이 파일에 주소를 글자 그대로 적으면 검사기가 이 파일을 "선언되지 않은 자리가 주소를 들고
    있다"고 잡는다 — 실제로 그렇게 CI가 빨간불이 됐다(로컬에서는 이 파일이 아직 git에 추적되지
    않아 통과했다). 검사기에 `tests/` 예외를 뚫는 대신 이쪽이 규칙을 지키게 한다: 예외를 뚫으면
    테스트가 실제 주소를 박아 둔 경우까지 함께 놓친다.
    """
    return f"10.0.0.{last_octet}:8000"


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """선언된 자리들이 모두 같은 주소를 가진 최소 저장소를 만든다."""
    current = _address(1)
    files = {
        "docs/deployment-gcp.md": f"| API 베이스 URL | `http://{current}` |\n",
        "src/shared/config/settings.py": f'base = "http://{current}"\n',
        "sdk/src/config.ts": f'const X = "http://{current}";\n',
        ".github/workflows/server-verify.yml": f'url: "http://{current}"\n',
        ".env.example": f"API=http://{current}\n",
        "logs/deployment-gcp.md": f"옛 주소는 http://{_address(9)} 이었다\n",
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
    """주소를 바꾸면서 SDK 쪽과 설정 기본값을 빠뜨린 모양 — 이 검사가 존재하는 이유다."""
    (repo / "docs/deployment-gcp.md").write_text(
        f"| API 베이스 URL | `http://{_address(2)}` |\n", encoding="utf-8"
    )
    violations = server_address.find_violations(repo)
    assert any("sdk/src/config.ts" in v and _address(1) in v for v in violations)
    assert any("src/shared/config/settings.py" in v for v in violations)


def test_history_logs_are_not_touched(repo: Path):
    """이력은 그때의 사실이므로 옛 주소가 남아 있어도 위반이 아니다."""
    assert all("logs/" not in v for v in server_address.find_violations(repo))


def test_a_new_undeclared_place_must_be_registered(repo: Path, monkeypatch: pytest.MonkeyPatch):
    # 선언 목록에 없는 아무 파일 — 실재하는 경로를 써야 저장소 경로 검사기를 통과한다.
    new = repo / "scripts/console.py"
    new.parent.mkdir(parents=True, exist_ok=True)
    new.write_text(f'url = "http://{_address(1)}"\n', encoding="utf-8")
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


def test_local_tunnels_and_bind_addresses_are_not_deployment_hosts():
    from scripts.checks.server_address import addresses_in

    assert not addresses_in("http://127.0.0.1:18001 http://0.0.0.0:8000")
    assert addresses_in("http://" + _address(2)) == {_address(2)}


def _named_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, holders: dict) -> Path:
    """베이스 주소가 **이름**인 저장소를 만든다.

    이름을 런타임에 만들지 않는 이유: 이름은 발견 모양(숫자 주소)에 걸리지 않으므로 이 파일에
    글자 그대로 적어도 검사기가 이 파일을 자리로 세지 않는다.
    """
    files = {"docs/deployment-gcp.md": "| API 베이스 URL | `https://api.named-test.kro.kr` |\n"}
    files.update(holders)
    for relative, content in files.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    monkeypatch.setattr(server_address, "tracked_files", lambda _root: sorted(files))
    return tmp_path


_NAMED_HOLDERS = {
    "src/shared/config/settings.py": 'base = "https://api.named-test.kro.kr"\n',
    "sdk/src/config.ts": 'const X = "https://api.named-test.kro.kr";\n',
    ".github/workflows/server-verify.yml": 'url: "https://api.named-test.kro.kr"\n',
    ".env.example": "API=https://api.named-test.kro.kr\n",
}


def test_a_name_shaped_base_url_is_accepted(tmp_path, monkeypatch):
    """베이스 주소가 이름으로 옮겨 가도 검사가 살아 있어야 한다.

    발견 모양(숫자 주소)만 보던 때에는 이름으로 옮기는 순간 **아무것도 주소로 보이지 않아**
    이 검사가 조용히 통과했다 — 막으려던 어긋남이 그때부터 자유로워진다.
    """
    root = _named_repo(tmp_path, monkeypatch, _NAMED_HOLDERS)

    assert server_address.find_violations(root) == []


def test_a_declared_place_that_lost_the_name_is_flagged(tmp_path, monkeypatch):
    """한 자리가 옛 이름을 들고 있으면 잡아야 한다 — 숫자 주소가 없어도."""
    stale = dict(_NAMED_HOLDERS)
    stale["sdk/src/config.ts"] = 'const X = "https://api.old-name.kro.kr";\n'
    root = _named_repo(tmp_path, monkeypatch, stale)

    violations = server_address.find_violations(root)

    assert len(violations) == 1, violations
    assert "sdk/src/config.ts" in violations[0]


def test_third_party_addresses_are_not_counted_as_the_deployment(tmp_path, monkeypatch):
    """저장소에는 서드파티 주소가 수십 개 있다 — 그것들을 자리로 세면 검사가 쓸 수 없게 된다."""
    noisy = dict(_NAMED_HOLDERS)
    # 최상위 이름이 이 저장소에 없는 경로를 쓴다 — 실재하는 경로처럼 적으면 경로 검사가 그
    # 인용을 낡은 것으로 잡는다(실제로 잡혔다).
    noisy["vendor/noise.py"] = '"""문서는 https://docs.python.org 에 있다."""\n'
    root = _named_repo(tmp_path, monkeypatch, noisy)

    assert server_address.find_violations(root) == []
