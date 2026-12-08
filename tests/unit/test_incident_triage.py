"""역추적에서 **손댈 자리와 돌릴 시험**을 고르는 일 — 모델 없이.

이 검사가 지키는 것 둘:

- 저장소 밖에서 터진 것을 자동 수정 대상으로 집지 않는다(설계안 D-4가 허용 범위를 정한다).
- 선발이 좁아진 사실을 **값으로** 말한다. 조용히 좁아지면 "시험이 통과했다"가 약해지고,
  그것이 전자동의 유일한 관문이다.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import scripts.triage_incident as triage_cli
from scripts.selfheal import impact, locate
from scripts.triage_incident import triage

CRAWLING_ROOT = Path(__file__).resolve().parents[2]

REAL_TRACEBACK = """Traceback (most recent call last):
  File "/app/scripts/marketing/run_round.py", line 120, in main
    rows = pick(settings)
  File "/app/src/core/services/marketing/selection.py", line 44, in pick
    return _ranked(rows)
  File "/usr/lib/python3.13/json/decoder.py", line 355, in raw_decode
    raise JSONDecodeError("Expecting value", s, err.value) from None
JSONDecodeError: Expecting value: line 1 column 1 (char 0)
"""


def test_only_this_repos_files_are_picked():
    """남의 코드를 목록에 섞으면 그 목록을 사람이 다시 걸러야 한다."""
    picked = locate.suspects(REAL_TRACEBACK, CRAWLING_ROOT)

    assert "src/core/services/marketing/selection.py" in picked
    assert all("python3.13" not in one for one in picked)


def test_the_deepest_frame_comes_first():
    """예외는 가장 깊은 자리에서 터지고, **읽기 시작할 자리**가 그곳이다."""
    picked = locate.suspects(REAL_TRACEBACK, CRAWLING_ROOT)

    assert picked[0] == "src/core/services/marketing/selection.py"
    assert picked[-1] == "scripts/marketing/run_round.py"


def test_a_traceback_without_our_files_is_not_a_fix_target():
    outside = 'Traceback (most recent call last):\n  File "/usr/lib/x.py", line 1, in f\n'

    assert locate.suspects(outside, CRAWLING_ROOT) == []


def test_a_multiline_traceback_is_read_at_all():
    """`^`에 `re.M`을 빠뜨려 **아무 칸도 집지 못한** 적이 있다 — 첫 줄이 머리말이기 때문이다."""
    assert locate.frames(REAL_TRACEBACK, CRAWLING_ROOT)


def test_the_keywords_come_from_the_traceback_not_from_imagination():
    found = locate.keywords(REAL_TRACEBACK, CRAWLING_ROOT)

    assert "JSONDecodeError" in found
    assert "main" not in found, "짧은 이름은 저장소 어디에나 있어 검색이 전부가 된다"


def test_a_file_reaches_the_files_that_use_it(tmp_path: Path):
    """영향 범위는 **거꾸로 된 import**다 — 내가 쓰는 것이 아니라 나를 쓰는 것.

    경로를 조각으로 짜 맞추는 이유: 글자로 적으면 "저장소 안 경로가 실재하는지" 보는 검사가
    이 가짜 저장소의 경로를 실재하지 않는 인용으로 읽는다.
    """
    core = (Path("src") / "core.py").as_posix()
    edge = (Path("src") / "edge.py").as_posix()
    probe = (Path("tests") / "test_edge.py").as_posix()
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / core).write_text("VALUE = 1\n", encoding="utf-8")
    (tmp_path / edge).write_text("from src.core import VALUE\n", encoding="utf-8")
    (tmp_path / probe).write_text("from src.edge import VALUE\n", encoding="utf-8")

    reached = impact.spread([core], tmp_path)

    assert reached.files == frozenset({core, edge, probe})
    assert impact.tests_for([core], tmp_path) == [probe]


def test_a_narrow_depth_says_it_stopped_early(tmp_path: Path):
    """좁아진 것을 말하지 않으면, 좁은 선발이 '시험 통과'를 약하게 만든 것을 아무도 모른다."""
    (tmp_path / "src").mkdir()
    for index in range(5):
        body = "" if index == 0 else f"from src.m{index - 1} import *\n"
        (tmp_path / "src" / f"m{index}.py").write_text(body or "X = 1\n", encoding="utf-8")

    start = (Path("src") / "m0.py").as_posix()

    assert impact.spread([start], tmp_path, max_depth=2).truncated
    assert not impact.spread([start], tmp_path, max_depth=9).truncated


def test_the_triage_answers_with_files_keywords_and_tests():
    outcome = triage(REAL_TRACEBACK, CRAWLING_ROOT)

    assert outcome.suspects
    assert outcome.keywords
    assert all(one.startswith("tests/") for one in outcome.tests)
    assert outcome.frames[0].startswith("src/core/services/marketing/selection.py:44")


def test_the_triage_is_quiet_about_what_it_cannot_fix():
    outcome = triage('  File "/usr/lib/x.py", line 1, in f\n', CRAWLING_ROOT)

    assert outcome.suspects == []
    assert outcome.tests == []


@pytest.mark.parametrize("root", locate.FIXABLE_ROOTS)
def test_every_fixable_root_exists(root: str):
    """고칠 수 있다고 적어 둔 뿌리가 없으면, 그 줄은 **아무것도 집지 못하는 규칙**이다."""
    assert (CRAWLING_ROOT / root).is_dir(), root


# --- 사람이 쓰는 입구 -----------------------------------------------------------


def _traceback_file(tmp_path: Path) -> str:
    path = tmp_path / "incident.txt"
    path.write_text(REAL_TRACEBACK, encoding="utf-8")
    return str(path)


def test_the_cli_prints_where_to_look_and_what_to_run(tmp_path: Path, capsys):
    """알림을 받은 사람이 **다음에 할 일**을 출력이 그대로 말해야 한다."""
    code = triage_cli.main(["--traceback", _traceback_file(tmp_path)])
    printed = capsys.readouterr().out

    assert code == 0
    assert "src/core/services/marketing/selection.py" in printed
    assert "JSONDecodeError" in printed
    assert "python -m pytest" in printed, "그대로 붙여 돌릴 한 줄이 없으면 한 걸음이 더 남는다"


def test_the_cli_says_plainly_when_it_cannot_help(tmp_path: Path, capsys):
    """바깥에서 터진 것을 자동 수정 대상으로 집지 않는다 — 그 사실을 말한다."""
    path = tmp_path / "outside.txt"
    path.write_text('  File "/usr/lib/x.py", line 1, in f\n', encoding="utf-8")

    code = triage_cli.main(["--traceback", str(path)])
    printed = capsys.readouterr().out

    assert code == 0
    assert "자동 수정 대상이 아니다" in printed


def test_the_cli_can_answer_in_json(tmp_path: Path, capsys):
    """다음 단계(수정안 만들기)가 받는 꼴이다 — 글을 다시 파싱하게 하지 않는다."""
    triage_cli.main(["--traceback", _traceback_file(tmp_path), "--json"])

    loaded = json.loads(capsys.readouterr().out)

    assert loaded["suspects"][0] == "src/core/services/marketing/selection.py"
    assert loaded["truncated"] is False
    assert isinstance(loaded["tests"], list)
