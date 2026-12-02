"""
이름을 내보내는 진입점의 계약을 고정한다 — **무엇을 찍고 어떤 종료 코드로 끝나는가.**

왜 필요한가: 그 출력이 배포가 기계로 보내는 값의 집합을 정한다. 이름이 하나도 잡히지 않는
상태를 0으로 끝내면 배포가 **아무 값도 보내지 않고 성공한다** — 그러면 저장소에 값을 넣어도
기능이 조용히 꺼진 채로 남는다. 그 경계가 이 파일이 지키는 것이다.
"""

from __future__ import annotations

import subprocess
import sys

from scripts import orchestrator_env_names


def test_names_are_printed_one_per_line(capsys):
    """렌더러가 한 줄에 하나로 읽는다 — 모양이 바뀌면 그쪽이 조용히 빈 결과를 낸다."""
    assert orchestrator_env_names.main() == 0

    printed = capsys.readouterr().out.splitlines()
    assert "FAILURE_WEBHOOK_URL" in printed
    assert printed == sorted(set(printed))


def test_finding_nothing_is_a_failure(monkeypatch, tmp_path, capsys):
    """통로의 이름이 바뀌어 하나도 못 찾는 상태를 성공으로 끝내면 배포가 빈손으로 성공한다."""
    empty = tmp_path / "_config.py"
    empty.write_text("VALUE = read_environment('SOME_NAME', 'x')\n", encoding="utf-8")
    monkeypatch.setattr(orchestrator_env_names, "CONFIG", empty)

    assert orchestrator_env_names.main() == 1
    assert "이름을" in capsys.readouterr().err


def test_the_module_can_be_run_as_a_program():
    """배포 셸이 `python -m`으로 부른다 — 그 경로가 실제로 0으로 끝나는지 본다.

    전에는 이 시험이 `raise SystemExit(main())`을 `pytest.raises`로 받았다. 자기가 던진 것을
    자기가 잡는 꼴이라 **프로그램으로 불리는 성질을 전혀 보지 않았고**, 종료 코드 0은 위
    시험이 이미 본다. 자식 프로세스로 돌려야 비로소 그 성질이 검증된다.
    """
    done = subprocess.run(  # noqa: S603 - 인자를 목록으로 넘기므로 셸을 거치지 않는다
        [sys.executable, "-m", "scripts.orchestrator_env_names"],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        cwd=orchestrator_env_names.CONFIG.parents[1],
        check=False,
    )

    assert done.returncode == 0, done.stderr
    assert "FAILURE_WEBHOOK_URL" in done.stdout
