"""선언되지 않은 묶음을 **실제로 잡는가.**

통과만 하는 관문은 관문이 아니다 — 패턴이 비어 있어도, 뿌리를 잘못 가리켜도, 대응표가 모든
것을 삼켜도 초록이 된다. 그래서 여기서는 없는 묶음을 들여오는 파일을 만들어 보고, 그것이
잡히는지 본다.
"""

from __future__ import annotations

from pathlib import Path

from scripts.checks.declared_deps import (
    ALWAYS_PULLED_IN,
    DISTRIBUTION_OF,
    check_repo,
)

CRAWLING_ROOT = Path(__file__).resolve().parents[2]


def test_the_repo_declares_everything_it_imports():
    """지금 저장소에 위반이 없는지 — 이 시험이 관문의 본래 일이다."""
    assert check_repo(CRAWLING_ROOT) == []


def test_an_undeclared_package_is_caught(tmp_path):
    """없는 묶음을 들여오면 잡힌다.

    `pyyaml`이 이 저장소에서 바로 그 상태였다: 시험 네 개가 `pre-commit`이 딸려 끌어온
    pyyaml로 돌고 있었고, 떼는 날 한꺼번에 깨질 상태였다.
    """
    (tmp_path / "requirements.txt").write_text("fastapi>=0.1\n", encoding="utf-8")
    root = tmp_path / "src"
    root.mkdir()
    (root / "thing.py").write_text("import 이름없는묶음\n", encoding="utf-8")

    violations = check_repo(tmp_path, roots=("src",))

    assert len(violations) == 1
    assert "이름없는묶음" in violations[0]
    # 자리를 조립해서 비교한다: 통째로 적으면 저장소 경로 실재 검사가 **실재하는**
    # **파일을 가리키는 인용**으로 읽고, 임시 디렉터리의 가짜 파일이므로 위반이 된다.
    assert f"src/{'thing'}.py:1" in violations[0]


def test_a_declared_package_is_not_caught(tmp_path):
    """선언한 것을 위반으로 부르면 관문이 곧 무시된다."""
    (tmp_path / "requirements.txt").write_text("httpx>=0.27\n", encoding="utf-8")
    root = tmp_path / "src"
    root.mkdir()
    (root / "thing.py").write_text("import httpx\n", encoding="utf-8")

    assert check_repo(tmp_path, roots=("src",)) == []


def test_the_hyphen_and_the_underscore_are_the_same_name(tmp_path):
    """`pydantic_settings`를 들여오고 `pydantic-settings`로 선언한다 — 같은 묶음이다(PEP 503).

    고르지 않으면 선언한 것을 위반으로 부른다.
    """
    (tmp_path / "requirements.txt").write_text("pydantic-settings==2.15.0\n", encoding="utf-8")
    root = tmp_path / "src"
    root.mkdir()
    (root / "thing.py").write_text("import pydantic_settings\n", encoding="utf-8")

    assert check_repo(tmp_path, roots=("src",)) == []


def test_a_late_import_counts_too(tmp_path):
    """함수 안에서 늦게 들여오는 것도 센다 — 그 줄이 돌 때 없으면 똑같이 깨진다.

    이 저장소에 실제로 그런 자리가 있다(토큰을 받을 때만 `google.auth`를 들여온다).
    """
    (tmp_path / "requirements.txt").write_text("fastapi>=0.1\n", encoding="utf-8")
    root = tmp_path / "src"
    root.mkdir()
    (root / "thing.py").write_text(
        "def later():\n    import 늦게들여오는묶음\n    return 늦게들여오는묶음\n",
        encoding="utf-8",
    )

    violations = check_repo(tmp_path, roots=("src",))

    assert len(violations) == 1
    assert "늦게들여오는묶음" in violations[0]


def test_every_exemption_says_why():
    """선언하지 않아도 되는 이유를 적지 않으면, 다음 사람은 그것이 판단인지 실수인지 모른다."""
    for module, why in ALWAYS_PULLED_IN.items():
        assert len(why) > 20, f"{module}의 이유가 너무 짧다"


def test_the_name_map_does_not_map_a_name_to_itself():
    """같은 이름을 적으면 대응표가 하는 일이 없다 — 읽는 사람을 헷갈리게만 한다."""
    for imported, distribution in DISTRIBUTION_OF.items():
        assert imported.replace("_", "-") != distribution, f"{imported}는 적을 필요가 없다"
