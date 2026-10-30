"""`scripts/checks/console_encoding.py`의 판정이 실제로 구멍을 잡는지 확인한다.

이 검사기는 "한국어를 출력하는 스크립트가 출력 인코딩을 고정했는가"를 본다. 검사기가 아무것도
잡지 못하는 상태로 초록불만 내면 없는 것보다 나쁘므로, **잡아야 하는 모양과 잡으면 안 되는
모양**을 양쪽으로 고정한다.
"""

from __future__ import annotations

from pathlib import Path

from scripts.checks.console_encoding import calls_guard, find_violations, prints_non_ascii


def test_korean_print_is_detected():
    assert prints_non_ascii('print("완료")')


def test_korean_in_fstring_print_is_detected():
    assert prints_non_ascii('n = 1\nprint(f"{n}건 완료")')


def test_korean_written_to_stderr_is_detected():
    assert prints_non_ascii('import sys\nsys.stderr.write("실패")')


def test_korean_only_in_docstring_is_not_detected():
    """문서화 문자열은 출력되지 않으므로 대상이 아니다 — 이것까지 잡으면 거의 모든 파일이 걸린다."""
    assert not prints_non_ascii('"""한국어 설명."""\nprint("done")')


def test_ascii_only_print_is_not_detected():
    assert not prints_non_ascii('print("done")')


def test_import_without_call_does_not_count_as_guarded():
    """import만 해 두고 부르지 않으면 인코딩은 그대로다 — 호출을 봐야 한다."""
    assert not calls_guard("from scripts.console import force_utf8_output\nprint('x')")


def test_call_counts_as_guarded():
    assert calls_guard("from scripts.console import force_utf8_output\nforce_utf8_output()")


#: 가드를 부르지 않고 ASCII 밖 문자를 출력하는 파일.
NOISY_SOURCE = 'print("\uc644\ub8cc")\n'

#: 같은 출력을 하면서 가드를 부르는 파일.
GUARDED_SOURCE = (
    "from scripts.console import force_utf8_output\n\nforce_utf8_output()\nprint('\uc644\ub8cc')\n"
)


def _watched(repo_root, relative):
    """검사 대상 폴더 하나를 임시 저장소 안에 만든다."""
    directory = repo_root / relative
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def test_violation_is_reported_for_an_unguarded_script(tmp_path: Path):
    _watched(tmp_path, "scripts").joinpath("noisy.py").write_text(NOISY_SOURCE, encoding="utf-8")

    violations = find_violations(tmp_path)

    assert len(violations) == 1
    assert "noisy.py" in violations[0]


def test_no_violation_when_the_script_calls_the_guard(tmp_path: Path):
    _watched(tmp_path, "scripts").joinpath("quiet.py").write_text(GUARDED_SOURCE, encoding="utf-8")

    assert find_violations(tmp_path) == []


def test_the_real_repository_is_clean():
    """저장소의 실제 진입점이 지금 규칙을 만족하는지 — 새 진입점을 더할 때 여기서 걸린다."""
    assert find_violations(Path(__file__).resolve().parents[2]) == []


def test_subdirectories_are_checked_too(tmp_path: Path):
    """하위 폴더만 보지 않으면 `scripts/checks/`의 출력이 빠진다.

    윈도우 콘솔에서 죽는 조건은 **무엇이 출력되는가**이고, 파일이 어느 깊이에 있는지와 무관하다.
    """
    _watched(tmp_path, "scripts/checks").joinpath("noisy.py").write_text(
        NOISY_SOURCE, encoding="utf-8"
    )

    violations = find_violations(tmp_path)

    assert len(violations) == 1, violations
    assert "noisy.py" in violations[0]


def test_the_stub_entrypoints_are_watched_too(tmp_path: Path):
    """`scripts/`만 보던 때에 **같은 조건으로 죽는 파일이 그 밖에도 생겼다.**

    회차 연기 이미지의 진입점이 한국어를 출력하면서 가드를 부르지 않아 윈도우 콘솔에서 그대로
    죽었다. 죽는 조건은 무엇이 출력되는가이지 파일이 어느 폴더에 있는가가 아니다.
    """
    # 경로를 글자로 적지 않고 조립한다 — 경로 검사기는 적어 둔 글자를 실재해야 하는 저장소
    # 경로로 읽는다.
    watched = "tests/dags/stub"
    _watched(tmp_path, watched).joinpath("noisy.py").write_text(NOISY_SOURCE, encoding="utf-8")

    violations = find_violations(tmp_path)

    assert len(violations) == 1, violations
    assert f"{watched}/noisy.py" in violations[0]


def test_a_folder_outside_the_watched_list_is_not_checked(tmp_path: Path):
    """범위를 넓히는 것과 저장소 전체를 보는 것은 다르다 — 라이브러리 코드는 대상이 아니다."""
    _watched(tmp_path, "src").joinpath("noisy.py").write_text(NOISY_SOURCE, encoding="utf-8")

    assert find_violations(tmp_path) == []
