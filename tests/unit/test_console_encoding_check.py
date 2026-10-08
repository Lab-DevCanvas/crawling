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


def test_violation_is_reported_for_an_unguarded_script(tmp_path: Path):
    (tmp_path / "noisy.py").write_text('print("완료")\n', encoding="utf-8")
    violations = find_violations(tmp_path)
    assert len(violations) == 1
    assert "noisy.py" in violations[0]


def test_no_violation_when_the_script_calls_the_guard(tmp_path: Path):
    (tmp_path / "quiet.py").write_text(
        "from scripts.console import force_utf8_output\n\nforce_utf8_output()\nprint('완료')\n",
        encoding="utf-8",
    )
    assert find_violations(tmp_path) == []


def test_the_real_scripts_directory_is_clean():
    """저장소의 실제 스크립트가 지금 규칙을 만족하는지 — 새 스크립트를 더할 때 여기서 걸린다."""
    assert find_violations(Path(__file__).resolve().parents[2] / "scripts") == []


def test_subdirectories_are_checked_too(tmp_path: Path):
    """하위 폴더만 보지 않으면 `scripts/checks/`의 출력이 빠진다.

    윈도우 콘솔에서 죽는 조건은 **무엇이 출력되는가**이고, 파일이 어느 깊이에 있는지와 무관하다.
    """
    nested = tmp_path / "checks"
    nested.mkdir()
    (nested / "noisy.py").write_text('print("완료")\n', encoding="utf-8")

    violations = find_violations(tmp_path)

    assert len(violations) == 1, violations
    assert "noisy.py" in violations[0]
